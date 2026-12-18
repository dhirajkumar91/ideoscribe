"""Add Phase 7 experiment tracking, immutable configs, runs, metrics, lineage, and reproducibility tables.

Revision ID: d4e8b1f29a07
Revises: c7f1a2d94e06
Create Date: 2026-12-16 17:15:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "d4e8b1f29a07"
down_revision: Union[str, Sequence[str], None] = "c7f1a2d94e06"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    json_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")

    op.create_table(
        "research_experiments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("hypothesis_id", sa.Uuid(), nullable=False),
        sa.Column("solution_design_id", sa.Uuid(), nullable=False),
        sa.Column("methodology_id", sa.Uuid(), nullable=False),
        sa.Column("model_design_id", sa.Uuid(), nullable=False),
        sa.Column("dataset_version_id", sa.Uuid(), nullable=False),
        sa.Column("dataset_split_id", sa.Uuid(), nullable=False),
        sa.Column("environment_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("research_objective", sa.Text(), nullable=False),
        sa.Column("framework", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="active"),
        sa.Column("current_config_version_id", sa.Uuid(), nullable=True),
        sa.Column("tags", json_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["dataset_split_id"], ["dataset_splits.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["dataset_version_id"], ["dataset_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["environment_id"], ["research_environments.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["hypothesis_id"], ["research_hypotheses.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["methodology_id"], ["research_methodologies.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["model_design_id"], ["model_designs.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["solution_design_id"], ["solution_designs.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_research_experiments_owner_id", "research_experiments", ["owner_id"])
    op.create_index("ix_research_experiments_owner_project", "research_experiments", ["owner_id", "project_id"])
    op.create_index("ix_research_experiments_status_created", "research_experiments", ["status", "created_at"])

    op.create_table(
        "experiment_config_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("experiment_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("parent_version_id", sa.Uuid(), nullable=True),
        sa.Column("architecture_version_id", sa.Uuid(), nullable=False),
        sa.Column("code_generation_version_id", sa.Uuid(), nullable=False),
        sa.Column("dataset_version_id", sa.Uuid(), nullable=False),
        sa.Column("dataset_split_id", sa.Uuid(), nullable=False),
        sa.Column("environment_id", sa.Uuid(), nullable=False),
        sa.Column("methodology_version", sa.Integer(), nullable=True),
        sa.Column("configuration_json", json_type, nullable=False),
        sa.Column("config_sha256", sa.String(length=64), nullable=False),
        sa.Column("change_summary", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["architecture_version_id"], ["model_architecture_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["code_generation_version_id"], ["code_generation_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["dataset_split_id"], ["dataset_splits.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["dataset_version_id"], ["dataset_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["environment_id"], ["research_environments.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["experiment_id"], ["research_experiments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["parent_version_id"], ["experiment_config_versions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("experiment_id", "version_number", name="uq_exp_config_version_num"),
    )
    op.create_index("ix_exp_config_versions_exp_created", "experiment_config_versions", ["experiment_id", "created_at"])
    op.create_index("ix_exp_config_versions_owner", "experiment_config_versions", ["owner_id"])

    op.create_table(
        "experiment_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("experiment_id", sa.Uuid(), nullable=False),
        sa.Column("config_version_id", sa.Uuid(), nullable=False),
        sa.Column("execution_job_id", sa.Uuid(), nullable=False),
        sa.Column("retried_from_run_id", sa.Uuid(), nullable=True),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("run_number", sa.Integer(), nullable=False),
        sa.Column("code_generation_version_id", sa.Uuid(), nullable=False),
        sa.Column("architecture_version_id", sa.Uuid(), nullable=False),
        sa.Column("dataset_version_id", sa.Uuid(), nullable=False),
        sa.Column("dataset_split_id", sa.Uuid(), nullable=False),
        sa.Column("environment_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="queued"),
        sa.Column("execution_config", json_type, nullable=False),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["architecture_version_id"], ["model_architecture_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["code_generation_version_id"], ["code_generation_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["config_version_id"], ["experiment_config_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["dataset_split_id"], ["dataset_splits.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["dataset_version_id"], ["dataset_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["environment_id"], ["research_environments.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["execution_job_id"], ["execution_jobs.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["experiment_id"], ["research_experiments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["retried_from_run_id"], ["experiment_runs.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("execution_job_id", name="uq_exp_run_execution_job"),
        sa.UniqueConstraint("experiment_id", "run_number", name="uq_exp_run_number"),
    )
    op.create_index("ix_experiment_runs_exp_created", "experiment_runs", ["experiment_id", "created_at"])
    op.create_index("ix_experiment_runs_owner_id", "experiment_runs", ["owner_id"])
    op.create_index("ix_experiment_runs_owner_project", "experiment_runs", ["owner_id", "project_id"])
    op.create_index("ix_experiment_runs_status", "experiment_runs", ["status"])

    op.create_table(
        "experiment_metrics",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("experiment_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("execution_job_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("metric_name", sa.String(length=120), nullable=False),
        sa.Column("metric_value", sa.Float(), nullable=False),
        sa.Column("metric_type", sa.String(length=40), nullable=False, server_default="scalar"),
        sa.Column("metric_unit", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("dataset_split", sa.String(length=60), nullable=False),
        sa.Column("evaluation_phase", sa.String(length=30), nullable=False),
        sa.Column("step", sa.Integer(), nullable=True),
        sa.Column("epoch", sa.Integer(), nullable=True),
        sa.Column("source_type", sa.String(length=30), nullable=False),
        sa.Column("verification_status", sa.String(length=30), nullable=False, server_default="reported"),
        sa.Column("source_artifact_id", sa.Uuid(), nullable=True),
        sa.Column("source_file", sa.String(length=400), nullable=False, server_default=""),
        sa.Column("used_for_selection", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["execution_job_id"], ["execution_jobs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["experiment_id"], ["research_experiments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_id"], ["experiment_runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_artifact_id"], ["execution_artifacts.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_experiment_metrics_exp", "experiment_metrics", ["experiment_id", "metric_name"])
    op.create_index("ix_experiment_metrics_owner", "experiment_metrics", ["owner_id", "project_id"])
    op.create_index("ix_experiment_metrics_run", "experiment_metrics", ["run_id", "metric_name"])

    op.create_table(
        "experiment_metric_series",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("metric_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("point_index", sa.Integer(), nullable=False),
        sa.Column("step", sa.Integer(), nullable=True),
        sa.Column("epoch", sa.Integer(), nullable=True),
        sa.Column("value", sa.Float(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["metric_id"], ["experiment_metrics.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_id"], ["experiment_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_exp_metric_series_metric_step", "experiment_metric_series", ["metric_id", "point_index"])
    op.create_index("ix_exp_metric_series_run", "experiment_metric_series", ["run_id"])

    op.create_table(
        "experiment_lineage",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("parent_experiment_id", sa.Uuid(), nullable=False),
        sa.Column("child_experiment_id", sa.Uuid(), nullable=False),
        sa.Column("relationship_type", sa.String(length=40), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint("parent_experiment_id != child_experiment_id", name="ck_exp_lineage_no_self_loop"),
        sa.ForeignKeyConstraint(["child_experiment_id"], ["research_experiments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["parent_experiment_id"], ["research_experiments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("parent_experiment_id", "child_experiment_id", name="uq_exp_lineage_pair"),
    )
    op.create_index("ix_exp_lineage_child", "experiment_lineage", ["child_experiment_id"])
    op.create_index("ix_exp_lineage_owner_id", "experiment_lineage", ["owner_id"])
    op.create_index("ix_exp_lineage_project", "experiment_lineage", ["project_id"])

    op.create_table(
        "experiment_reproducibility_manifests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("experiment_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("config_version_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("fingerprint_sha256", sa.String(length=64), nullable=False),
        sa.Column("manifest_json", json_type, nullable=False),
        sa.Column("dimensions", json_type, nullable=False),
        sa.Column("missing_fields", json_type, nullable=False),
        sa.Column("limitations", json_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["config_version_id"], ["experiment_config_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["experiment_id"], ["research_experiments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_id"], ["experiment_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id", name="uq_exp_repro_manifest_run"),
    )
    op.create_index("ix_exp_repro_exp", "experiment_reproducibility_manifests", ["experiment_id"])
    op.create_index("ix_exp_repro_owner_project", "experiment_reproducibility_manifests", ["owner_id", "project_id"])


def downgrade() -> None:
    op.drop_table("experiment_reproducibility_manifests")
    op.drop_table("experiment_lineage")
    op.drop_table("experiment_metric_series")
    op.drop_table("experiment_metrics")
    op.drop_table("experiment_runs")
    op.drop_table("experiment_config_versions")
    op.drop_table("research_experiments")
