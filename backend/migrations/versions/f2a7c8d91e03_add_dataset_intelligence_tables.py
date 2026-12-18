"""Add Phase 3 Dataset Intelligence tables.

Revision ID: f2a7c8d91e03
Revises: e1f4a9c28b02
Create Date: 2026-12-16 16:15:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "f2a7c8d91e03"
down_revision: Union[str, Sequence[str], None] = "e1f4a9c28b02"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "research_datasets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("domain_id", sa.String(length=64), nullable=False, server_default="general"),
        sa.Column("format_name", sa.String(length=40), nullable=False),
        sa.Column("latest_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_research_datasets_owner_id", "research_datasets", ["owner_id"])
    op.create_index("ix_research_datasets_owner_project", "research_datasets", ["owner_id", "project_id"])

    op.create_table(
        "dataset_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "dataset_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_datasets.id", ondelete="CASCADE"),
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
            sa.ForeignKey("dataset_versions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("storage_uri", sa.String(length=1000), nullable=False),
        sa.Column("relative_path", sa.String(length=1000), nullable=False),
        sa.Column("filename", sa.String(length=500), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("file_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("manifest", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("schema_summary", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("inspection_report_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="ready"),
        sa.Column("is_locked", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("dataset_id", "version_number", name="uq_dataset_version_number"),
    )
    op.create_index("ix_dataset_versions_owner_id", "dataset_versions", ["owner_id"])
    op.create_index("ix_dataset_versions_dataset_created", "dataset_versions", ["dataset_id", "created_at"])
    op.create_index("ix_dataset_versions_project", "dataset_versions", ["project_id"])

    op.create_table(
        "dataset_inspection_reports",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "dataset_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_datasets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("dataset_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("domain_id", sa.String(length=64), nullable=False, server_default="general"),
        sa.Column("detected_format", sa.String(length=40), nullable=False),
        sa.Column("measured_facts", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("inferred_suggestions", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("validation_status", sa.String(length=30), nullable=False, server_default="pending"),
        sa.Column("validation_report", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_dataset_inspection_reports_owner_id", "dataset_inspection_reports", ["owner_id"])
    op.create_index("ix_dataset_inspection_dataset", "dataset_inspection_reports", ["dataset_id", "created_at"])
    op.create_index("ix_dataset_inspection_version", "dataset_inspection_reports", ["version_id"])

    op.create_table(
        "dataset_splits",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "dataset_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_datasets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("dataset_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("strategy", sa.String(length=40), nullable=False),
        sa.Column("random_seed", sa.Integer(), nullable=False, server_default="42"),
        sa.Column("split_ratios", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("grouping_column", sa.String(length=200), nullable=True),
        sa.Column("stratification_column", sa.String(length=200), nullable=True),
        sa.Column("record_counts", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("split_assignments", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("leakage_check_passed", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="proposed"),
        sa.Column("approved_by", sa.String(length=64), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_dataset_splits_owner_id", "dataset_splits", ["owner_id"])
    op.create_index("ix_dataset_splits_version", "dataset_splits", ["version_id", "created_at"])
    op.create_index("ix_dataset_splits_project", "dataset_splits", ["project_id"])

    op.create_table(
        "methodology_dataset_links",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "methodology_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_methodologies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "dataset_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("dataset_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("compatibility_status", sa.String(length=30), nullable=False, server_default="compatible"),
        sa.Column("compatibility_report", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("researcher_approved", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("methodology_id", "dataset_version_id", name="uq_methodology_dataset_version"),
    )
    op.create_index("ix_methodology_dataset_links_owner_id", "methodology_dataset_links", ["owner_id"])
    op.create_index("ix_methodology_dataset_project", "methodology_dataset_links", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_methodology_dataset_project", table_name="methodology_dataset_links")
    op.drop_index("ix_methodology_dataset_links_owner_id", table_name="methodology_dataset_links")
    op.drop_table("methodology_dataset_links")

    op.drop_index("ix_dataset_splits_project", table_name="dataset_splits")
    op.drop_index("ix_dataset_splits_version", table_name="dataset_splits")
    op.drop_index("ix_dataset_splits_owner_id", table_name="dataset_splits")
    op.drop_table("dataset_splits")

    op.drop_index("ix_dataset_inspection_version", table_name="dataset_inspection_reports")
    op.drop_index("ix_dataset_inspection_dataset", table_name="dataset_inspection_reports")
    op.drop_index("ix_dataset_inspection_reports_owner_id", table_name="dataset_inspection_reports")
    op.drop_table("dataset_inspection_reports")

    op.drop_index("ix_dataset_versions_project", table_name="dataset_versions")
    op.drop_index("ix_dataset_versions_dataset_created", table_name="dataset_versions")
    op.drop_index("ix_dataset_versions_owner_id", table_name="dataset_versions")
    op.drop_table("dataset_versions")

    op.drop_index("ix_research_datasets_owner_project", table_name="research_datasets")
    op.drop_index("ix_research_datasets_owner_id", table_name="research_datasets")
    op.drop_table("research_datasets")
