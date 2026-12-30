"""SQLAlchemy 2.x engine, session lifecycle, PostgreSQL TLS verification, and FastAPI DB dependency."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Generator

from fastapi import Request
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from api.app.core.config import Settings
from api.app.core.logging import get_logger, redact_sensitive_text


LOGGER = get_logger("db.session")


def resolve_postgres_connect_args(settings: Settings) -> Dict[str, str]:
    """Validate and resolve psycopg TLS connection parameters for PostgreSQL."""
    effective_sslmode, effective_rootcert = settings.resolve_db_tls_settings()
    url_obj = make_url(settings.database_url)
    q_sslmode = url_obj.query.get("sslmode")
    q_rootcert = url_obj.query.get("sslrootcert")

    if settings.app_env in ("production", "staging"):
        if effective_sslmode != "verify-full":
            raise RuntimeError(
                f"PostgreSQL TLS requires sslmode=verify-full in {settings.app_env} (got {effective_sslmode!r})."
            )
        if not effective_rootcert or not Path(effective_rootcert).is_file():
            raise RuntimeError(
                f"PostgreSQL TLS requires a valid CA certificate file in {settings.app_env}."
            )

    connect_args: Dict[str, str] = {}
    if effective_sslmode and not q_sslmode:
        connect_args["sslmode"] = effective_sslmode
    if effective_rootcert and not q_rootcert:
        connect_args["sslrootcert"] = effective_rootcert
    return connect_args


def create_db_engine(settings: Settings) -> Engine:
    """Create a SQLAlchemy Engine configured for PostgreSQL TLS or isolated SQLite tests."""
    url = settings.database_url
    if url.startswith("sqlite"):
        kwargs = {
            "connect_args": {"check_same_thread": False},
            "echo": settings.db_echo,
            "future": True,
        }
        if url in ("sqlite://", "sqlite:///:memory:"):
            kwargs["poolclass"] = StaticPool
        return create_engine(url, **kwargs)

    connect_args: Dict[str, Any] = dict(resolve_postgres_connect_args(settings))
    connect_args.setdefault("connect_timeout", 5)
    return create_engine(
        url,
        connect_args=connect_args,
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        echo=settings.db_echo,
        future=True,
    )


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Build a synchronous SQLAlchemy session factory."""
    return sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db(request: Request) -> Generator[Session, None, None]:
    """Yield a transactional SQLAlchemy Session scoped to one HTTP request."""
    session_factory: sessionmaker[Session] = request.app.state.session_factory
    db = session_factory()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def check_database_connection(engine: Engine) -> bool:
    """Verify live database connectivity with a lightweight SELECT 1 probe."""
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception as exc:
        LOGGER.warning(
            "Database readiness check failed (%s): %s",
            type(exc).__name__,
            redact_sensitive_text(str(exc)),
        )
        return False
