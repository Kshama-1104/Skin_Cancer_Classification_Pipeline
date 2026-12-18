"""Usage telemetry persistence and per-user / admin aggregation service."""

from __future__ import annotations

from typing import List, Optional, Tuple
import uuid

from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from api.app.core.logging import get_logger
from api.app.db.models import UsageRecord
from api.app.usage.schemas import (
    APIKeyUsageBreakdown,
    ModelUsageBreakdown,
    PlatformUsageSummaryResponse,
    UsageSummaryResponse,
)


LOGGER = get_logger("usage_service")


class UsageService:
    """Records and queries metadata-only API usage records."""

    @staticmethod
    def record_request(
        session_factory: sessionmaker[Session],
        *,
        request_id: str,
        user_id: Optional[uuid.UUID],
        api_key_id: Optional[uuid.UUID],
        endpoint: str,
        operation_type: Optional[str] = None,
        model_id: Optional[str],
        job_id: Optional[uuid.UUID] = None,
        http_method: str,
        response_status: int,
        inference_time_ms: Optional[float],
        usage_units: int = 1,
    ) -> None:
        """Persist a single UsageRecord idempotently without storing image content or secrets."""
        with session_factory() as db:
            existing = db.scalar(
                select(UsageRecord.id).where(
                    UsageRecord.request_id == request_id,
                    UsageRecord.endpoint == endpoint,
                )
            )
            if existing is not None:
                return

            row = UsageRecord(
                request_id=request_id,
                user_id=user_id,
                api_key_id=api_key_id,
                endpoint=endpoint,
                operation_type=operation_type,
                model_id=model_id,
                job_id=job_id,
                http_method=http_method,
                response_status=response_status,
                inference_time_ms=inference_time_ms,
                usage_units=usage_units,
            )
            db.add(row)
            try:
                db.commit()
            except IntegrityError:
                db.rollback()
                LOGGER.debug("Duplicate usage record skipped (request_id=%s, endpoint=%s)", request_id, endpoint)

    @staticmethod
    def list_user_records(
        db: Session,
        *,
        user_id: uuid.UUID,
        limit: int = 20,
        offset: int = 0,
    ) -> Tuple[int, List[UsageRecord]]:
        total = int(
            db.scalar(
                select(func.count()).select_from(UsageRecord).where(UsageRecord.user_id == user_id)
            )
            or 0
        )
        rows = list(
            db.scalars(
                select(UsageRecord)
                .where(UsageRecord.user_id == user_id)
                .order_by(UsageRecord.created_at.desc())
                .offset(offset)
                .limit(limit)
            )
        )
        return total, rows

    @staticmethod
    def get_user_summary(db: Session, *, user_id: uuid.UUID) -> UsageSummaryResponse:
        success_expr = func.sum(case((UsageRecord.response_status < 400, 1), else_=0))
        fail_expr = func.sum(case((UsageRecord.response_status >= 400, 1), else_=0))

        totals = db.execute(
            select(
                func.count(UsageRecord.id),
                success_expr,
                fail_expr,
                func.coalesce(func.sum(UsageRecord.usage_units), 0),
                func.avg(UsageRecord.inference_time_ms),
            ).where(UsageRecord.user_id == user_id)
        ).one()

        model_rows = db.execute(
            select(
                func.coalesce(UsageRecord.model_id, "unspecified"),
                func.count(UsageRecord.id),
                success_expr,
                fail_expr,
            )
            .where(UsageRecord.user_id == user_id)
            .group_by(UsageRecord.model_id)
        ).all()

        key_rows = db.execute(
            select(
                UsageRecord.api_key_id,
                func.count(UsageRecord.id),
                success_expr,
                fail_expr,
            )
            .where(UsageRecord.user_id == user_id)
            .group_by(UsageRecord.api_key_id)
        ).all()

        avg_ms = float(totals[4]) if totals[4] is not None else None
        return UsageSummaryResponse(
            user_id=user_id,
            total_requests=int(totals[0] or 0),
            successful_requests=int(totals[1] or 0),
            failed_requests=int(totals[2] or 0),
            total_usage_units=int(totals[3] or 0),
            average_inference_time_ms=round(avg_ms, 3) if avg_ms is not None else None,
            by_model=[
                ModelUsageBreakdown(
                    model_id=str(m_id),
                    request_count=int(cnt or 0),
                    successful_requests=int(ok or 0),
                    failed_requests=int(err or 0),
                )
                for m_id, cnt, ok, err in model_rows
            ],
            by_api_key=[
                APIKeyUsageBreakdown(
                    api_key_id=k_id,
                    request_count=int(cnt or 0),
                    successful_requests=int(ok or 0),
                    failed_requests=int(err or 0),
                )
                for k_id, cnt, ok, err in key_rows
            ],
        )

    @staticmethod
    def get_platform_summary(db: Session) -> PlatformUsageSummaryResponse:
        success_expr = func.sum(case((UsageRecord.response_status < 400, 1), else_=0))
        fail_expr = func.sum(case((UsageRecord.response_status >= 400, 1), else_=0))

        totals = db.execute(
            select(
                func.count(UsageRecord.id),
                success_expr,
                fail_expr,
                func.coalesce(func.sum(UsageRecord.usage_units), 0),
                func.avg(UsageRecord.inference_time_ms),
            )
        ).one()
        avg_ms = float(totals[4]) if totals[4] is not None else None
        return PlatformUsageSummaryResponse(
            total_requests=int(totals[0] or 0),
            successful_requests=int(totals[1] or 0),
            failed_requests=int(totals[2] or 0),
            total_usage_units=int(totals[3] or 0),
            average_inference_time_ms=round(avg_ms, 3) if avg_ms is not None else None,
        )
