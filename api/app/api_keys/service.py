"""Cryptographic API key generation, HMAC-SHA256 digest storage, rotation, and revocation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import secrets
import threading
from typing import Dict, List, Optional, Set, Tuple
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from api.app.core.config import Settings
from api.app.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    ConflictError,
    QuotaExceededError,
    ResourceNotFoundError,
    ValidationApiError,
)
from api.app.core.logging import get_logger
from api.app.db.models import APIKey, User


LOGGER = get_logger("api_keys_service")

DEFAULT_SCOPES: List[str] = ["predict:write"]
ROLE_ALLOWED_SCOPES: Dict[str, Set[str]] = {
    "developer": {"predict:write", "models:read", "usage:read"},
    "researcher": {
        "predict:write",
        "models:read",
        "usage:read",
        "research:read",
        "research:write",
        "research:execute",
    },
    "admin": {
        "predict:write",
        "models:read",
        "usage:read",
        "research:read",
        "research:write",
        "research:execute",
        "admin:read",
    },
}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def compute_api_key_hmac(raw_key: str, pepper: str) -> str:
    """Compute keyed HMAC-SHA256 hex digest of a raw API key."""
    return hmac.new(
        pepper.encode("utf-8"),
        raw_key.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


@dataclass(frozen=True)
class GeneratedAPIKeyMaterial:
    """Ephemeral one-time raw key material paired with non-secret prefix and HMAC digest."""

    raw_key: str
    key_prefix: str
    key_hash: str


def generate_api_key_material(settings: Settings) -> GeneratedAPIKeyMaterial:
    """Generate a high-entropy API key (`<prefix><hex12>.<urlsafe32>`) and its HMAC-SHA256 digest."""
    base_prefix = settings.api_key_prefix
    if not base_prefix.endswith("_"):
        base_prefix = f"{base_prefix}_"
    public_id = secrets.token_hex(6)  # 12 hex chars for lookup
    secret_part = secrets.token_urlsafe(32)  # ~256 bits entropy
    key_prefix = f"{base_prefix}{public_id}"
    raw_key = f"{key_prefix}.{secret_part}"
    digest = compute_api_key_hmac(raw_key, settings.api_key_pepper)
    return GeneratedAPIKeyMaterial(raw_key=raw_key, key_prefix=key_prefix, key_hash=digest)


_USER_KEY_LOCKS_GUARD = threading.Lock()
_USER_KEY_LOCKS: Dict[uuid.UUID, threading.Lock] = {}


def _get_user_key_lock(user_id: uuid.UUID) -> threading.Lock:
    with _USER_KEY_LOCKS_GUARD:
        lock = _USER_KEY_LOCKS.get(user_id)
        if lock is None:
            lock = threading.Lock()
            _USER_KEY_LOCKS[user_id] = lock
        return lock


class APIKeyService:
    """Manages API key lifecycle with ownership enforcement and constant-time verification."""

    @staticmethod
    def _validate_scopes_for_role(scopes: Optional[List[str]], role: str) -> List[str]:
        requested = list(dict.fromkeys(scopes)) if scopes else list(DEFAULT_SCOPES)
        if not requested:
            raise ValidationApiError("At least one API key scope must be specified.")
        allowed = ROLE_ALLOWED_SCOPES.get(role, ROLE_ALLOWED_SCOPES["developer"])
        invalid = [s for s in requested if s not in allowed]
        if invalid:
            raise AuthorizationError(f"Requested scopes are not permitted for role '{role}': {invalid}")
        return requested

    @staticmethod
    def create_key(
        db: Session,
        *,
        user: User,
        name: str,
        scopes: Optional[List[str]],
        expires_in_days: Optional[int],
        settings: Settings,
    ) -> Tuple[APIKey, str]:
        if settings.effective_require_email_verification and not user.is_verified:
            raise AuthorizationError("Account verification is required before issuing API keys.")

        cleaned_name = name.strip()
        if not cleaned_name:
            raise ValidationApiError("API key name must not be empty.")

        validated_scopes = APIKeyService._validate_scopes_for_role(scopes, user.role)
        user_lock = _get_user_key_lock(user.id)
        with user_lock:
            dialect = db.bind.dialect.name if db.bind is not None else "sqlite"
            if dialect == "postgresql":
                db.scalar(select(User.id).where(User.id == user.id).with_for_update())

            existing_active = db.scalar(
                select(APIKey).where(
                    APIKey.user_id == user.id,
                    APIKey.name == cleaned_name,
                    APIKey.is_active.is_(True),
                )
            )
            if existing_active is not None:
                raise ConflictError("An active API key with this name already exists.")

            active_count = int(
                db.scalar(
                    select(func.count())
                    .select_from(APIKey)
                    .where(
                        APIKey.user_id == user.id,
                        APIKey.is_active.is_(True),
                        APIKey.revoked_at.is_(None),
                    )
                )
                or 0
            )
            if active_count >= settings.max_active_api_keys_per_user:
                raise QuotaExceededError(
                    f"Maximum active API keys limit reached ({settings.max_active_api_keys_per_user}). "
                    "Revoke an unused key before creating another."
                )

            material = generate_api_key_material(settings)
            expires_at = (_utcnow() + timedelta(days=expires_in_days)) if expires_in_days else None

            record = APIKey(
                user_id=user.id,
                name=cleaned_name,
                key_prefix=material.key_prefix,
                key_hash=material.key_hash,
                scopes=validated_scopes,
                is_active=True,
                expires_at=expires_at,
            )
            db.add(record)
            db.flush()
            db.refresh(record)
            LOGGER.info("Created API key (key_id=%s, prefix=%s, user_id=%s)", record.id, record.key_prefix, user.id)
            return record, material.raw_key

    @staticmethod
    def list_keys(db: Session, *, user: User) -> List[APIKey]:
        return list(
            db.scalars(
                select(APIKey)
                .where(APIKey.user_id == user.id)
                .order_by(APIKey.created_at.desc())
            )
        )

    @staticmethod
    def get_owned_key(db: Session, *, key_id: uuid.UUID, user: User) -> APIKey:
        record = db.scalar(select(APIKey).where(APIKey.id == key_id))
        if record is None:
            raise ResourceNotFoundError("API key not found.")
        if record.user_id != user.id:
            raise AuthorizationError("You do not have permission to access this API key.")
        return record

    @staticmethod
    def revoke_key(db: Session, *, key_id: uuid.UUID, user: User) -> APIKey:
        record = APIKeyService.get_owned_key(db, key_id=key_id, user=user)
        if not record.is_active and record.revoked_at is not None:
            return record
        record.is_active = False
        record.revoked_at = _utcnow()
        db.flush()
        db.refresh(record)
        LOGGER.info("Revoked API key (key_id=%s, prefix=%s, user_id=%s)", record.id, record.key_prefix, user.id)
        return record

    @staticmethod
    def rotate_key(
        db: Session,
        *,
        key_id: uuid.UUID,
        user: User,
        expires_in_days: Optional[int],
        settings: Settings,
    ) -> Tuple[APIKey, str]:
        if settings.effective_require_email_verification and not user.is_verified:
            raise AuthorizationError("Account verification is required before rotating API keys.")

        user_lock = _get_user_key_lock(user.id)
        with user_lock:
            dialect = db.bind.dialect.name if db.bind is not None else "sqlite"
            if dialect == "postgresql":
                db.scalar(select(User.id).where(User.id == user.id).with_for_update())

            stmt = select(APIKey).where(APIKey.id == key_id)
            if dialect == "postgresql":
                stmt = stmt.with_for_update()
            old_record = db.scalar(stmt)
            if old_record is None:
                raise ResourceNotFoundError("API key not found.")
            if old_record.user_id != user.id:
                raise AuthorizationError("You do not have permission to access this API key.")
            if not old_record.is_active or old_record.revoked_at is not None:
                raise ConflictError("Cannot rotate a revoked or inactive API key.")

            now = _utcnow()
            old_expiry = _as_utc(old_record.expires_at)
            if expires_in_days is not None:
                new_expiry = now + timedelta(days=expires_in_days)
            elif old_expiry is not None and old_expiry <= now:
                raise ConflictError(
                    "Cannot rotate an expired API key without specifying a new expires_in_days."
                )
            else:
                new_expiry = old_expiry

            validated_scopes = APIKeyService._validate_scopes_for_role(
                list(old_record.scopes),
                user.role,
            )

            duplicate_active = db.scalar(
                select(APIKey.id).where(
                    APIKey.user_id == user.id,
                    APIKey.name == old_record.name,
                    APIKey.is_active.is_(True),
                    APIKey.id != old_record.id,
                )
            )
            if duplicate_active is not None:
                raise ConflictError("An active API key with this name already exists.")

            old_record.is_active = False
            old_record.revoked_at = now

            material = generate_api_key_material(settings)
            new_record = APIKey(
                user_id=user.id,
                name=old_record.name,
                key_prefix=material.key_prefix,
                key_hash=material.key_hash,
                scopes=validated_scopes,
                is_active=True,
                expires_at=new_expiry,
            )
            db.add(new_record)
            db.flush()
            db.refresh(new_record)
            LOGGER.info(
                "Rotated API key (old_key_id=%s, new_key_id=%s, user_id=%s)",
                old_record.id,
                new_record.id,
                user.id,
            )
            return new_record, material.raw_key

    @staticmethod
    def verify_presented_key(
        db: Session,
        *,
        raw_key: str,
        required_scope: Optional[str],
        settings: Settings,
    ) -> Tuple[User, APIKey]:
        """Verify a raw Bearer API key using constant-time HMAC-SHA256 comparison."""
        if "." not in raw_key:
            # Perform dummy HMAC to avoid short-circuit timing discrepancy
            compute_api_key_hmac(raw_key, settings.api_key_pepper)
            raise AuthenticationError("Invalid API key.")

        prefix, _ = raw_key.split(".", 1)
        record = db.scalar(select(APIKey).where(APIKey.key_prefix == prefix))
        candidate_hash = compute_api_key_hmac(raw_key, settings.api_key_pepper)

        if record is None or not hmac.compare_digest(candidate_hash, record.key_hash):
            raise AuthenticationError("Invalid API key.")

        if not record.is_active or record.revoked_at is not None:
            raise AuthenticationError("API key has been revoked.")

        now = _utcnow()
        expires_at = _as_utc(record.expires_at)
        if expires_at is not None and expires_at <= now:
            raise AuthenticationError("API key has expired.")

        user = db.scalar(select(User).where(User.id == record.user_id))
        if user is None or not user.is_active:
            raise AuthorizationError("API key owner account is inactive.")
        if settings.effective_require_email_verification and not user.is_verified:
            raise AuthorizationError("Account verification is required.")

        if required_scope and required_scope not in (record.scopes or []):
            raise AuthorizationError(f"API key lacks required scope '{required_scope}'.")

        record.last_used_at = now
        db.commit()
        return user, record
