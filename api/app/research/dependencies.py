"""Authentication, RBAC, and scoped API-key dependencies for Phase 3 research endpoints."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional, Tuple
import uuid

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.app.api_keys.service import APIKeyService, ROLE_ALLOWED_SCOPES
from api.app.auth.security import decode_jwt_token
from api.app.core.config import Settings
from api.app.core.exceptions import AuthenticationError, AuthorizationError
from api.app.db.models import APIKey, User
from api.app.db.session import get_db
from api.app.dependencies.model_dependencies import get_app_settings


_BEARER_SCHEME = HTTPBearer(auto_error=False)
RESEARCH_ALLOWED_ROLES: Tuple[str, ...] = ("researcher", "admin")


@dataclass(frozen=True)
class ResearchPrincipal:
    """Authenticated principal (JWT user or scoped API key) for research routes."""

    user: User
    api_key: Optional[APIKey]
    auth_method: str


def require_research_principal(
    required_scope: str,
    allowed_roles: Tuple[str, ...] = RESEARCH_ALLOWED_ROLES,
) -> Callable[..., ResearchPrincipal]:
    """Authenticate either a scoped API key or a JWT user and enforce role & scope rules."""

    def _dependency(
        credentials: HTTPAuthorizationCredentials | None = Depends(_BEARER_SCHEME),
        db: Session = Depends(get_db),
        settings: Settings = Depends(get_app_settings),
    ) -> ResearchPrincipal:
        if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
            raise AuthenticationError("Missing or invalid Bearer authentication credential.")

        token = credentials.credentials.strip()
        if not token:
            raise AuthenticationError("Missing Bearer authentication credential.")

        if token.startswith(settings.api_key_prefix):
            user, api_key = APIKeyService.verify_presented_key(
                db,
                raw_key=token,
                required_scope=required_scope,
                settings=settings,
            )
            if user.role not in allowed_roles:
                raise AuthorizationError("Account role is not permitted to access research endpoints.")
            if settings.effective_require_email_verification and not user.is_verified:
                raise AuthorizationError("Account verification is required.")
            return ResearchPrincipal(user=user, api_key=api_key, auth_method="api_key")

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
        if user.role not in allowed_roles:
            raise AuthorizationError("Insufficient role privileges for research endpoints.")
        if required_scope not in ROLE_ALLOWED_SCOPES.get(user.role, set()):
            raise AuthorizationError(f"Role '{user.role}' lacks scope '{required_scope}'.")

        return ResearchPrincipal(user=user, api_key=None, auth_method="jwt")

    return _dependency


def get_research_job_manager(request: Request):
    """Retrieve the app-scoped persistent research job manager."""
    return request.app.state.research_job_manager
