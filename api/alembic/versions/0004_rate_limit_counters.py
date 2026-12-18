"""Phase 5E-14B: distributed PostgreSQL rate_limit_counters table.

Revision ID: 0004_rate_limit_counters
Revises: 0003_phase3_hardening
Create Date: 2026-12-17 00:35:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0004_rate_limit_counters"
down_revision = "0003_phase3_hardening"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rate_limit_counters",
        sa.Column("bucket_key", sa.String(length=160), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("request_count", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("bucket_key", name="pk_rate_limit_counters"),
    )
    op.create_index(
        "ix_rate_limit_counters_expires_at",
        "rate_limit_counters",
        ["expires_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_rate_limit_counters_expires_at", table_name="rate_limit_counters")
    op.drop_table("rate_limit_counters")
