"""Pydantic v2 response schemas aligned with the FastAPI platform contract."""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class _SDKBaseModel(BaseModel):
    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)


class HealthResponse(_SDKBaseModel):
    """Liveness response returned by GET /health."""

    status: str
    service: str
    version: str
    environment: str
    timestamp: datetime


class ReadinessResponse(_SDKBaseModel):
    """Readiness response returned by GET /ready (HTTP 200 or 503)."""

    ready: bool
    status: str
    database: str
    verified_models_count: int = Field(..., ge=0)
    available_model_ids: List[str]
    device: str
    timestamp: datetime
    detail: Optional[str] = None


class InputDimensions(_SDKBaseModel):
    """Expected spatial and channel dimensions after server preprocessing."""

    width: int = Field(..., ge=1)
    height: int = Field(..., ge=1)
    channels: int = Field(default=3, ge=1)


class PreprocessingDescription(_SDKBaseModel):
    """Deterministic image preprocessing specification."""

    mode: str
    resize_size: int = Field(..., ge=1)
    image_size: int = Field(..., ge=1)
    normalize_mode: str
    mean: List[float]
    std: List[float]
    description: str


class ModelProvenance(_SDKBaseModel):
    """Artifact verification and provenance metadata."""

    source_reference: str
    backend: str
    version: str
    sha256_checksum: Optional[str] = None
    sha256_verified: bool
    label_mapping_verified: bool
    notes: Optional[str] = None


class ModelMetadata(_SDKBaseModel):
    """Metadata for a verified, runnable skin lesion classification model."""

    model_id: str
    display_name: str
    architecture: str
    task: str
    num_classes: int = Field(..., ge=1)
    labels: Optional[List[str]] = None
    supported_image_formats: List[str]
    input_dimensions: InputDimensions
    preprocessing: PreprocessingDescription
    artifact_verification_status: str
    availability_status: str
    is_default: bool = False
    provenance: ModelProvenance
    disclaimer: str


class ModelListResponse(_SDKBaseModel):
    """List of verified models returned by GET /api/v1/models."""

    default_model_id: Optional[str] = None
    count: int = Field(..., ge=0)
    models: List[ModelMetadata]


class PredictionResponse(_SDKBaseModel):
    """Structured skin lesion classification output returned by POST /api/v1/predict."""

    request_id: str
    model_id: str
    architecture: str
    predicted_index: int = Field(..., ge=0)
    predicted_label: Optional[str] = None
    label_mapping_verified: bool
    confidence: float = Field(..., ge=0.0, le=1.0)
    probabilities: Optional[Dict[str, float]] = None
    inference_time_ms: float = Field(..., ge=0.0)
    timestamp: datetime
    disclaimer: str


class ErrorResponse(_SDKBaseModel):
    """Standard API error envelope returned on handled HTTP failures."""

    error_code: str
    message: str
    request_id: Optional[str] = None
    detail: Optional[str] = None
