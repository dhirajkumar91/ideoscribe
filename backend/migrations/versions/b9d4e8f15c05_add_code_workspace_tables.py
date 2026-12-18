"""Add Phase 5 research code projects, versions, and file metadata tables.

Revision ID: b9d4e8f15c05
Revises: a3b9d7e42c04
Create Date: 2026-12-16 16:45:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "b9d4e8f15c05"
down_revision: Union[str, Sequence[str], None] = "a3b9d7e42c04"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "research_code_projects",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "model_design_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("model_designs.id", ondelete="CASCADE"),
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
            "methodology_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_methodologies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("framework", sa.String(length=40), nullable=False),
        sa.Column("storage_uri", sa.String(length=1000), nullable=False),
        sa.Column("current_version_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("validation_status", sa.String(length=30), nullable=False, server_default="pending"),
        sa.Column("validation_report", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("review_status", sa.String(length=30), nullable=False, server_default="proposed"),
        sa.Column("review_notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_research_code_projects_owner_id", "research_code_projects", ["owner_id"])
    op.create_index("ix_research_code_projects_owner_project", "research_code_projects", ["owner_id", "project_id"])
    op.create_index("ix_research_code_projects_model", "research_code_projects", ["model_design_id"])

    op.create_table(
        "code_generation_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "code_project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_code_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column(
            "parent_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("code_generation_versions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(length=40), nullable=False, server_default="committed"),
        sa.Column("is_approved", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("manifest", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("files_snapshot", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("validation_report", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("repair_proposal", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("change_summary", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("code_project_id", "version_number", name="uq_code_gen_version_number"),
    )
    op.create_index("ix_code_generation_versions_owner_id", "code_generation_versions", ["owner_id"])
    op.create_index("ix_code_gen_versions_project", "code_generation_versions", ["code_project_id", "created_at"])

    op.create_table(
        "code_workspace_files",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "code_project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_code_projects.id", ondelete="CASCADE"),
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
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("code_project_id", "relative_path", name="uq_code_workspace_file_path"),
    )
    op.create_index("ix_code_workspace_files_owner_id", "code_workspace_files", ["owner_id"])
    op.create_index("ix_code_workspace_files_project", "code_workspace_files", ["code_project_id"])


def downgrade() -> None:
    op.drop_index("ix_code_workspace_files_project", table_name="code_workspace_files")
    op.drop_index("ix_code_workspace_files_owner_id", table_name="code_workspace_files")
    op.drop_table("code_workspace_files")

    op.drop_index("ix_code_gen_versions_project", table_name="code_generation_versions")
    op.drop_index("ix_code_generation_versions_owner_id", table_name="code_generation_versions")
    op.drop_table("code_generation_versions")

    op.drop_index("ix_research_code_projects_model", table_name="research_code_projects")
    op.drop_index("ix_research_code_projects_owner_project", table_name="research_code_projects")
    op.drop_index("ix_research_code_projects_owner_id", table_name="research_code_projects")
    op.drop_table("research_code_projects")
