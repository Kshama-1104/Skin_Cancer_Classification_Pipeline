"""Domain exceptions mapped cleanly to safe HTTP responses."""

from __future__ import annotations


class ApiBaseError(Exception):
    """Base exception for handled API errors."""

    status_code: int = 500
    error_code: str = "internal_server_error"

    def __init__(self, message: str, detail: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail


class EmptyUploadError(ApiBaseError):
    status_code = 400
    error_code = "empty_upload"


class InvalidImageError(ApiBaseError):
    status_code = 400
    error_code = "invalid_image"


class UnsupportedImageFormatError(ApiBaseError):
    status_code = 415
    error_code = "unsupported_format"


class UploadTooLargeError(ApiBaseError):
    status_code = 413
    error_code = "upload_too_large"


class ImageDimensionsExceededError(ApiBaseError):
    status_code = 422
    error_code = "image_dimensions_exceeded"


class UnknownModelError(ApiBaseError):
    status_code = 404
    error_code = "unknown_model"


class ModelUnavailableError(ApiBaseError):
    status_code = 503
    error_code = "model_unavailable"


class InferenceExecutionError(ApiBaseError):
    status_code = 500
    error_code = "inference_failure"


class ResearchJobError(ApiBaseError):
    status_code = 500
    error_code = "research_job_error"


class PayloadTooLargeError(ApiBaseError):
    status_code = 413
    error_code = "payload_too_large"


class AuthenticationError(ApiBaseError):
    status_code = 401
    error_code = "authentication_failed"


class AuthorizationError(ApiBaseError):
    status_code = 403
    error_code = "forbidden"


class ResourceNotFoundError(ApiBaseError):
    status_code = 404
    error_code = "not_found"


class ConflictError(ApiBaseError):
    status_code = 409
    error_code = "conflict"


class ValidationApiError(ApiBaseError):
    status_code = 422
    error_code = "validation_error"


class RateLimitExceededError(ApiBaseError):
    status_code = 429
    error_code = "rate_limit_exceeded"

    def __init__(self, message: str, retry_after_seconds: int = 60) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class RateLimitUnavailableError(ApiBaseError):
    status_code = 503
    error_code = "rate_limiter_unavailable"


class QuotaExceededError(ApiBaseError):
    status_code = 429
    error_code = "quota_exceeded"

    def __init__(self, message: str, retry_after_seconds: int = 30) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds
