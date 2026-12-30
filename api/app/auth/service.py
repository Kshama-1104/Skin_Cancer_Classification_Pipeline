"""Authentication, refresh-token rotation, reuse detection, and admin user service."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional, Tuple
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.app.auth.security import (
    create_access_token,
    create_refresh_token,
    decode_jwt_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from api.app.core.config import Settings
from api.app.core.exceptions import (
    AuthenticationError,
    AuthorizationError,
    ConflictError,
    ResourceNotFoundError,
    ValidationApiError,
)
from api.app.core.logging import get_logger
from api.app.db.models import RefreshTokenSession, User, VALID_ROLES


LOGGER = get_logger("auth_service")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def normalize_email(email: str) -> str:
    return email.strip().lower()


class AuthService:
    """Database-backed user authentication and rotating refresh session service."""

    @staticmethod
    def register_user(db: Session, *, email: str, password: str, full_name: str) -> User:
        normalized = normalize_email(email)
        cleaned_name = full_name.strip()
        if not cleaned_name:
            raise ValidationApiError("Full name must not be empty.")

        existing = db.scalar(select(User).where(User.email == normalized))
        if existing is not None:
            raise ConflictError("An account with this email already exists.")

        user = User(
            email=normalized,
            password_hash=hash_password(password),
            full_name=cleaned_name,
            role="developer",  # Public registration always defaults to developer
            is_active=True,
            is_verified=False,
        )
        db.add(user)
        try:
            db.flush()
        except IntegrityError as exc:
            db.rollback()
            raise ConflictError("An account with this email already exists.") from exc
        db.refresh(user)
        LOGGER.info("Registered new developer account (user_id=%s)", user.id)
        return user

    @staticmethod
    def create_user_with_role(
        db: Session,
        *,
        email: str,
        password: str,
        full_name: str,
        role: str,
        is_verified: bool = True,
    ) -> User:
        """Controlled internal/CLI user creation helper allowing explicit role assignment."""
        if role not in VALID_ROLES:
            raise ValidationApiError(f"Unsupported role '{role}'.")
        normalized = normalize_email(email)
        if db.scalar(select(User).where(User.email == normalized)) is not None:
            raise ConflictError("An account with this email already exists.")
        user = User(
            email=normalized,
            password_hash=hash_password(password),
            full_name=full_name.strip(),
            role=role,
            is_active=True,
            is_verified=is_verified,
        )
        db.add(user)
        try:
            db.flush()
        except IntegrityError as exc:
            db.rollback()
            raise ConflictError("An account with this email already exists.") from exc
        db.refresh(user)
        return user

    @staticmethod
    def login(
        db: Session,
        *,
        email: str,
        password: str,
        settings: Settings,
    ) -> Tuple[str, str, User]:
        normalized = normalize_email(email)
        user = db.scalar(select(User).where(User.email == normalized))
        if user is None or not verify_password(password, user.password_hash):
            # Never reveal whether an email address exists
            raise AuthenticationError("Invalid email or password.")
        if not user.is_active:
            raise AuthorizationError("Account is disabled.")
        if settings.effective_require_email_verification and not user.is_verified:
            raise AuthorizationError("Account verification is required.")

        now = _utcnow()
        user.last_login_at = now
        family_id = uuid.uuid4()

        access_token, _, _ = create_access_token(
            user_id=user.id,
            role=user.role,
            settings=settings,
        )
        refresh_token, _, refresh_exp = create_refresh_token(
            user_id=user.id,
            role=user.role,
            family_id=family_id,
            settings=settings,
        )

        session_row = RefreshTokenSession(
            user_id=user.id,
            token_hash=hash_refresh_token(refresh_token),
            family_id=family_id,
            expires_at=refresh_exp,
        )
        db.add(session_row)
        db.flush()
        db.refresh(user)
        LOGGER.info("User login succeeded (user_id=%s)", user.id)
        return access_token, refresh_token, user

    @staticmethod
    def refresh(
        db: Session,
        *,
        refresh_token: str,
        settings: Settings,
    ) -> Tuple[str, str, User]:
        payload = decode_jwt_token(refresh_token, settings=settings, expected_type="refresh")
        token_digest = hash_refresh_token(refresh_token)
        dialect = db.bind.dialect.name if db.bind is not None else "sqlite"
        stmt = select(RefreshTokenSession).where(RefreshTokenSession.token_hash == token_digest)
        if dialect == "postgresql":
            stmt = stmt.with_for_update()
        session_row = db.scalar(stmt)
        if session_row is None:
            raise AuthenticationError("Refresh session is invalid.")

        now = _utcnow()
        # Reuse detection: if token was already rotated or revoked, revoke entire family
        if session_row.revoked_at is not None or session_row.replaced_by_id is not None:
            db.execute(
                update(RefreshTokenSession)
                .where(
                    RefreshTokenSession.family_id == session_row.family_id,
                    RefreshTokenSession.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
            db.commit()
            LOGGER.warning(
                "Refresh token reuse detected; revoked session family (user_id=%s, family_id=%s)",
                session_row.user_id,
                session_row.family_id,
            )
            raise AuthenticationError("Refresh token reuse detected; session has been revoked.")

        expires_at = _as_utc(session_row.expires_at)
        if expires_at is None or expires_at <= now:
            session_row.revoked_at = now
            db.commit()
            raise AuthenticationError("Refresh token has expired.")

        user = db.scalar(select(User).where(User.id == session_row.user_id))
        if user is None or not user.is_active:
            session_row.revoked_at = now
            db.commit()
            raise AuthenticationError("User account is inactive or unavailable.")
        if settings.effective_require_email_verification and not user.is_verified:
            session_row.revoked_at = now
            db.commit()
            raise AuthorizationError("Account verification is required.")

        if str(user.id) != str(payload.get("sub")):
            raise AuthenticationError("Refresh token subject mismatch.")

        access_token, _, _ = create_access_token(
            user_id=user.id,
            role=user.role,
            settings=settings,
        )
        new_refresh_token, _, new_exp = create_refresh_token(
            user_id=user.id,
            role=user.role,
            family_id=session_row.family_id,
            settings=settings,
        )

        family_id = session_row.family_id
        session_id = session_row.id
        owner_user_id = session_row.user_id

        new_session = RefreshTokenSession(
            user_id=user.id,
            token_hash=hash_refresh_token(new_refresh_token),
            family_id=family_id,
            expires_at=new_exp,
        )
        db.add(new_session)
        db.flush()

        cas = db.execute(
            update(RefreshTokenSession)
            .where(
                RefreshTokenSession.id == session_id,
                RefreshTokenSession.revoked_at.is_(None),
                RefreshTokenSession.replaced_by_id.is_(None),
            )
            .values(revoked_at=now, replaced_by_id=new_session.id)
        )
        if cas.rowcount != 1:
            db.rollback()
            db.execute(
                update(RefreshTokenSession)
                .where(
                    RefreshTokenSession.family_id == family_id,
                    RefreshTokenSession.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
            db.commit()
            LOGGER.warning(
                "Concurrent refresh token reuse detected; revoked session family (user_id=%s, family_id=%s)",
                owner_user_id,
                family_id,
            )
            raise AuthenticationError("Refresh token reuse detected; session has been revoked.")
        db.flush()
        return access_token, new_refresh_token, user

    @staticmethod
    def logout(
        db: Session,
        *,
        user: User,
        refresh_token: Optional[str],
        settings: Settings,
    ) -> None:
        now = _utcnow()
        if refresh_token:
            payload = decode_jwt_token(refresh_token, settings=settings, expected_type="refresh")
            if str(payload.get("sub")) != str(user.id):
                raise AuthorizationError("Cannot revoke another user's refresh session.")
            digest = hash_refresh_token(refresh_token)
            session_row = db.scalar(
                select(RefreshTokenSession).where(
                    RefreshTokenSession.token_hash == digest,
                    RefreshTokenSession.user_id == user.id,
                )
            )
            if session_row is None:
                raise AuthenticationError("Refresh session not found.")
            db.execute(
                update(RefreshTokenSession)
                .where(
                    RefreshTokenSession.family_id == session_row.family_id,
                    RefreshTokenSession.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
            db.flush()
            return

        db.execute(
            update(RefreshTokenSession)
            .where(
                RefreshTokenSession.user_id == user.id,
                RefreshTokenSession.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        db.flush()

    @staticmethod
    def list_users_admin(db: Session, *, limit: int = 50, offset: int = 0) -> Tuple[int, List[User]]:
        total = int(db.scalar(select(func.count()).select_from(User)) or 0)
        rows = list(
            db.scalars(
                select(User).order_by(User.created_at.desc()).offset(offset).limit(limit)
            )
        )
        return total, rows

    @staticmethod
    def update_user_admin(
        db: Session,
        *,
        user_id: uuid.UUID,
        role: Optional[str] = None,
        is_active: Optional[bool] = None,
        is_verified: Optional[bool] = None,
    ) -> User:
        user = db.scalar(select(User).where(User.id == user_id))
        if user is None:
            raise ResourceNotFoundError("User not found.")
        if role is not None:
            if role not in VALID_ROLES:
                raise ValidationApiError(f"Unsupported role '{role}'.")
            user.role = role
        if is_active is not None:
            user.is_active = is_active
        if is_verified is not None:
            user.is_verified = is_verified
        db.flush()
        db.refresh(user)
        return user
