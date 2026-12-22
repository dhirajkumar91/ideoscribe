"""Add multi-agent orchestration, paper analysis batch, and research context package tables.

Revision ID: f4b8c1d29a40
Revises: e2a4c7b91f30
Create Date: 2026-12-22 03:15:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "f4b8c1d29a40"
down_revision: Union[str, Sequence[str], None] = "e2a4c7b91f30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    json_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")

    op.create_table(
        "agent_tasks",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("correlation_id", sa.String(length=80), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column(
            "project_id",
            sa.Uuid(),
            sa.ForeignKey("research_projects.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True),
        sa.Column("intent", sa.String(length=80), nullable=False),
        sa.Column("domain", sa.String(length=80), nullable=False, server_default="general"),
        sa.Column("selected_supervisor", sa.String(length=64), nullable=True),
        sa.Column("selected_agents", json_type, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("input_payload", json_type, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("context_package_id", sa.Uuid(), nullable=True),
        sa.Column("context_snapshot_digest", sa.String(length=64), nullable=True),
        sa.Column("execution_plan", json_type, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("completed_steps", json_type, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("failed_steps", json_type, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("provider_usage", json_type, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("token_budget", json_type, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("execution_budget", json_type, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("final_result", json_type, nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="queued"),
        sa.Column("approval_required", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("approval_status", sa.String(length=32), nullable=True),
        sa.Column("error_category", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("owner_id", "idempotency_key", name="uq_agent_task_owner_idempotency"),
    )
    op.create_index("ix_agent_tasks_correlation_id", "agent_tasks", ["correlation_id"])
    op.create_index("ix_agent_tasks_owner_id", "agent_tasks", ["owner_id"])
    op.create_index("ix_agent_tasks_owner_status_created", "agent_tasks", ["owner_id", "status", "created_at"])
    op.create_index("ix_agent_tasks_project_created", "agent_tasks", ["project_id", "created_at"])

    op.create_table(
        "agent_task_events",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "task_id",
            sa.Uuid(),
            sa.ForeignKey("agent_tasks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("payload", json_type, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_agent_task_events_owner_id", "agent_task_events", ["owner_id"])
    op.create_index("ix_agent_task_events_task_seq", "agent_task_events", ["task_id", "seq"])

    op.create_table(
        "agent_provider_usage",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "task_id",
            sa.Uuid(),
            sa.ForeignKey("agent_tasks.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("role", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("provider", sa.String(length=40), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completion_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("latency_ms", sa.Float(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="succeeded"),
        sa.Column("error_category", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_agent_provider_usage_owner_id", "agent_provider_usage", ["owner_id"])
    op.create_index("ix_agent_provider_usage_prov_created", "agent_provider_usage", ["provider", "model", "created_at"])
    op.create_index("ix_agent_provider_usage_task", "agent_provider_usage", ["task_id"])

    op.create_table(
        "paper_analysis_batches",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column(
            "project_id",
            sa.Uuid(),
            sa.ForeignKey("research_projects.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("task_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="queued"),
        sa.Column("total_papers", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cached_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("completed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_concurrency", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("gap_analysis_id", sa.Uuid(), nullable=True),
        sa.Column("configuration", json_type, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column("cancel_requested", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_paper_batches_owner_id", "paper_analysis_batches", ["owner_id"])
    op.create_index("ix_paper_batches_owner_project", "paper_analysis_batches", ["owner_id", "project_id", "created_at"])

    op.create_table(
        "paper_analysis_batch_items",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "batch_id",
            sa.Uuid(),
            sa.ForeignKey("paper_analysis_batches.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("project_paper_id", sa.Uuid(), nullable=True),
        sa.Column("filename", sa.String(length=500), nullable=False),
        sa.Column("file_path", sa.Text(), nullable=False, server_default=""),
        sa.Column("file_hash", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="uploaded"),
        sa.Column("cached_hit", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("analysis_report_id", sa.Uuid(), nullable=True),
        sa.Column("provider", sa.String(length=40), nullable=True),
        sa.Column("model", sa.String(length=120), nullable=True),
        sa.Column("prompt_version", sa.String(length=64), nullable=False, server_default="paper-analysis-v1"),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_category", sa.String(length=64), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_paper_batch_items_owner_id", "paper_analysis_batch_items", ["owner_id"])
    op.create_index("ix_paper_batch_items_batch_status", "paper_analysis_batch_items", ["batch_id", "status"])
    op.create_index("ix_paper_batch_items_hash", "paper_analysis_batch_items", ["file_hash"])

    op.create_table(
        "research_context_packages",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column(
            "project_id",
            sa.Uuid(),
            sa.ForeignKey("research_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=400), nullable=False),
        sa.Column("current_version_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("latest_version_id", sa.Uuid(), nullable=True),
        sa.Column("latest_digest", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("selected_gap_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_ctx_pkg_owner_id", "research_context_packages", ["owner_id"])
    op.create_index("ix_ctx_pkg_owner_project", "research_context_packages", ["owner_id", "project_id", "created_at"])

    op.create_table(
        "research_context_package_versions",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "package_id",
            sa.Uuid(),
            sa.ForeignKey("research_context_packages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column(
            "project_id",
            sa.Uuid(),
            sa.ForeignKey("research_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("content_checksum", sa.String(length=64), nullable=False),
        sa.Column("immutable_locked", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("payload", json_type, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("refresh_reason", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("package_id", "version_number", name="uq_ctx_pkg_version_num"),
    )
    op.create_index("ix_ctx_pkg_ver_owner_id", "research_context_package_versions", ["owner_id"])
    op.create_index("ix_ctx_pkg_versions_pkg_ver", "research_context_package_versions", ["package_id", "version_number"])


def downgrade() -> None:
    op.drop_table("research_context_package_versions")
    op.drop_table("research_context_packages")
    op.drop_table("paper_analysis_batch_items")
    op.drop_table("paper_analysis_batches")
    op.drop_table("agent_provider_usage")
    op.drop_table("agent_task_events")
    op.drop_table("agent_tasks")
