"""Authentication and controlled administrative user-management routers."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from api.app.auth.dependencies import get_current_user, require_roles
from api.app.auth.rate_limit import get_rate_limiter, rate_limit_auth_endpoint
from api.app.core.exceptions import AuthorizationError
from api.app.auth.schemas import (
    AdminUserListResponse,
    AdminUserUpdateRequest,
    LoginRequest,
    LogoutRequest,
    MessageResponse,
    RefreshRequest,
    RegisterRequest,
    TokenResponse,
    UserResponse,
)
from api.app.auth.service import AuthService
from api.app.core.config import Settings
from api.app.db.models import User
from api.app.db.session import get_db
from api.app.dependencies.model_dependencies import get_app_settings
from api.app.schemas.errors import ErrorResponse


router = APIRouter(prefix="/auth", tags=["Authentication"])
admin_router = APIRouter(prefix="/admin", tags=["Admin"])


@router.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
    responses={
        403: {"model": ErrorResponse, "description": "Public registration is disabled."},
        409: {"model": ErrorResponse, "description": "Email already registered."},
        422: {"model": ErrorResponse, "description": "Invalid input or forbidden field."},
        429: {"model": ErrorResponse, "description": "Rate limit exceeded."},
        503: {"model": ErrorResponse, "description": "Rate limiter unavailable."},
    },
    dependencies=[Depends(rate_limit_auth_endpoint("auth_register"))],
    summary="Register a new developer account",
)
def register(
    payload: RegisterRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> UserResponse:
    """Public registration endpoint creating an unverified developer account when explicitly enabled."""
    if not settings.effective_allow_public_registration:
        raise AuthorizationError("Public registration is disabled in this environment.")
    user = AuthService.register_user(
        db,
        email=str(payload.email),
        password=payload.password,
        full_name=payload.full_name,
    )
    return UserResponse.model_validate(user)


@router.post(
    "/login",
    response_model=TokenResponse,
    responses={
        401: {"model": ErrorResponse, "description": "Invalid credentials."},
        403: {"model": ErrorResponse, "description": "Account disabled."},
        429: {"model": ErrorResponse, "description": "Rate limit exceeded."},
    },
    dependencies=[Depends(rate_limit_auth_endpoint("auth_login"))],
    summary="Authenticate and issue access + refresh tokens",
)
def login(
    request: Request,
    payload: LoginRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> TokenResponse:
    """Verify Argon2id credentials and issue a short-lived JWT access token + rotating refresh token."""
    if settings.auth_rate_limit_enabled:
        limiter = get_rate_limiter(request)
        normalized_email = str(payload.email).strip().lower()
        limiter.check(
            bucket="auth_login_account",
            client_key=normalized_email,
            limit=settings.auth_rate_limit_requests,
            window_seconds=settings.auth_rate_limit_window_seconds,
        )
    access_tok, refresh_tok, user = AuthService.login(
        db,
        email=str(payload.email),
        password=payload.password,
        settings=settings,
    )
    return TokenResponse(
        access_token=access_tok,
        refresh_token=refresh_tok,
        expires_in_seconds=settings.access_token_expire_minutes * 60,
        user=UserResponse.model_validate(user),
    )


@router.post(
    "/refresh",
    response_model=TokenResponse,
    responses={
        401: {"model": ErrorResponse, "description": "Invalid, expired, revoked, or reused refresh token."},
        429: {"model": ErrorResponse, "description": "Rate limit exceeded."},
    },
    dependencies=[Depends(rate_limit_auth_endpoint("auth_refresh"))],
    summary="Rotate refresh token and issue fresh token pair",
)
def refresh_tokens(
    payload: RefreshRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> TokenResponse:
    """Rotate refresh token and detect/revoke compromised token families on reuse."""
    access_tok, refresh_tok, user = AuthService.refresh(
        db,
        refresh_token=payload.refresh_token,
        settings=settings,
    )
    return TokenResponse(
        access_token=access_tok,
        refresh_token=refresh_tok,
        expires_in_seconds=settings.access_token_expire_minutes * 60,
        user=UserResponse.model_validate(user),
    )


@router.post(
    "/logout",
    response_model=MessageResponse,
    responses={
        401: {"model": ErrorResponse, "description": "Invalid or missing authentication."},
    },
    summary="Revoke active refresh session",
)
def logout(
    payload: LogoutRequest = LogoutRequest(),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> MessageResponse:
    """Revoke the current refresh session family so future refresh calls fail."""
    AuthService.logout(
        db,
        user=current_user,
        refresh_token=payload.refresh_token,
        settings=settings,
    )
    return MessageResponse(message="Session logged out and refresh tokens revoked.")


@router.get(
    "/me",
    response_model=UserResponse,
    responses={401: {"model": ErrorResponse, "description": "Missing or invalid access token."}},
    summary="Get authenticated user profile",
)
def get_me(current_user: User = Depends(get_current_user)) -> UserResponse:
    """Return sanitized profile metadata for the currently authenticated user."""
    return UserResponse.model_validate(current_user)


@admin_router.get(
    "/users",
    response_model=AdminUserListResponse,
    responses={403: {"model": ErrorResponse, "description": "Admin role required."}},
    summary="List platform users (admin only)",
)
def list_users_admin(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    admin_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> AdminUserListResponse:
    del admin_user
    total, rows = AuthService.list_users_admin(db, limit=limit, offset=offset)
    return AdminUserListResponse(
        total=total,
        limit=limit,
        offset=offset,
        users=[UserResponse.model_validate(u) for u in rows],
    )


@admin_router.patch(
    "/users/{user_id}",
    response_model=UserResponse,
    responses={
        403: {"model": ErrorResponse, "description": "Admin role required."},
        404: {"model": ErrorResponse, "description": "User not found."},
    },
    summary="Manage user role and activation status (admin only)",
)
def update_user_admin(
    user_id: uuid.UUID,
    payload: AdminUserUpdateRequest,
    admin_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> UserResponse:
    del admin_user
    updated = AuthService.update_user_admin(
        db,
        user_id=user_id,
        role=payload.role,
        is_active=payload.is_active,
        is_verified=payload.is_verified,
    )
    return UserResponse.model_validate(updated)
