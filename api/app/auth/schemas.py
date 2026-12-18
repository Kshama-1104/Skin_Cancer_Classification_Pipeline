"""Pydantic v2 schemas for authentication, user profiles, and admin user management."""

from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional
import uuid

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class RegisterRequest(BaseModel):
    """Public developer registration request (role cannot be supplied by caller)."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    full_name: str = Field(..., min_length=1, max_length=120)


class LoginRequest(BaseModel):
    """Email and password login request."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)


class RefreshRequest(BaseModel):
    """Refresh token rotation request."""

    model_config = ConfigDict(extra="forbid")

    refresh_token: str = Field(..., min_length=16)


class LogoutRequest(BaseModel):
    """Logout request revoking the active refresh session."""

    model_config = ConfigDict(extra="forbid")

    refresh_token: Optional[str] = Field(default=None, min_length=16)


class UserResponse(BaseModel):
    """Sanitized user representation (never includes password hashes)."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: EmailStr
    full_name: str
    role: str
    is_active: bool
    is_verified: bool
    created_at: datetime
    last_login_at: Optional[datetime] = None


class TokenResponse(BaseModel):
    """JWT access + rotating refresh token pair alongside sanitized user details."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in_seconds: int
    user: UserResponse


class MessageResponse(BaseModel):
    """Simple confirmation message response."""

    message: str


class AdminUserUpdateRequest(BaseModel):
    """Controlled administrative update for user activation and role assignment."""

    model_config = ConfigDict(extra="forbid")

    role: Optional[Literal["developer", "researcher", "admin"]] = None
    is_active: Optional[bool] = None
    is_verified: Optional[bool] = None


class AdminUserListResponse(BaseModel):
    """Paginated list of user accounts for administrators."""

    total: int
    limit: int
    offset: int
    users: List[UserResponse]
