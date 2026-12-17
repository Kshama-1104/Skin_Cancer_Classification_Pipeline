"""Official pre-release Python SDK for the Skin Cancer Classification AI Platform API."""

from __future__ import annotations

from skin_cancer_ai._version import __version__
from skin_cancer_ai.client import ENV_API_KEY, ENV_BASE_URL, SkinCancerAIClient
from skin_cancer_ai.exceptions import (
    APIConnectionError,
    APITimeoutError,
    AuthenticationError,
    NotFoundError,
    RateLimitError,
    ServerError,
    SkinCancerAIError,
    ValidationError,
)
from skin_cancer_ai.models import (
    ErrorResponse,
    HealthResponse,
    InputDimensions,
    ModelListResponse,
    ModelMetadata,
    ModelProvenance,
    PredictionResponse,
    PreprocessingDescription,
    ReadinessResponse,
)

__all__ = [
    "__version__",
    "ENV_API_KEY",
    "ENV_BASE_URL",
    "SkinCancerAIClient",
    "SkinCancerAIError",
    "AuthenticationError",
    "ValidationError",
    "NotFoundError",
    "RateLimitError",
    "ServerError",
    "APIConnectionError",
    "APITimeoutError",
    "HealthResponse",
    "ReadinessResponse",
    "InputDimensions",
    "PreprocessingDescription",
    "ModelProvenance",
    "ModelMetadata",
    "ModelListResponse",
    "PredictionResponse",
    "ErrorResponse",
]
