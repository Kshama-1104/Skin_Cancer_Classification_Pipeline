"""Health and readiness Pydantic schemas."""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Liveness response indicating the FastAPI process is running."""

    status: str = Field(..., examples=["ok"])
    service: str
    version: str
    environment: str
    timestamp: datetime


class ReadinessModelSummary(BaseModel):
    """Per-model readiness status without exposing filesystem paths."""

    model_id: str
    ready: bool
    artifact_verification_status: str
    reason: Optional[str] = None


class ReadinessResponse(BaseModel):
    """Readiness response reflecting database connectivity and verified model availability."""

    ready: bool
    status: str = Field(..., examples=["ready", "not_ready"])
    database: str = Field(default="connected", examples=["connected", "error"])
    verified_models_count: int
    available_model_ids: List[str]
    device: str
    timestamp: datetime
    detail: Optional[str] = None
