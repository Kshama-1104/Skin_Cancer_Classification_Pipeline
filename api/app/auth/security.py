"""Argon2id password hashing, JWT issuance/validation, and token digest helpers."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import re
from typing import Any, Dict, Optional, Tuple
import uuid

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
import jwt

from api.app.core.config import ALLOWED_JWT_ALGORITHMS, Settings
from api.app.core.exceptions import AuthenticationError, ValidationApiError


_PASSWORD_HASHER = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2)
_HAS_LETTER_RE = re.compile(r"[A-Za-z]")
_HAS_DIGIT_RE = re.compile(r"\d")


def validate_password_strength(password: str) -> None:
    """Enforce reasonable baseline password strength requirements."""
    if not password or "\x00" in password:
        raise ValidationApiError("Password contains invalid characters.")
    if len(password) < 8 or len(password) > 128:
        raise ValidationApiError("Password must be between 8 and 128 characters long.")
    if not _HAS_LETTER_RE.search(password) or not _HAS_DIGIT_RE.search(password):
        raise ValidationApiError("Password must include at least one letter and one digit.")


def hash_password(plain_password: str) -> str:
    """Validate strength and hash password using Argon2id."""
    validate_password_strength(plain_password)
    return _PASSWORD_HASHER.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify plaintext password against stored Argon2id hash in constant time."""
    if not plain_password or not password_hash:
        return False
    try:
        return _PASSWORD_HASHER.verify(password_hash, plain_password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def create_access_token(
    *,
    user_id: uuid.UUID | str,
    role: str,
    settings: Settings,
    expires_delta: Optional[timedelta] = None,
) -> Tuple[str, str, datetime]:
    """Issue a short-lived signed JWT access token."""
    now = datetime.now(timezone.utc)
    delta = expires_delta if expires_delta is not None else timedelta(minutes=settings.access_token_expire_minutes)
    expires_at = now + delta
    jti = str(uuid.uuid4())
    payload: Dict[str, Any] = {
        "sub": str(user_id),
        "role": role,
        "type": "access",
        "jti": jti,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    encoded = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return encoded, jti, expires_at


def create_refresh_token(
    *,
    user_id: uuid.UUID | str,
    role: str,
    family_id: uuid.UUID | str,
    settings: Settings,
    expires_delta: Optional[timedelta] = None,
) -> Tuple[str, str, datetime]:
    """Issue a signed JWT refresh token bound to a rotation family."""
    now = datetime.now(timezone.utc)
    delta = expires_delta if expires_delta is not None else timedelta(days=settings.refresh_token_expire_days)
    expires_at = now + delta
    jti = str(uuid.uuid4())
    payload: Dict[str, Any] = {
        "sub": str(user_id),
        "role": role,
        "type": "refresh",
        "fam": str(family_id),
        "jti": jti,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
        "iat": int(now.timestamp()),
        "exp": int(expires_at.timestamp()),
    }
    encoded = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return encoded, jti, expires_at


def decode_jwt_token(
    token: str,
    *,
    settings: Settings,
    expected_type: str,
) -> Dict[str, Any]:
    """Validate signature, restricted algorithm, issuer, audience, expiry, and token type."""
    if settings.jwt_algorithm not in ALLOWED_JWT_ALGORITHMS:
        raise AuthenticationError("Unsupported JWT signing algorithm configured.")
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=list(ALLOWED_JWT_ALGORITHMS),
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            options={"require": ["sub", "role", "type", "jti", "exp", "iat", "iss", "aud"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise AuthenticationError("Authentication token has expired.") from exc
    except jwt.InvalidTokenError as exc:
        raise AuthenticationError("Invalid authentication token.") from exc

    if payload.get("type") != expected_type:
        raise AuthenticationError("Invalid token type.")
    return payload


def hash_refresh_token(raw_token: str) -> str:
    """Compute SHA-256 digest of a refresh token for database storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def verify_digest_constant_time(digest_a: str, digest_b: str) -> bool:
    """Constant-time comparison for hexadecimal digests."""
    return hmac.compare_digest(digest_a.encode("utf-8"), digest_b.encode("utf-8"))
