"""FastAPI dependencies for JWT authentication and role-based access control."""

from __future__ import annotations

from typing import Callable
import uuid

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.app.auth.security import decode_jwt_token
from api.app.core.config import Settings
from api.app.core.exceptions import AuthenticationError, AuthorizationError
from api.app.db.models import User
from api.app.db.session import get_db
from api.app.dependencies.model_dependencies import get_app_settings


_BEARER_SCHEME = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_BEARER_SCHEME),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
) -> User:
    """Authenticate an incoming Bearer JWT access token and return the active User."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise AuthenticationError("Missing or invalid Bearer authentication token.")

    token = credentials.credentials.strip()
    if token.startswith(settings.api_key_prefix):
        raise AuthenticationError("JWT access token is required for this endpoint.")

    payload = decode_jwt_token(token, settings=settings, expected_type="access")
    sub = payload.get("sub")
    try:
        user_uuid = uuid.UUID(str(sub))
    except (ValueError, TypeError) as exc:
        raise AuthenticationError("Invalid user identifier in token.") from exc

    user = db.scalar(select(User).where(User.id == user_uuid))
    if user is None:
        raise AuthenticationError("Authenticated user no longer exists.")
    if not user.is_active:
        raise AuthorizationError("User account is disabled.")
    if settings.effective_require_email_verification and not user.is_verified:
        raise AuthorizationError("Account verification is required.")
    return user


def require_roles(*allowed_roles: str) -> Callable[[User], User]:
    """Centralized RBAC dependency verifying the authenticated user holds an allowed role."""

    def _checker(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise AuthorizationError("Insufficient permissions for this operation.")
        return current_user

    return _checker
