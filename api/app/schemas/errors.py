"""Consistent error response schemas (no internal paths or stack traces)."""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field


class ErrorResponse(BaseModel):
    """Standardized error envelope returned for all handled API failures."""

    error_code: str = Field(..., description="Machine-readable error identifier.")
    message: str = Field(..., description="Human-readable error summary safe for external clients.")
    request_id: Optional[str] = Field(default=None, description="Correlation identifier for this request.")
    detail: Optional[str] = Field(default=None, description="Additional safe contextual detail.")
