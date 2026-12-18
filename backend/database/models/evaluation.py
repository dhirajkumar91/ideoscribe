"""SQLAlchemy models for Phase 8 Evaluation, Statistics, Ablation, Errors, Robustness, HPO & Proposals."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from database.base import Base

_JSON_VARIANT = JSON().with_variant(JSONB(), "postgresql")


class ModelEvaluation(Base):
    __tablename__ = "model_evaluations"
    __table_args__ = (
        Index("ix_model_evaluations_owner_project", "owner_id", "project_id"),
        Index("ix_model_evaluations_run_created", "run_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("research_projects.id", ondelete="CASCADE"), nullable=False)
    experiment_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("research_experiments.id", ondelete="CASCADE"), nullable=False)
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("experiment_runs.id", ondelete="CASCADE"), nullable=False)
    execution_job_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("execution_jobs.id", ondelete="CASCADE"), nullable=False)
    code_generation_version_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("code_generation_versions.id", ondelete="RESTRICT"), nullable=False)
    architecture_version_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("model_architecture_versions.id", ondelete="RESTRICT"), nullable=False)
    dataset_version_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("dataset_versions.id", ondelete="RESTRICT"), nullable=False)
    dataset_split_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("dataset_splits.id", ondelete="RESTRICT"), nullable=False)
    split_name: Mapped[str] = mapped_column(String(60), nullable=False)
    task_type: Mapped[str] = mapped_column(String(40), nullable=False)
    domain_id: Mapped[str] = mapped_column(String(64), nullable=False, default="general", server_default="general")
    is_final_test_evaluation: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False)
    source_prediction_artifact_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("execution_artifacts.id", ondelete="SET NULL"), nullable=True)
    per_sample_storage_uri: Mapped[str] = mapped_column(String(1000), nullable=False, default="", server_default="")
    per_sample_sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="", server_default="")
    evaluation_protocol: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    reproducibility_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, default="", server_default="")
    verification_status: Mapped[str] = mapped_column(String(30), nullable=False, default="verified", server_default="verified")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class EvaluationMetricResult(Base):
    __tablename__ = "evaluation_metric_results"
    __table_args__ = (
        Index("ix_eval_metric_results_eval", "evaluation_id", "metric_name"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    evaluation_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("model_evaluations.id", ondelete="CASCADE"), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False)
    metric_name: Mapped[str] = mapped_column(String(120), nullable=False)
    metric_value: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str] = mapped_column(String(40), nullable=False, default="", server_default="")
    definition_version: Mapped[str] = mapped_column(String(64), nullable=False)
    aggregation_method: Mapped[str] = mapped_column(String(40), nullable=False, default="dataset", server_default="dataset")
    higher_is_better: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False)
    details: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)


class StatisticalAnalysisReport(Base):
    __tablename__ = "statistical_analysis_reports"
    __table_args__ = (
        Index("ix_stat_reports_cand_eval", "candidate_evaluation_id"),
        Index("ix_stat_reports_owner_project", "owner_id", "project_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("research_projects.id", ondelete="CASCADE"), nullable=False)
    candidate_evaluation_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("model_evaluations.id", ondelete="CASCADE"), nullable=False)
    baseline_evaluation_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("model_evaluations.id", ondelete="CASCADE"), nullable=False)
    metric_name: Mapped[str] = mapped_column(String(120), nullable=False)
    test_method: Mapped[str] = mapped_column(String(60), nullable=False)
    null_hypothesis: Mapped[str] = mapped_column(Text, nullable=False)
    alternative_hypothesis: Mapped[str] = mapped_column(Text, nullable=False)
    alpha: Mapped[float] = mapped_column(Float, nullable=False)
    paired: Mapped[bool] = mapped_column(Boolean, nullable=False)
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False)
    degrees_of_freedom: Mapped[float | None] = mapped_column(Float, nullable=True)
    test_statistic: Mapped[float | None] = mapped_column(Float, nullable=True)
    p_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    adjusted_p_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    multiple_testing_correction: Mapped[str] = mapped_column(String(40), nullable=False, default="holm", server_default="holm")
    statistically_significant: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    confidence_interval: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    candidate_ci: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    effect_size: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    assumptions: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    limitations: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class AblationStudy(Base):
    __tablename__ = "ablation_studies"
    __table_args__ = (
        Index("ix_ablation_studies_exp", "experiment_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("research_projects.id", ondelete="CASCADE"), nullable=False)
    experiment_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("research_experiments.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    baseline_run_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("experiment_runs.id", ondelete="RESTRICT"), nullable=False)
    baseline_architecture_version_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("model_architecture_versions.id", ondelete="RESTRICT"), nullable=False)
    baseline_evaluation_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("model_evaluations.id", ondelete="SET NULL"), nullable=True)
    target_metric: Mapped[str] = mapped_column(String(120), nullable=False)
    baseline_metric_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    controlled_conditions: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    warnings: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class AblationVariant(Base):
    __tablename__ = "ablation_variants"
    __table_args__ = (
        Index("ix_ablation_variants_study", "study_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    study_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("ablation_studies.id", ondelete="CASCADE"), nullable=False)
    experiment_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("research_experiments.id", ondelete="RESTRICT"), nullable=False)
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("experiment_runs.id", ondelete="RESTRICT"), nullable=False)
    evaluation_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("model_evaluations.id", ondelete="SET NULL"), nullable=True)
    architecture_version_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("model_architecture_versions.id", ondelete="RESTRICT"), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False)
    variant_name: Mapped[str] = mapped_column(String(200), nullable=False)
    removed_components: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    modified_components: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    target_metric_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    delta_vs_baseline: Mapped[float | None] = mapped_column(Float, nullable=True)
    controlled_comparison: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    confounders: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)


class ErrorAnalysisReport(Base):
    __tablename__ = "error_analysis_reports"
    __table_args__ = (
        Index("ix_error_reports_eval", "evaluation_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("research_projects.id", ondelete="CASCADE"), nullable=False)
    evaluation_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("model_evaluations.id", ondelete="CASCADE"), nullable=False)
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("experiment_runs.id", ondelete="CASCADE"), nullable=False)
    source_prediction_artifact_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("execution_artifacts.id", ondelete="RESTRICT"), nullable=False)
    group_by_field: Mapped[str] = mapped_column(String(80), nullable=False)
    summary_json: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    examples: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    researcher_annotations: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class RobustnessEvaluation(Base):
    __tablename__ = "robustness_evaluations"
    __table_args__ = (
        Index("ix_robustness_evals_base", "baseline_evaluation_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("research_projects.id", ondelete="CASCADE"), nullable=False)
    experiment_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("research_experiments.id", ondelete="CASCADE"), nullable=False)
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("experiment_runs.id", ondelete="CASCADE"), nullable=False)
    baseline_evaluation_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("model_evaluations.id", ondelete="CASCADE"), nullable=False)
    original_dataset_version_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("dataset_versions.id", ondelete="RESTRICT"), nullable=False)
    domain_id: Mapped[str] = mapped_column(String(64), nullable=False)
    transformation_id: Mapped[str] = mapped_column(String(120), nullable=False)
    transformation_parameters: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    transformation_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    severity_level: Mapped[float] = mapped_column(Float, nullable=False)
    random_seed: Mapped[int] = mapped_column(Integer, nullable=False)
    perturbed_predictions_artifact_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("execution_artifacts.id", ondelete="RESTRICT"), nullable=False)
    baseline_metrics: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    perturbed_metrics: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    degradation_deltas: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    original_dataset_mutated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class OptimizationStudy(Base):
    __tablename__ = "optimization_studies"
    __table_args__ = (
        Index("ix_opt_studies_exp", "experiment_id", "created_at"),
        Index("ix_opt_studies_owner_project", "owner_id", "project_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("research_projects.id", ondelete="CASCADE"), nullable=False)
    experiment_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("research_experiments.id", ondelete="CASCADE"), nullable=False)
    base_config_version_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("experiment_config_versions.id", ondelete="RESTRICT"), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    strategy: Mapped[str] = mapped_column(String(40), nullable=False)
    objective_metric: Mapped[str] = mapped_column(String(120), nullable=False)
    direction: Mapped[str] = mapped_column(String(20), nullable=False)
    evaluation_split: Mapped[str] = mapped_column(String(60), nullable=False)
    search_space: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    trial_budget: Mapped[int] = mapped_column(Integer, nullable=False)
    max_concurrent_trials: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    time_budget_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    compute_budget_cpu_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    early_stopping_patience: Mapped[int] = mapped_column(Integer, nullable=False)
    seed: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="awaiting_approval", server_default="awaiting_approval")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class OptimizationTrial(Base):
    __tablename__ = "optimization_trials"
    __table_args__ = (
        UniqueConstraint("study_id", "trial_number", name="uq_opt_trial_number"),
        Index("ix_opt_trials_study", "study_id", "trial_number"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    study_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("optimization_studies.id", ondelete="CASCADE"), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False)
    trial_number: Mapped[int] = mapped_column(Integer, nullable=False)
    config_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("experiment_config_versions.id", ondelete="SET NULL"), nullable=True)
    run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("experiment_runs.id", ondelete="SET NULL"), nullable=True)
    execution_job_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("execution_jobs.id", ondelete="SET NULL"), nullable=True)
    params: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    rung_epoch_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=10, server_default="10")
    bracket: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    objective_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="planned", server_default="planned")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class ModelOptimizationProposal(Base):
    __tablename__ = "model_optimization_proposals"
    __table_args__ = (
        Index("ix_opt_proposals_eval", "evaluation_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("research_projects.id", ondelete="CASCADE"), nullable=False)
    evaluation_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("model_evaluations.id", ondelete="CASCADE"), nullable=False)
    experiment_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("research_experiments.id", ondelete="CASCADE"), nullable=False)
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("experiment_runs.id", ondelete="CASCADE"), nullable=False)
    architecture_version_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("model_architecture_versions.id", ondelete="RESTRICT"), nullable=False)
    category: Mapped[str] = mapped_column(String(60), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    origin: Mapped[str] = mapped_column(String(60), nullable=False, default="researcher_or_agent_hypothesis", server_default="researcher_or_agent_hypothesis")
    proposed_change: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    observed_evidence: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    expected_effect_hypothesis: Mapped[str] = mapped_column(Text, nullable=False)
    reasoning: Mapped[str] = mapped_column(Text, nullable=False)
    estimated_resource_implications: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    validation_plan: Mapped[str] = mapped_column(Text, nullable=False)
    risks: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    approval_status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending", server_default="pending")
    review_notes: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    resulting_config_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("experiment_config_versions.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class EvaluationReport(Base):
    __tablename__ = "evaluation_reports"
    __table_args__ = (
        UniqueConstraint("evaluation_id", name="uq_eval_report_evaluation"),
        Index("ix_eval_reports_owner_project", "owner_id", "project_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False)
    project_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("research_projects.id", ondelete="CASCADE"), nullable=False)
    evaluation_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("model_evaluations.id", ondelete="CASCADE"), nullable=False)
    experiment_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("research_experiments.id", ondelete="CASCADE"), nullable=False)
    run_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("experiment_runs.id", ondelete="CASCADE"), nullable=False)
    report_json: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    warnings: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    limitations: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
