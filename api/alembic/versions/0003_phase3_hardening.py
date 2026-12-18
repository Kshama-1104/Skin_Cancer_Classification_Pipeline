"""Phase 3 hardening: leases, worker PID, dataset content hash, and expiry/quota indexes.

Revision ID: 0003_phase3_hardening
Revises: 0002_phase3_research
Create Date: 2026-12-08 02:30:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0003_phase3_hardening"
down_revision = "0002_phase3_research"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("research_jobs", sa.Column("worker_pid", sa.Integer(), nullable=True))
    op.add_column("research_jobs", sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="2"))
    op.add_column("research_jobs", sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_research_jobs_lease_expires_at", "research_jobs", ["lease_expires_at"], unique=False)
    op.create_index("ix_research_jobs_expires_at", "research_jobs", ["expires_at"], unique=False)
    op.create_index("ix_research_jobs_user_status", "research_jobs", ["user_id", "status"], unique=False)
    op.create_index("ix_research_jobs_status_lease", "research_jobs", ["status", "lease_expires_at"], unique=False)

    op.create_index("ix_research_artifacts_expires_at", "research_artifacts", ["expires_at"], unique=False)

    op.add_column(
        "evaluation_runs",
        sa.Column("dataset_sha256", sa.String(length=64), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_column("evaluation_runs", "dataset_sha256")

    op.drop_index("ix_research_artifacts_expires_at", table_name="research_artifacts")

    op.drop_index("ix_research_jobs_status_lease", table_name="research_jobs")
    op.drop_index("ix_research_jobs_user_status", table_name="research_jobs")
    op.drop_index("ix_research_jobs_expires_at", table_name="research_jobs")
    op.drop_index("ix_research_jobs_lease_expires_at", table_name="research_jobs")
    op.drop_column("research_jobs", "lease_expires_at")
    op.drop_column("research_jobs", "max_attempts")
    op.drop_column("research_jobs", "worker_pid")
