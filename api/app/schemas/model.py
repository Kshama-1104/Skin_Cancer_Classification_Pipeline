"""Model registry metadata Pydantic schemas."""

from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field


class InputDimensionsSchema(BaseModel):
    """Expected spatial and channel input dimensions after preprocessing."""

    width: int
    height: int
    channels: int = 3


class PreprocessingDescriptionSchema(BaseModel):
    """Deterministic image preprocessing specification."""

    mode: str
    resize_size: int
    image_size: int
    normalize_mode: str
    mean: List[float]
    std: List[float]
    description: str


class ModelProvenanceSchema(BaseModel):
    """Artifact provenance and checksum metadata without exposing server paths."""

    source_reference: str
    backend: str
    version: str
    sha256_checksum: Optional[str] = None
    sha256_verified: bool
    label_mapping_verified: bool
    notes: Optional[str] = None


class ModelMetadataResponse(BaseModel):
    """Public metadata for a verified, runnable model."""

    model_id: str
    display_name: str
    architecture: str
    task: str
    num_classes: int
    labels: Optional[List[str]] = Field(
        default=None,
        description="Verified class labels in logit index order, or null if label mapping is unverified.",
    )
    supported_image_formats: List[str]
    input_dimensions: InputDimensionsSchema
    preprocessing: PreprocessingDescriptionSchema
    artifact_verification_status: str = Field(..., examples=["verified"])
    availability_status: str = Field(..., examples=["available"])
    is_default: bool = False
    provenance: ModelProvenanceSchema
    disclaimer: str


class ModelListResponse(BaseModel):
    """List of verified models currently ready for inference."""

    default_model_id: Optional[str] = None
    count: int
    models: List[ModelMetadataResponse]
