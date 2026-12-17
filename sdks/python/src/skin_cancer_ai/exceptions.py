"""Typed SDK exception hierarchy with automatic credential redaction."""

from __future__ import annotations

import re
from typing import Iterable, Optional

_BEARER_RE = re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._-]+")
_API_KEY_RE = re.compile(r"\bsk_(?:live|test)_[A-Za-z0-9._-]+\b")


def redact_secrets(text: str, *, secrets: Iterable[Optional[str]] = ()) -> str:
    """Scrub Bearer tokens, API keys, and explicit secret values from strings."""
    cleaned = text
    for secret in secrets:
        if secret and len(secret) >= 4:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = _BEARER_RE.sub(r"\1[REDACTED]", cleaned)
    cleaned = _API_KEY_RE.sub("[REDACTED_API_KEY]", cleaned)
    return cleaned


class SkinCancerAIError(Exception):
    """Base exception raised by the Skin Cancer Classification AI Python SDK."""

    def __init__(
        self,
        message: str,
        *,
        status_code: Optional[int] = None,
        error_code: Optional[str] = None,
        request_id: Optional[str] = None,
        detail: Optional[str] = None,
        retry_after: Optional[int] = None,
        secrets: Iterable[Optional[str]] = (),
    ) -> None:
        secret_tuple = tuple(s for s in secrets if s)
        self.message = redact_secrets(message, secrets=secret_tuple)
        self.status_code = status_code
        self.error_code = error_code
        self.request_id = request_id
        self.detail = redact_secrets(detail, secrets=secret_tuple) if detail else None
        self.retry_after = retry_after
        super().__init__(self.message)

    def __str__(self) -> str:
        parts = [self.message]
        meta: list[str] = []
        if self.status_code is not None:
            meta.append(f"status={self.status_code}")
        if self.error_code:
            meta.append(f"error_code={self.error_code}")
        if self.request_id:
            meta.append(f"request_id={self.request_id}")
        if self.retry_after is not None:
            meta.append(f"retry_after={self.retry_after}s")
        if meta:
            parts.append(f"({', '.join(meta)})")
        return " ".join(parts)

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}("
            f"message={self.message!r}, "
            f"status_code={self.status_code!r}, "
            f"error_code={self.error_code!r}, "
            f"request_id={self.request_id!r}, "
            f"retry_after={self.retry_after!r})"
        )


class AuthenticationError(SkinCancerAIError):
    """Raised on HTTP 401/403 authentication, verification, or scope failures."""


class ValidationError(SkinCancerAIError):
    """Raised on client validation errors (400, 413, 415, 422) or invalid local inputs."""


class NotFoundError(SkinCancerAIError):
    """Raised on HTTP 404 resource lookup errors (e.g., unknown model_id)."""


class RateLimitError(SkinCancerAIError):
    """Raised on HTTP 429 rate-limit or quota-exceeded responses."""


class ServerError(SkinCancerAIError):
    """Raised on HTTP 5xx server or upstream availability failures."""


class APIConnectionError(SkinCancerAIError):
    """Raised when the client cannot connect to or communicate with the API server."""


class APITimeoutError(SkinCancerAIError):
    """Raised when an HTTP request exceeds the configured timeout budget."""
