"""Liveness and readiness endpoints."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import JSONResponse

from api.app.core.config import Settings
from api.app.db.session import check_database_connection
from api.app.dependencies.model_dependencies import get_app_settings, get_inference_service
from api.app.schemas.health import HealthResponse, ReadinessResponse
from api.app.services.inference_service import InferenceService


router = APIRouter(tags=["Health"])


@router.get("/health", response_model=HealthResponse, summary="Application liveness check")
def health(settings: Settings = Depends(get_app_settings)) -> HealthResponse:
    """Return application liveness status independent of model initialization."""
    return HealthResponse(
        status="ok",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        timestamp=datetime.now(timezone.utc),
    )


@router.get(
    "/ready",
    response_model=ReadinessResponse,
    responses={503: {"model": ReadinessResponse, "description": "Database or model unavailable."}},
    summary="Application readiness check",
)
def ready(
    request: Request,
    inference_service: InferenceService = Depends(get_inference_service),
) -> JSONResponse:
    """Return readiness status reflecting both database connectivity and verified model availability."""
    db_ok = check_database_connection(request.app.state.db_engine)
    verified_models = inference_service.registry.list_verified()
    model_ready = inference_service.is_ready
    is_ready = db_ok and model_ready

    detail = None
    if not db_ok and not model_ready:
        detail = "Database unavailable and no verified model loaded."
    elif not db_ok:
        detail = "Database connection check failed."
    elif not model_ready:
        detail = "No verified model is currently loaded for inference."

    payload = ReadinessResponse(
        ready=is_ready,
        status="ready" if is_ready else "not_ready",
        database="connected" if db_ok else "error",
        verified_models_count=len(verified_models),
        available_model_ids=[m.spec.model_id for m in verified_models],
        device=inference_service.device_name,
        timestamp=datetime.now(timezone.utc),
        detail=detail,
    )
    return JSONResponse(
        status_code=status.HTTP_200_OK if is_ready else status.HTTP_503_SERVICE_UNAVAILABLE,
        content=payload.model_dump(mode="json"),
    )
