"""Add verified gap development workspaces and snapshot provenance columns across Phases 1-7.

Revision ID: d9f3b2a81e10
Revises: c7e2a9b41d05
Create Date: 2026-12-19 23:20:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "d9f3b2a81e10"
down_revision: Union[str, Sequence[str], None] = "c7e2a9b41d05"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    json_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")

    op.create_table(
        "gap_development_workspaces",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("research_gap_id", sa.Uuid(), nullable=False),
        sa.Column("gap_version_id", sa.Uuid(), nullable=False),
        sa.Column("finalized_snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("snapshot_digest", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=400), nullable=False),
        sa.Column("current_stage", sa.String(length=40), server_default="hypothesis", nullable=False),
        sa.Column("stage_statuses", json_type, nullable=False),
        sa.Column("stage_history", json_type, nullable=False),
        sa.Column("selected_hypothesis_id", sa.Uuid(), nullable=True),
        sa.Column("selected_solution_id", sa.Uuid(), nullable=True),
        sa.Column("selected_methodology_id", sa.Uuid(), nullable=True),
        sa.Column("selected_model_design_id", sa.Uuid(), nullable=True),
        sa.Column("selected_architecture_version_id", sa.Uuid(), nullable=True),
        sa.Column("selected_dataset_version_id", sa.Uuid(), nullable=True),
        sa.Column("selected_dataset_split_id", sa.Uuid(), nullable=True),
        sa.Column("selected_environment_id", sa.Uuid(), nullable=True),
        sa.Column("selected_code_project_id", sa.Uuid(), nullable=True),
        sa.Column("selected_code_version_id", sa.Uuid(), nullable=True),
        sa.Column("selected_experiment_id", sa.Uuid(), nullable=True),
        sa.Column("selected_experiment_run_id", sa.Uuid(), nullable=True),
        sa.Column("selected_evaluation_id", sa.Uuid(), nullable=True),
        sa.Column("provenance_summary", json_type, nullable=False),
        sa.Column("status", sa.String(length=30), server_default="active", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "current_stage IN ('hypothesis', 'solution_design', 'methodology', "
            "'architecture', 'experiment_planning', 'implementation', 'evaluation', 'completed')",
            name="ck_gap_dev_workspace_stage",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'superseded', 'completed')",
            name="ck_gap_dev_workspace_status",
        ),
        sa.ForeignKeyConstraint(["finalized_snapshot_id"], ["gap_finalized_snapshots.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["gap_version_id"], ["research_gap_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["research_gap_id"], ["research_gaps.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("finalized_snapshot_id", name="uq_gap_dev_workspace_snapshot"),
    )
    op.create_index("ix_gap_dev_workspace_owner_id", "gap_development_workspaces", ["owner_id"])
    op.create_index("ix_gap_dev_workspace_owner_project", "gap_development_workspaces", ["owner_id", "project_id"])
    op.create_index("ix_gap_dev_workspace_gap", "gap_development_workspaces", ["research_gap_id", "created_at"])

    # Provenance columns on research_hypotheses (research_gap_id, gap_version_id, finalized_snapshot_id already exist)
    op.add_column("research_hypotheses", sa.Column("snapshot_digest", sa.String(length=64), nullable=True))
    op.add_column("research_hypotheses", sa.Column("development_workspace_id", sa.Uuid(), nullable=True))
    op.create_index("ix_research_hypotheses_dev_ws", "research_hypotheses", ["development_workspace_id"])

    for table in (
        "solution_designs",
        "research_methodologies",
        "model_designs",
        "research_code_projects",
        "research_experiments",
    ):
        op.add_column(table, sa.Column("research_gap_id", sa.Uuid(), nullable=True))
        op.add_column(table, sa.Column("finalized_snapshot_id", sa.Uuid(), nullable=True))
        op.add_column(table, sa.Column("snapshot_digest", sa.String(length=64), nullable=True))
        op.add_column(table, sa.Column("development_workspace_id", sa.Uuid(), nullable=True))
        op.create_index(f"ix_{table}_research_gap_id", table, ["research_gap_id"])
        op.create_index(f"ix_{table}_dev_ws", table, ["development_workspace_id"])


def downgrade() -> None:
    for table in (
        "research_experiments",
        "research_code_projects",
        "model_designs",
        "research_methodologies",
        "solution_designs",
    ):
        op.drop_index(f"ix_{table}_dev_ws", table_name=table)
        op.drop_index(f"ix_{table}_research_gap_id", table_name=table)
        op.drop_column(table, "development_workspace_id")
        op.drop_column(table, "snapshot_digest")
        op.drop_column(table, "finalized_snapshot_id")
        op.drop_column(table, "research_gap_id")

    op.drop_index("ix_research_hypotheses_dev_ws", table_name="research_hypotheses")
    op.drop_column("research_hypotheses", "development_workspace_id")
    op.drop_column("research_hypotheses", "snapshot_digest")

    op.drop_index("ix_gap_dev_workspace_gap", table_name="gap_development_workspaces")
    op.drop_index("ix_gap_dev_workspace_owner_project", table_name="gap_development_workspaces")
    op.drop_index("ix_gap_dev_workspace_owner_id", table_name="gap_development_workspaces")
    op.drop_table("gap_development_workspaces")
