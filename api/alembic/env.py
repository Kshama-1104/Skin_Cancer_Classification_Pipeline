"""Alembic migration environment for Phase 2 Core AI Platform API."""

from __future__ import annotations

from logging.config import fileConfig
import os
from pathlib import Path
import sys
from typing import Dict

from alembic import context
from sqlalchemy import engine_from_config, pool

API_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = API_DIR.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from api.app.core.config import Settings  # noqa: E402
from api.app.core.secrets import apply_secrets_manager_overrides  # noqa: E402
from api.app.db.base import Base  # noqa: E402
from api.app.db import models as _models  # noqa: E402,F401
from api.app.db.session import resolve_postgres_connect_args  # noqa: E402


config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _load_migration_settings() -> Settings:
    """Resolve database + TLS settings for Alembic without requiring API-only secrets."""
    apply_secrets_manager_overrides()
    settings = Settings()
    env_url = os.environ.get("DATABASE_URL")
    if env_url and env_url.strip():
        settings = settings.model_copy(update={"database_url": env_url.strip()})
    return settings


def get_database_url() -> str:
    return _load_migration_settings().database_url


def resolve_migration_connect_args(settings: Settings) -> Dict[str, str]:
    """Enforce PostgreSQL TLS certificate verification in staging/production while keeping dev/SQLite working."""
    if settings.database_url.startswith("sqlite"):
        return {}
    return resolve_postgres_connect_args(settings)


def run_migrations_offline() -> None:
    url = get_database_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    settings = _load_migration_settings()
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = settings.database_url
    connect_args = resolve_migration_connect_args(settings)
    connectable = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=connect_args,
    )

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
