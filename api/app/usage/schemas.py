"""Pydantic v2 schemas for user usage records and aggregated summaries."""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional
import uuid

from pydantic import BaseModel, ConfigDict


class UsageRecordResponse(BaseModel):
    """Sanitized API usage record (never includes image data or credentials)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    request_id: str
    user_id: Optional[uuid.UUID] = None
    api_key_id: Optional[uuid.UUID] = None
    endpoint: str
    operation_type: Optional[str] = None
    model_id: Optional[str] = None
    job_id: Optional[uuid.UUID] = None
    http_method: str
    response_status: int
    inference_time_ms: Optional[float] = None
    usage_units: int
    created_at: datetime


class UsageListResponse(BaseModel):
    """Paginated usage records owned by the authenticated user."""

    total: int
    limit: int
    offset: int
    records: List[UsageRecordResponse]


class ModelUsageBreakdown(BaseModel):
    model_id: str
    request_count: int
    successful_requests: int
    failed_requests: int


class APIKeyUsageBreakdown(BaseModel):
    api_key_id: Optional[uuid.UUID] = None
    request_count: int
    successful_requests: int
    failed_requests: int


class UsageSummaryResponse(BaseModel):
    """Aggregated usage summary for the authenticated developer/researcher (no billing)."""

    user_id: uuid.UUID
    total_requests: int
    successful_requests: int
    failed_requests: int
    total_usage_units: int
    average_inference_time_ms: Optional[float] = None
    by_model: List[ModelUsageBreakdown]
    by_api_key: List[APIKeyUsageBreakdown]


class PlatformUsageSummaryResponse(BaseModel):
    """Platform-level metadata summary accessible strictly to administrators."""

    total_requests: int
    successful_requests: int
    failed_requests: int
    total_usage_units: int
    average_inference_time_ms: Optional[float] = None
