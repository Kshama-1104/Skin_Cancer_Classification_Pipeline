"""Usage reporting endpoints (/api/v1/usage and admin summary)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from api.app.auth.dependencies import get_current_user, require_roles
from api.app.db.models import User
from api.app.db.session import get_db
from api.app.schemas.errors import ErrorResponse
from api.app.usage.schemas import (
    PlatformUsageSummaryResponse,
    UsageListResponse,
    UsageRecordResponse,
    UsageSummaryResponse,
)
from api.app.usage.service import UsageService


router = APIRouter(prefix="/usage", tags=["Usage"])
admin_usage_router = APIRouter(prefix="/admin/usage", tags=["Admin"])


@router.get(
    "/me",
    response_model=UsageListResponse,
    responses={401: {"model": ErrorResponse, "description": "Authentication required."}},
    summary="List authenticated user's API usage records",
)
def get_my_usage(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UsageListResponse:
    total, rows = UsageService.list_user_records(
        db,
        user_id=current_user.id,
        limit=limit,
        offset=offset,
    )
    return UsageListResponse(
        total=total,
        limit=limit,
        offset=offset,
        records=[UsageRecordResponse.model_validate(r) for r in rows],
    )


@router.get(
    "/me/summary",
    response_model=UsageSummaryResponse,
    responses={401: {"model": ErrorResponse, "description": "Authentication required."}},
    summary="Get aggregated API usage summary for authenticated user",
)
def get_my_usage_summary(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UsageSummaryResponse:
    return UsageService.get_user_summary(db, user_id=current_user.id)


@admin_usage_router.get(
    "/summary",
    response_model=PlatformUsageSummaryResponse,
    responses={403: {"model": ErrorResponse, "description": "Admin role required."}},
    summary="Get platform-wide usage metadata summary (admin only)",
)
def get_platform_usage_summary(
    admin_user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> PlatformUsageSummaryResponse:
    del admin_user
    return UsageService.get_platform_summary(db)
