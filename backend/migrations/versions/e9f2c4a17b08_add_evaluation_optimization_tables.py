"""Add Phase 8 evaluation, statistical analysis, ablation, error analysis, robustness, and HPO tables.

Revision ID: e9f2c4a17b08
Revises: d4e8b1f29a07
Create Date: 2026-12-16 22:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "e9f2c4a17b08"
down_revision: Union[str, Sequence[str], None] = "d4e8b1f29a07"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    json_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")

    op.create_table(
        "model_evaluations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("experiment_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("execution_job_id", sa.Uuid(), nullable=False),
        sa.Column("code_generation_version_id", sa.Uuid(), nullable=False),
        sa.Column("architecture_version_id", sa.Uuid(), nullable=False),
        sa.Column("dataset_version_id", sa.Uuid(), nullable=False),
        sa.Column("dataset_split_id", sa.Uuid(), nullable=False),
        sa.Column("split_name", sa.String(length=60), nullable=False),
        sa.Column("task_type", sa.String(length=40), nullable=False),
        sa.Column("domain_id", sa.String(length=64), nullable=False, server_default="general"),
        sa.Column("is_final_test_evaluation", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("sample_count", sa.Integer(), nullable=False),
        sa.Column("source_prediction_artifact_id", sa.Uuid(), nullable=True),
        sa.Column("per_sample_storage_uri", sa.String(length=1000), nullable=False, server_default=""),
        sa.Column("per_sample_sha256", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("evaluation_protocol", json_type, nullable=False),
        sa.Column("reproducibility_fingerprint", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("verification_status", sa.String(length=30), nullable=False, server_default="verified"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["architecture_version_id"], ["model_architecture_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["code_generation_version_id"], ["code_generation_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["dataset_split_id"], ["dataset_splits.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["dataset_version_id"], ["dataset_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["execution_job_id"], ["execution_jobs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["experiment_id"], ["research_experiments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_id"], ["experiment_runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_prediction_artifact_id"], ["execution_artifacts.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_model_evaluations_owner_id", "model_evaluations", ["owner_id"])
    op.create_index("ix_model_evaluations_owner_project", "model_evaluations", ["owner_id", "project_id"])
    op.create_index("ix_model_evaluations_run_created", "model_evaluations", ["run_id", "created_at"])

    op.create_table(
        "evaluation_metric_results",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("evaluation_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("metric_name", sa.String(length=120), nullable=False),
        sa.Column("metric_value", sa.Float(), nullable=False),
        sa.Column("unit", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("definition_version", sa.String(length=64), nullable=False),
        sa.Column("aggregation_method", sa.String(length=40), nullable=False, server_default="dataset"),
        sa.Column("higher_is_better", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("sample_count", sa.Integer(), nullable=False),
        sa.Column("details", json_type, nullable=False),
        sa.ForeignKeyConstraint(["evaluation_id"], ["model_evaluations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_eval_metric_results_eval", "evaluation_metric_results", ["evaluation_id", "metric_name"])

    op.create_table(
        "statistical_analysis_reports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("candidate_evaluation_id", sa.Uuid(), nullable=False),
        sa.Column("baseline_evaluation_id", sa.Uuid(), nullable=False),
        sa.Column("metric_name", sa.String(length=120), nullable=False),
        sa.Column("test_method", sa.String(length=60), nullable=False),
        sa.Column("null_hypothesis", sa.Text(), nullable=False),
        sa.Column("alternative_hypothesis", sa.Text(), nullable=False),
        sa.Column("alpha", sa.Float(), nullable=False),
        sa.Column("paired", sa.Boolean(), nullable=False),
        sa.Column("sample_count", sa.Integer(), nullable=False),
        sa.Column("degrees_of_freedom", sa.Float(), nullable=True),
        sa.Column("test_statistic", sa.Float(), nullable=True),
        sa.Column("p_value", sa.Float(), nullable=True),
        sa.Column("adjusted_p_value", sa.Float(), nullable=True),
        sa.Column("multiple_testing_correction", sa.String(length=40), nullable=False, server_default="holm"),
        sa.Column("statistically_significant", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("confidence_interval", json_type, nullable=False),
        sa.Column("candidate_ci", json_type, nullable=False),
        sa.Column("effect_size", json_type, nullable=False),
        sa.Column("assumptions", json_type, nullable=False),
        sa.Column("limitations", json_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["baseline_evaluation_id"], ["model_evaluations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["candidate_evaluation_id"], ["model_evaluations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_stat_reports_cand_eval", "statistical_analysis_reports", ["candidate_evaluation_id"])
    op.create_index("ix_stat_reports_owner_id", "statistical_analysis_reports", ["owner_id"])
    op.create_index("ix_stat_reports_owner_project", "statistical_analysis_reports", ["owner_id", "project_id"])

    op.create_table(
        "ablation_studies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("experiment_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("baseline_run_id", sa.Uuid(), nullable=False),
        sa.Column("baseline_architecture_version_id", sa.Uuid(), nullable=False),
        sa.Column("baseline_evaluation_id", sa.Uuid(), nullable=True),
        sa.Column("target_metric", sa.String(length=120), nullable=False),
        sa.Column("baseline_metric_value", sa.Float(), nullable=True),
        sa.Column("controlled_conditions", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("warnings", json_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["baseline_architecture_version_id"], ["model_architecture_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["baseline_evaluation_id"], ["model_evaluations.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["baseline_run_id"], ["experiment_runs.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["experiment_id"], ["research_experiments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ablation_studies_exp", "ablation_studies", ["experiment_id", "created_at"])
    op.create_index("ix_ablation_studies_owner_id", "ablation_studies", ["owner_id"])

    op.create_table(
        "ablation_variants",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("study_id", sa.Uuid(), nullable=False),
        sa.Column("experiment_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("evaluation_id", sa.Uuid(), nullable=True),
        sa.Column("architecture_version_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("variant_name", sa.String(length=200), nullable=False),
        sa.Column("removed_components", json_type, nullable=False),
        sa.Column("modified_components", json_type, nullable=False),
        sa.Column("target_metric_value", sa.Float(), nullable=True),
        sa.Column("delta_vs_baseline", sa.Float(), nullable=True),
        sa.Column("controlled_comparison", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("confounders", json_type, nullable=False),
        sa.ForeignKeyConstraint(["architecture_version_id"], ["model_architecture_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["evaluation_id"], ["model_evaluations.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["experiment_id"], ["research_experiments.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["run_id"], ["experiment_runs.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["study_id"], ["ablation_studies.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ablation_variants_study", "ablation_variants", ["study_id"])

    op.create_table(
        "error_analysis_reports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("evaluation_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("source_prediction_artifact_id", sa.Uuid(), nullable=False),
        sa.Column("group_by_field", sa.String(length=80), nullable=False),
        sa.Column("summary_json", json_type, nullable=False),
        sa.Column("examples", json_type, nullable=False),
        sa.Column("researcher_annotations", json_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["evaluation_id"], ["model_evaluations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_id"], ["experiment_runs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_prediction_artifact_id"], ["execution_artifacts.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_error_reports_eval", "error_analysis_reports", ["evaluation_id", "created_at"])
    op.create_index("ix_error_reports_owner_id", "error_analysis_reports", ["owner_id"])

    op.create_table(
        "robustness_evaluations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("experiment_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("baseline_evaluation_id", sa.Uuid(), nullable=False),
        sa.Column("original_dataset_version_id", sa.Uuid(), nullable=False),
        sa.Column("domain_id", sa.String(length=64), nullable=False),
        sa.Column("transformation_id", sa.String(length=120), nullable=False),
        sa.Column("transformation_parameters", json_type, nullable=False),
        sa.Column("transformation_sha256", sa.String(length=64), nullable=False),
        sa.Column("severity_level", sa.Float(), nullable=False),
        sa.Column("random_seed", sa.Integer(), nullable=False),
        sa.Column("perturbed_predictions_artifact_id", sa.Uuid(), nullable=False),
        sa.Column("baseline_metrics", json_type, nullable=False),
        sa.Column("perturbed_metrics", json_type, nullable=False),
        sa.Column("degradation_deltas", json_type, nullable=False),
        sa.Column("original_dataset_mutated", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["baseline_evaluation_id"], ["model_evaluations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["experiment_id"], ["research_experiments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["original_dataset_version_id"], ["dataset_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["perturbed_predictions_artifact_id"], ["execution_artifacts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_id"], ["experiment_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_robustness_evals_base", "robustness_evaluations", ["baseline_evaluation_id", "created_at"])
    op.create_index("ix_robustness_evals_owner_id", "robustness_evaluations", ["owner_id"])

    op.create_table(
        "optimization_studies",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("experiment_id", sa.Uuid(), nullable=False),
        sa.Column("base_config_version_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("strategy", sa.String(length=40), nullable=False),
        sa.Column("objective_metric", sa.String(length=120), nullable=False),
        sa.Column("direction", sa.String(length=20), nullable=False),
        sa.Column("evaluation_split", sa.String(length=60), nullable=False),
        sa.Column("search_space", json_type, nullable=False),
        sa.Column("trial_budget", sa.Integer(), nullable=False),
        sa.Column("max_concurrent_trials", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("time_budget_seconds", sa.Integer(), nullable=False),
        sa.Column("compute_budget_cpu_seconds", sa.Integer(), nullable=False),
        sa.Column("early_stopping_patience", sa.Integer(), nullable=False),
        sa.Column("seed", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="awaiting_approval"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["base_config_version_id"], ["experiment_config_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["experiment_id"], ["research_experiments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_opt_studies_exp", "optimization_studies", ["experiment_id", "created_at"])
    op.create_index("ix_opt_studies_owner_id", "optimization_studies", ["owner_id"])
    op.create_index("ix_opt_studies_owner_project", "optimization_studies", ["owner_id", "project_id"])

    op.create_table(
        "optimization_trials",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("study_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("trial_number", sa.Integer(), nullable=False),
        sa.Column("config_version_id", sa.Uuid(), nullable=True),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("execution_job_id", sa.Uuid(), nullable=True),
        sa.Column("params", json_type, nullable=False),
        sa.Column("rung_epoch_limit", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("bracket", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("objective_value", sa.Float(), nullable=True),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="planned"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["config_version_id"], ["experiment_config_versions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["execution_job_id"], ["execution_jobs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["run_id"], ["experiment_runs.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["study_id"], ["optimization_studies.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("study_id", "trial_number", name="uq_opt_trial_number"),
    )
    op.create_index("ix_opt_trials_study", "optimization_trials", ["study_id", "trial_number"])

    op.create_table(
        "model_optimization_proposals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("evaluation_id", sa.Uuid(), nullable=False),
        sa.Column("experiment_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("architecture_version_id", sa.Uuid(), nullable=False),
        sa.Column("category", sa.String(length=60), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("origin", sa.String(length=60), nullable=False, server_default="researcher_or_agent_hypothesis"),
        sa.Column("proposed_change", json_type, nullable=False),
        sa.Column("observed_evidence", json_type, nullable=False),
        sa.Column("expected_effect_hypothesis", sa.Text(), nullable=False),
        sa.Column("reasoning", sa.Text(), nullable=False),
        sa.Column("estimated_resource_implications", json_type, nullable=False),
        sa.Column("validation_plan", sa.Text(), nullable=False),
        sa.Column("risks", json_type, nullable=False),
        sa.Column("approval_status", sa.String(length=30), nullable=False, server_default="pending"),
        sa.Column("review_notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("resulting_config_version_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["architecture_version_id"], ["model_architecture_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["evaluation_id"], ["model_evaluations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["experiment_id"], ["research_experiments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["resulting_config_version_id"], ["experiment_config_versions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["run_id"], ["experiment_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_opt_proposals_eval", "model_optimization_proposals", ["evaluation_id", "created_at"])
    op.create_index("ix_opt_proposals_owner_id", "model_optimization_proposals", ["owner_id"])

    op.create_table(
        "evaluation_reports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("evaluation_id", sa.Uuid(), nullable=False),
        sa.Column("experiment_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("report_json", json_type, nullable=False),
        sa.Column("warnings", json_type, nullable=False),
        sa.Column("limitations", json_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["evaluation_id"], ["model_evaluations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["experiment_id"], ["research_experiments.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["run_id"], ["experiment_runs.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("evaluation_id", name="uq_eval_report_evaluation"),
    )
    op.create_index("ix_eval_reports_owner_project", "evaluation_reports", ["owner_id", "project_id"])


def downgrade() -> None:
    op.drop_table("evaluation_reports")
    op.drop_table("model_optimization_proposals")
    op.drop_table("optimization_trials")
    op.drop_table("optimization_studies")
    op.drop_table("robustness_evaluations")
    op.drop_table("error_analysis_reports")
    op.drop_table("ablation_variants")
    op.drop_table("ablation_studies")
    op.drop_table("statistical_analysis_reports")
    op.drop_table("evaluation_metric_results")
    op.drop_table("model_evaluations")
