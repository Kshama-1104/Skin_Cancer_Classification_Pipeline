"""Pydantic v2 schemas for API key creation, listing, rotation, and revocation."""

from __future__ import annotations

from datetime import datetime
from typing import List, Optional
import uuid

from pydantic import BaseModel, ConfigDict, Field


class APIKeyCreateRequest(BaseModel):
    """Request payload for generating a new API key."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=100)
    scopes: Optional[List[str]] = Field(default=None, description="Permitted scopes; defaults to ['predict:write'].")
    expires_in_days: Optional[int] = Field(default=None, ge=1, le=3650)


class APIKeyRotateRequest(BaseModel):
    """Optional overrides when rotating an existing API key."""

    model_config = ConfigDict(extra="forbid")

    expires_in_days: Optional[int] = Field(default=None, ge=1, le=3650)


class APIKeySummaryResponse(BaseModel):
    """Sanitized API key metadata (never exposes key_hash or raw secret)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    key_prefix: str
    scopes: List[str]
    is_active: bool
    created_at: datetime
    last_used_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None


class APIKeyCreatedResponse(APIKeySummaryResponse):
    """One-time response returning the plaintext API key strictly upon creation or rotation."""

    api_key: str = Field(..., description="Raw API key secret shown ONCE; store securely.")


class APIKeyListResponse(BaseModel):
    """List of API keys owned by the authenticated user."""

    count: int
    keys: List[APIKeySummaryResponse]
