"""Prediction endpoint protected by API-key authentication and usage tracking."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from sqlalchemy.exc import SQLAlchemyError

from api.app.api_keys.dependencies import AuthenticatedAPIKeyContext, require_api_key
from api.app.auth.rate_limit import extract_client_ip, get_rate_limiter, rate_limit_predict_ip
from api.app.core.config import Settings
from api.app.core.exceptions import (
    ApiBaseError,
    ModelUnavailableError,
    UnknownModelError,
    UploadTooLargeError,
)
from api.app.core.logging import get_logger, redact_sensitive_text
from api.app.dependencies.model_dependencies import (
    get_app_settings,
    get_image_service,
    get_inference_service,
)
from api.app.schemas.errors import ErrorResponse
from api.app.schemas.prediction import PredictionResponse
from api.app.services.image_service import ImageValidationService
from api.app.services.inference_service import InferenceService
from api.app.usage.service import UsageService


LOGGER = get_logger("predictions_endpoint")
router = APIRouter(tags=["Predictions"])


@router.post(
    "/predict",
    response_model=PredictionResponse,
    responses={
        400: {"model": ErrorResponse, "description": "Empty or corrupt image upload."},
        401: {"model": ErrorResponse, "description": "Missing, invalid, expired, or revoked API key."},
        403: {"model": ErrorResponse, "description": "API key lacks required scope or owner disabled."},
        404: {"model": ErrorResponse, "description": "Unknown model identifier."},
        413: {"model": ErrorResponse, "description": "Uploaded file exceeds size limit."},
        415: {"model": ErrorResponse, "description": "Unsupported image format."},
        422: {"model": ErrorResponse, "description": "Image dimensions or validation check failed."},
        429: {"model": ErrorResponse, "description": "Prediction rate limit exceeded."},
        500: {"model": ErrorResponse, "description": "Inference execution failure."},
        503: {"model": ErrorResponse, "description": "No verified model or rate limiter unavailable."},
    },
    dependencies=[Depends(rate_limit_predict_ip)],
    summary="Run skin lesion image classification inference",
)
async def predict_image(
    request: Request,
    image: UploadFile = File(..., description="Image file (PNG, JPG, JPEG, or WEBP)."),
    model_id: Optional[str] = Form(default=None, description="Optional verified model identifier."),
    auth_ctx: AuthenticatedAPIKeyContext = Depends(require_api_key("predict:write")),
    settings: Settings = Depends(get_app_settings),
    image_service: ImageValidationService = Depends(get_image_service),
    inference_service: InferenceService = Depends(get_inference_service),
) -> PredictionResponse:
    """Validate uploaded image in memory, execute real PyTorch inference, and record usage."""
    request_id = getattr(request.state, "request_id", "unknown")
    response_status = 200
    inference_ms: Optional[float] = None
    resolved_model_id: Optional[str] = model_id.strip() if model_id and model_id.strip() else None

    try:
        if settings.predict_rate_limit_enabled:
            limiter = get_rate_limiter(request)
            if auth_ctx.user is not None:
                limiter.check(
                    bucket="predict_user",
                    client_key=str(auth_ctx.user.id),
                    limit=settings.predict_rate_limit_requests,
                    window_seconds=settings.predict_rate_limit_window_seconds,
                )
            if auth_ctx.api_key is not None:
                limiter.check(
                    bucket="predict_key",
                    client_key=str(auth_ctx.api_key.id),
                    limit=settings.predict_rate_limit_requests,
                    window_seconds=settings.predict_rate_limit_window_seconds,
                )
            elif auth_ctx.user is None:
                # Dev unauthenticated fallback still remains bounded per client IP
                client_ip = extract_client_ip(request, settings=settings)
                limiter.check(
                    bucket="predict_anon",
                    client_key=client_ip,
                    limit=settings.predict_rate_limit_requests,
                    window_seconds=settings.predict_rate_limit_window_seconds,
                )

        content_length_raw = request.headers.get("content-length", "").strip()
        if content_length_raw.isdigit() and int(content_length_raw) > (settings.max_upload_bytes + 65_536):
            raise UploadTooLargeError(
                f"Uploaded payload exceeds maximum allowed size of {settings.max_upload_bytes} bytes."
            )

        if not inference_service.is_ready:
            if resolved_model_id:
                try:
                    inference_service.registry.get_verified(resolved_model_id)
                except UnknownModelError:
                    raise ModelUnavailableError("Inference service is not ready; no verified model is loaded.")
            raise ModelUnavailableError("Inference service is not ready; no verified model is loaded.")

        if resolved_model_id is not None:
            inference_service.registry.get_verified(resolved_model_id)

        raw_bytes = await image.read(settings.max_upload_bytes + 1)
        validated = image_service.validate_and_decode(
            filename=image.filename,
            raw_bytes=raw_bytes,
        )

        result = inference_service.predict(
            image=validated.image,
            request_id=request_id,
            model_id=resolved_model_id,
        )
        resolved_model_id = result.model_id
        inference_ms = result.inference_time_ms

        LOGGER.info(
            "Prediction completed (request_id=%s, model_id=%s, format=%s, dims=%dx%d, latency_ms=%.3f)",
            request_id,
            result.model_id,
            validated.detected_format,
            validated.width,
            validated.height,
            result.inference_time_ms,
            extra={"request_id": request_id},
        )
        return result
    except ApiBaseError as exc:
        response_status = exc.status_code
        raise
    except Exception:
        response_status = 500
        raise
    finally:
        if auth_ctx.authenticated and auth_ctx.user is not None:
            try:
                UsageService.record_request(
                    request.app.state.session_factory,
                    request_id=request_id,
                    user_id=auth_ctx.user.id,
                    api_key_id=auth_ctx.api_key.id if auth_ctx.api_key else None,
                    endpoint=request.url.path,
                    model_id=resolved_model_id,
                    http_method=request.method,
                    response_status=response_status,
                    inference_time_ms=inference_ms,
                    usage_units=1,
                )
            except SQLAlchemyError as exc:
                LOGGER.warning(
                    "Failed to persist prediction usage record (%s, request_id=%s): %s",
                    type(exc).__name__,
                    request_id,
                    redact_sensitive_text(str(exc)),
                )
