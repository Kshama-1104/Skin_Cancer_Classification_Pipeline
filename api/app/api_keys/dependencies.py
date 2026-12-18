"""FastAPI dependencies for API key authentication and scope enforcement."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from api.app.api_keys.service import APIKeyService
from api.app.core.config import Settings
from api.app.core.exceptions import AuthenticationError
from api.app.db.models import APIKey, User
from api.app.db.session import get_db
from api.app.dependencies.model_dependencies import get_app_settings


_BEARER_SCHEME = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class AuthenticatedAPIKeyContext:
    """Resolved principal context for an API-key-authenticated request."""

    user: Optional[User]
    api_key: Optional[APIKey]
    authenticated: bool


def require_api_key(required_scope: str = "predict:write"):
    """Build a FastAPI dependency enforcing Bearer API key authentication and scope."""

    def _dependency(
        credentials: HTTPAuthorizationCredentials | None = Depends(_BEARER_SCHEME),
        db: Session = Depends(get_db),
        settings: Settings = Depends(get_app_settings),
    ) -> AuthenticatedAPIKeyContext:
        if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
            if settings.allow_unauthenticated_predict_in_dev and settings.app_env == "development":
                return AuthenticatedAPIKeyContext(user=None, api_key=None, authenticated=False)
            raise AuthenticationError("Missing Bearer API key in Authorization header.")

        raw_key = credentials.credentials.strip()
        user, key_record = APIKeyService.verify_presented_key(
            db,
            raw_key=raw_key,
            required_scope=required_scope,
            settings=settings,
        )
        return AuthenticatedAPIKeyContext(user=user, api_key=key_record, authenticated=True)

    return _dependency
