"""Prediction response Pydantic schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Dict, Optional

from pydantic import BaseModel, Field


class PredictionResponse(BaseModel):
    """Structured inference response from an actual verified PyTorch model."""

    request_id: str
    model_id: str
    architecture: str
    predicted_index: int = Field(..., ge=0)
    predicted_label: Optional[str] = Field(
        default=None,
        description="Class label for predicted_index when label mapping is verified; null if unverified.",
    )
    label_mapping_verified: bool
    confidence: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description="Maximum softmax probability for the predicted class index (not a clinical risk score).",
    )
    probabilities: Optional[Dict[str, float]] = Field(
        default=None,
        description="Per-class softmax probabilities keyed by verified label, or null if labels are unverified.",
    )
    inference_time_ms: float = Field(..., ge=0.0)
    timestamp: datetime
    disclaimer: str
