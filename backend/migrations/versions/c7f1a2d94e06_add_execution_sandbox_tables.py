"""Add Phase 6 execution jobs, events, bounded logs, artifacts, resource samples, and image cache tables.

Revision ID: c7f1a2d94e06
Revises: b9d4e8f15c05
Create Date: 2026-12-16 17:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "c7f1a2d94e06"
down_revision: Union[str, Sequence[str], None] = "b9d4e8f15c05"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "execution_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "code_project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_code_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "code_generation_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("code_generation_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "architecture_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("model_architecture_versions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "dataset_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("dataset_versions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "dataset_split_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("dataset_splits.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "methodology_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_methodologies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "environment_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_environments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "retried_from_job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("execution_jobs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("framework", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="pending"),
        sa.Column("execution_config", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("resource_policy", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("sandbox_id", sa.String(length=200), nullable=True),
        sa.Column("worker_id", sa.String(length=120), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_seconds", sa.Float(), nullable=True),
        sa.Column("exit_code", sa.Integer(), nullable=True),
        sa.Column("failure_category", sa.String(length=60), nullable=True),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column("cancellation_reason", sa.Text(), nullable=True),
        sa.Column("execution_provenance", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("output_manifest", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_execution_jobs_owner_id", "execution_jobs", ["owner_id"])
    op.create_index("ix_execution_jobs_owner_project", "execution_jobs", ["owner_id", "project_id"])
    op.create_index("ix_execution_jobs_status_created", "execution_jobs", ["status", "created_at"])
    op.create_index("ix_execution_jobs_code_project", "execution_jobs", ["code_project_id"])

    op.create_table(
        "execution_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("execution_jobs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("from_status", sa.String(length=30), nullable=True),
        sa.Column("to_status", sa.String(length=30), nullable=False),
        sa.Column("message", sa.Text(), nullable=False, server_default=""),
        sa.Column("details", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_execution_events_owner", "execution_events", ["owner_id"])
    op.create_index("ix_execution_events_job_created", "execution_events", ["job_id", "created_at"])

    op.create_table(
        "execution_log_entries",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("execution_jobs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("stream", sa.String(length=20), nullable=False, server_default="stdout"),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("redacted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("job_id", "seq", name="uq_execution_log_job_seq"),
    )
    op.create_index("ix_execution_log_entries_owner_id", "execution_log_entries", ["owner_id"])
    op.create_index("ix_execution_logs_job_seq", "execution_log_entries", ["job_id", "seq"])

    op.create_table(
        "execution_artifacts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("execution_jobs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("relative_path", sa.String(length=500), nullable=False),
        sa.Column("artifact_type", sa.String(length=60), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("media_type", sa.String(length=120), nullable=False),
        sa.Column("storage_uri", sa.String(length=1000), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_execution_artifacts_owner_id", "execution_artifacts", ["owner_id"])
    op.create_index("ix_execution_artifacts_job", "execution_artifacts", ["job_id", "created_at"])
    op.create_index("ix_execution_artifacts_project", "execution_artifacts", ["project_id"])

    op.create_table(
        "execution_resource_samples",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "job_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("execution_jobs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("host_availability", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("container_limits", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("container_usage", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_execution_resource_samples_owner_id", "execution_resource_samples", ["owner_id"])
    op.create_index("ix_execution_res_samples_job_time", "execution_resource_samples", ["job_id", "recorded_at"])

    op.create_table(
        "execution_environment_images",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column(
            "environment_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_environments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("framework", sa.String(length=40), nullable=False),
        sa.Column("base_image", sa.String(length=200), nullable=False),
        sa.Column("dependency_hash", sa.String(length=64), nullable=False),
        sa.Column("image_tag", sa.String(length=200), nullable=False),
        sa.Column("image_digest", sa.String(length=200), nullable=False, server_default=""),
        sa.Column("dependency_lock", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("environment_id", "dependency_hash", name="uq_exec_env_image_dep_hash"),
    )
    op.create_index("ix_execution_environment_images_owner_id", "execution_environment_images", ["owner_id"])
    op.create_index("ix_exec_env_images_env", "execution_environment_images", ["environment_id"])


def downgrade() -> None:
    op.drop_index("ix_exec_env_images_env", table_name="execution_environment_images")
    op.drop_index("ix_execution_environment_images_owner_id", table_name="execution_environment_images")
    op.drop_table("execution_environment_images")

    op.drop_index("ix_execution_res_samples_job_time", table_name="execution_resource_samples")
    op.drop_index("ix_execution_resource_samples_owner_id", table_name="execution_resource_samples")
    op.drop_table("execution_resource_samples")

    op.drop_index("ix_execution_artifacts_project", table_name="execution_artifacts")
    op.drop_index("ix_execution_artifacts_job", table_name="execution_artifacts")
    op.drop_index("ix_execution_artifacts_owner_id", table_name="execution_artifacts")
    op.drop_table("execution_artifacts")

    op.drop_index("ix_execution_logs_job_seq", table_name="execution_log_entries")
    op.drop_index("ix_execution_log_entries_owner_id", table_name="execution_log_entries")
    op.drop_table("execution_log_entries")

    op.drop_index("ix_execution_events_job_created", table_name="execution_events")
    op.drop_index("ix_execution_events_owner", table_name="execution_events")
    op.drop_table("execution_events")

    op.drop_index("ix_execution_jobs_code_project", table_name="execution_jobs")
    op.drop_index("ix_execution_jobs_status_created", table_name="execution_jobs")
    op.drop_index("ix_execution_jobs_owner_project", table_name="execution_jobs")
    op.drop_index("ix_execution_jobs_owner_id", table_name="execution_jobs")
    op.drop_table("execution_jobs")
