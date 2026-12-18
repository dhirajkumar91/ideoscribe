"""Add Phase 4 Model Design and Architecture Version tables.

Revision ID: a3b9d7e42c04
Revises: f2a7c8d91e03
Create Date: 2026-12-16 16:30:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "a3b9d7e42c04"
down_revision: Union[str, Sequence[str], None] = "f2a7c8d91e03"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "model_designs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column(
            "hypothesis_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_hypotheses.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "solution_design_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("solution_designs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "methodology_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_methodologies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "dataset_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("dataset_versions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "environment_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_environments.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("model_name", sa.String(length=200), nullable=False),
        sa.Column("strategy", sa.String(length=40), nullable=False),
        sa.Column("pretrained_justification", sa.Text(), nullable=False, server_default=""),
        sa.Column("framework", sa.String(length=40), nullable=False, server_default="pytorch"),
        sa.Column("architecture_spec", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("validation_report", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("estimated_resources", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("review_status", sa.String(length=30), nullable=False, server_default="proposed"),
        sa.Column("review_notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("version_number", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "strategy != 'pretrained_adaptation' OR length(trim(pretrained_justification)) > 0",
            name="ck_model_design_pretrained_justification",
        ),
    )
    op.create_index("ix_model_designs_owner_id", "model_designs", ["owner_id"])
    op.create_index("ix_model_designs_owner_project", "model_designs", ["owner_id", "project_id"])
    op.create_index("ix_model_designs_solution", "model_designs", ["solution_design_id"])
    op.create_index("ix_model_designs_methodology", "model_designs", ["methodology_id"])

    op.create_table(
        "model_architecture_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "model_design_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("model_designs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column(
            "parent_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("model_architecture_versions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("strategy", sa.String(length=40), nullable=False),
        sa.Column("framework", sa.String(length=40), nullable=False),
        sa.Column("architecture_spec", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("validation_report", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("estimated_resources", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("review_status", sa.String(length=30), nullable=False, server_default="proposed"),
        sa.Column("change_summary", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("is_locked", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("model_design_id", "version_number", name="uq_model_arch_version_number"),
    )
    op.create_index("ix_model_arch_versions_owner_id", "model_architecture_versions", ["owner_id"])
    op.create_index("ix_model_arch_versions_design_created", "model_architecture_versions", ["model_design_id", "created_at"])
    op.create_index("ix_model_arch_versions_project", "model_architecture_versions", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_model_arch_versions_project", table_name="model_architecture_versions")
    op.drop_index("ix_model_arch_versions_design_created", table_name="model_architecture_versions")
    op.drop_index("ix_model_arch_versions_owner_id", table_name="model_architecture_versions")
    op.drop_table("model_architecture_versions")

    op.drop_index("ix_model_designs_methodology", table_name="model_designs")
    op.drop_index("ix_model_designs_solution", table_name="model_designs")
    op.drop_index("ix_model_designs_owner_project", table_name="model_designs")
    op.drop_index("ix_model_designs_owner_id", table_name="model_designs")
    op.drop_table("model_designs")
