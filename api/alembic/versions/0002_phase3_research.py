"""Add Phase 3 research job, artifact, evaluation run, and usage tracking columns.

Revision ID: 0002_phase3_research
Revises: 0001_phase2_auth
Create Date: 2026-12-08 02:00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0002_phase3_research"
down_revision = "0001_phase2_auth"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "research_jobs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("api_key_id", sa.Uuid(as_uuid=True), sa.ForeignKey("api_keys.id", ondelete="SET NULL"), nullable=True),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("job_type", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="queued"),
        sa.Column("progress_percent", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("current_stage", sa.String(length=120), nullable=True),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("worker_id", sa.String(length=80), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("parameters", sa.JSON(), nullable=False),
        sa.Column("result_summary", sa.JSON(), nullable=True),
        sa.Column("error_code", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.String(length=500), nullable=True),
        sa.Column("execution_duration_ms", sa.Float(), nullable=True),
        sa.Column("workspace_rel_dir", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "job_type IN ('enhancement_batch', 'optimization', 'evaluation')",
            name="ck_research_jobs_job_type",
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed', 'cancelled')",
            name="ck_research_jobs_status",
        ),
    )
    op.create_index("ix_research_jobs_user_id", "research_jobs", ["user_id"], unique=False)
    op.create_index("ix_research_jobs_api_key_id", "research_jobs", ["api_key_id"], unique=False)
    op.create_index("ix_research_jobs_request_id", "research_jobs", ["request_id"], unique=False)
    op.create_index("ix_research_jobs_job_type", "research_jobs", ["job_type"], unique=False)
    op.create_index("ix_research_jobs_status", "research_jobs", ["status"], unique=False)
    op.create_index("ix_research_jobs_created_at", "research_jobs", ["created_at"], unique=False)
    op.create_index("ix_research_jobs_user_created", "research_jobs", ["user_id", "created_at"], unique=False)
    op.create_index("ix_research_jobs_status_created", "research_jobs", ["status", "created_at"], unique=False)

    op.create_table(
        "research_artifacts",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("job_id", sa.Uuid(as_uuid=True), sa.ForeignKey("research_jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("artifact_type", sa.String(length=48), nullable=False),
        sa.Column("filename", sa.String(length=160), nullable=False),
        sa.Column("content_type", sa.String(length=120), nullable=False),
        sa.Column("storage_rel_path", sa.String(length=255), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256_checksum", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_research_artifacts_job_id", "research_artifacts", ["job_id"], unique=False)
    op.create_index("ix_research_artifacts_user_id", "research_artifacts", ["user_id"], unique=False)
    op.create_index("ix_research_artifacts_storage_rel_path", "research_artifacts", ["storage_rel_path"], unique=True)

    op.create_table(
        "evaluation_runs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("job_id", sa.Uuid(as_uuid=True), sa.ForeignKey("research_jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.Uuid(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("model_id", sa.String(length=80), nullable=False),
        sa.Column("model_architecture", sa.String(length=80), nullable=False),
        sa.Column("checkpoint_sha256", sa.String(length=64), nullable=False),
        sa.Column("dataset_id", sa.String(length=120), nullable=False),
        sa.Column("num_classes", sa.Integer(), nullable=False),
        sa.Column("class_names", sa.JSON(), nullable=False),
        sa.Column("split_protocol", sa.String(length=80), nullable=False),
        sa.Column("evaluation_split", sa.String(length=40), nullable=False),
        sa.Column("preprocessing", sa.String(length=160), nullable=False),
        sa.Column("stochastic_val_aug", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("num_samples", sa.Integer(), nullable=False),
        sa.Column("accuracy", sa.Float(), nullable=False),
        sa.Column("macro_precision", sa.Float(), nullable=False),
        sa.Column("macro_recall", sa.Float(), nullable=False),
        sa.Column("macro_f1", sa.Float(), nullable=False),
        sa.Column("weighted_f1", sa.Float(), nullable=False),
        sa.Column("roc_auc", sa.Float(), nullable=True),
        sa.Column("sensitivity", sa.Float(), nullable=True),
        sa.Column("specificity", sa.Float(), nullable=True),
        sa.Column("inference_seconds", sa.Float(), nullable=False),
        sa.Column("metrics_payload", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_evaluation_runs_job_id", "evaluation_runs", ["job_id"], unique=True)
    op.create_index("ix_evaluation_runs_user_id", "evaluation_runs", ["user_id"], unique=False)
    op.create_index("ix_evaluation_runs_model_id", "evaluation_runs", ["model_id"], unique=False)
    op.create_index("ix_evaluation_runs_dataset_id", "evaluation_runs", ["dataset_id"], unique=False)
    op.create_index("ix_evaluation_runs_created_at", "evaluation_runs", ["created_at"], unique=False)

    op.add_column("usage_records", sa.Column("operation_type", sa.String(length=64), nullable=True))
    op.add_column(
        "usage_records",
        sa.Column("job_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_usage_records_job_id_research_jobs",
        "usage_records",
        "research_jobs",
        ["job_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_usage_records_operation_type", "usage_records", ["operation_type"], unique=False)
    op.create_index("ix_usage_records_job_id", "usage_records", ["job_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_usage_records_job_id", table_name="usage_records")
    op.drop_index("ix_usage_records_operation_type", table_name="usage_records")
    op.drop_constraint("fk_usage_records_job_id_research_jobs", "usage_records", type_="foreignkey")
    op.drop_column("usage_records", "job_id")
    op.drop_column("usage_records", "operation_type")

    op.drop_index("ix_evaluation_runs_created_at", table_name="evaluation_runs")
    op.drop_index("ix_evaluation_runs_dataset_id", table_name="evaluation_runs")
    op.drop_index("ix_evaluation_runs_model_id", table_name="evaluation_runs")
    op.drop_index("ix_evaluation_runs_user_id", table_name="evaluation_runs")
    op.drop_index("ix_evaluation_runs_job_id", table_name="evaluation_runs")
    op.drop_table("evaluation_runs")

    op.drop_index("ix_research_artifacts_storage_rel_path", table_name="research_artifacts")
    op.drop_index("ix_research_artifacts_user_id", table_name="research_artifacts")
    op.drop_index("ix_research_artifacts_job_id", table_name="research_artifacts")
    op.drop_table("research_artifacts")

    op.drop_index("ix_research_jobs_status_created", table_name="research_jobs")
    op.drop_index("ix_research_jobs_user_created", table_name="research_jobs")
    op.drop_index("ix_research_jobs_created_at", table_name="research_jobs")
    op.drop_index("ix_research_jobs_status", table_name="research_jobs")
    op.drop_index("ix_research_jobs_job_type", table_name="research_jobs")
    op.drop_index("ix_research_jobs_request_id", table_name="research_jobs")
    op.drop_index("ix_research_jobs_api_key_id", table_name="research_jobs")
    op.drop_index("ix_research_jobs_user_id", table_name="research_jobs")
    op.drop_table("research_jobs")
