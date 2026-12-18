"""API key management endpoints (/api/v1/api-keys)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.orm import Session

from api.app.api_keys.schemas import (
    APIKeyCreatedResponse,
    APIKeyCreateRequest,
    APIKeyListResponse,
    APIKeyRotateRequest,
    APIKeySummaryResponse,
)
from api.app.api_keys.service import APIKeyService
from api.app.auth.dependencies import get_current_user
from api.app.auth.rate_limit import extract_client_ip, get_rate_limiter
from api.app.core.config import Settings
from api.app.db.models import User
from api.app.db.session import get_db
from api.app.dependencies.model_dependencies import get_app_settings
from api.app.schemas.errors import ErrorResponse


router = APIRouter(prefix="/api-keys", tags=["API Keys"])


@router.post(
    "",
    response_model=APIKeyCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"model": ErrorResponse, "description": "Authentication required."},
        403: {"model": ErrorResponse, "description": "Disallowed scopes requested."},
        409: {"model": ErrorResponse, "description": "Active API key with this name already exists."},
    },
    summary="Create a new API key",
)
def create_api_key(
    request: Request,
    payload: APIKeyCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> APIKeyCreatedResponse:
    """Create a cryptographically secure API key; plaintext secret is returned ONCE."""
    if settings.api_key_rate_limit_enabled:
        limiter = get_rate_limiter(request)
        client_ip = extract_client_ip(request, settings=settings)
        limiter.check(
            bucket="api_key_create",
            client_key=f"{current_user.id}:{client_ip}",
            limit=settings.api_key_rate_limit_requests,
            window_seconds=settings.api_key_rate_limit_window_seconds,
        )
    record, raw_key = APIKeyService.create_key(
        db,
        user=current_user,
        name=payload.name,
        scopes=payload.scopes,
        expires_in_days=payload.expires_in_days,
        settings=settings,
    )
    summary = APIKeySummaryResponse.model_validate(record)
    return APIKeyCreatedResponse(**summary.model_dump(), api_key=raw_key)


@router.get(
    "",
    response_model=APIKeyListResponse,
    responses={401: {"model": ErrorResponse, "description": "Authentication required."}},
    summary="List owned API keys",
)
def list_api_keys(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> APIKeyListResponse:
    """List sanitized API key metadata owned by the authenticated user."""
    records = APIKeyService.list_keys(db, user=current_user)
    items = [APIKeySummaryResponse.model_validate(r) for r in records]
    return APIKeyListResponse(count=len(items), keys=items)


@router.get(
    "/{key_id}",
    response_model=APIKeySummaryResponse,
    responses={
        403: {"model": ErrorResponse, "description": "Key belongs to another user."},
        404: {"model": ErrorResponse, "description": "API key not found."},
    },
    summary="Get metadata for one owned API key",
)
def get_api_key(
    key_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> APIKeySummaryResponse:
    record = APIKeyService.get_owned_key(db, key_id=key_id, user=current_user)
    return APIKeySummaryResponse.model_validate(record)


@router.post(
    "/{key_id}/rotate",
    response_model=APIKeyCreatedResponse,
    responses={
        403: {"model": ErrorResponse, "description": "Key belongs to another user."},
        404: {"model": ErrorResponse, "description": "API key not found."},
    },
    summary="Rotate an API key",
)
def rotate_api_key(
    request: Request,
    key_id: uuid.UUID,
    payload: APIKeyRotateRequest = APIKeyRotateRequest(),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> APIKeyCreatedResponse:
    """Revoke the existing key, preserve historical usage, and return the replacement key ONCE."""
    if settings.api_key_rate_limit_enabled:
        limiter = get_rate_limiter(request)
        client_ip = extract_client_ip(request, settings=settings)
        limiter.check(
            bucket="api_key_rotate",
            client_key=f"{current_user.id}:{client_ip}",
            limit=settings.api_key_rate_limit_requests,
            window_seconds=settings.api_key_rate_limit_window_seconds,
        )
    new_record, raw_key = APIKeyService.rotate_key(
        db,
        key_id=key_id,
        user=current_user,
        expires_in_days=payload.expires_in_days,
        settings=settings,
    )
    summary = APIKeySummaryResponse.model_validate(new_record)
    return APIKeyCreatedResponse(**summary.model_dump(), api_key=raw_key)


@router.delete(
    "/{key_id}",
    response_model=APIKeySummaryResponse,
    responses={
        403: {"model": ErrorResponse, "description": "Key belongs to another user."},
        404: {"model": ErrorResponse, "description": "API key not found."},
    },
    summary="Revoke an API key",
)
def revoke_api_key(
    key_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> APIKeySummaryResponse:
    record = APIKeyService.revoke_key(db, key_id=key_id, user=current_user)
    return APIKeySummaryResponse.model_validate(record)
