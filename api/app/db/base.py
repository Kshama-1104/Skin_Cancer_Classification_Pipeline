"""SQLAlchemy 2.x declarative base."""

from __future__ import annotations

from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    """Base class for all Phase 2 ORM models."""
