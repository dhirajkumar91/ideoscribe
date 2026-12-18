"""Pydantic v2 contracts for Phase 8 Evaluation, Statistics, Ablation, Errors, Robustness, HPO & Proposals."""

from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

EvaluationTaskType = Literal[
    "classification",
    "regression",
    "speech_recognition",
    "nlp",
    "vision",
    "tabular",
    "custom",
]

StatisticalTestMethod = Literal[
    "paired_t_test",
    "independent_t_test",
    "wilcoxon_signed_rank",
    "mann_whitney_u",
    "mcnemar",
    "bootstrap_ci",
    "permutation_test",
]

MultipleTestingCorrection = Literal["none", "holm", "benjamini_hochberg"]
OptimizationStrategy = Literal["grid_search", "random_search", "bayesian_optimization", "successive_halving", "hyperband"]


class PredictionRecord(BaseModel):
    model_config = ConfigDict(extra="allow")

    sample_id: str = Field(min_length=1, max_length=200)
    prediction: Any
    ground_truth: Any
    probability_scores: list[float] | dict[str, float] | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    group_id: str | None = Field(default=None, max_length=120)
    speaker_id: str | None = Field(default=None, max_length=120)
    split_name: str | None = Field(default=None, max_length=60)
    metadata: dict[str, Any] = Field(default_factory=dict)


class EvaluationCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    task_type: EvaluationTaskType = "classification"
    domain_id: str = Field(default="general", min_length=1, max_length=64)
    dataset_split_id: str | None = None
    split_name: str = Field(default="validation", min_length=1, max_length=60)
    allow_final_test_evaluation: bool = False
    approved_for_evaluation: bool = True
    selected_metrics: list[str] = Field(default_factory=list, max_length=40)
    prediction_artifact_id: str | None = None
    evaluation_protocol: dict[str, Any] = Field(default_factory=dict)
    positive_label: Any = 1
    custom_metric_code_project_id: str | None = None
    custom_metric_environment_id: str | None = None

    @model_validator(mode="after")
    def _protect_held_out_test(self) -> "EvaluationCreateInput":
        if self.split_name.strip().lower() == "test" and not self.allow_final_test_evaluation:
            raise ValueError("Test split evaluation requires explicit allow_final_test_evaluation=True confirmation.")
        return self


class PublishedBaselineInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=200)
    source_paper_id: str = Field(default="", max_length=200)
    doi: str = Field(default="", max_length=200)
    dataset_name: str = Field(min_length=1, max_length=200)
    split_name: str = Field(default="validation", max_length=60)
    evaluation_protocol: str = Field(default="", max_length=500)
    citation_metadata: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, float] = Field(default_factory=dict)
    verified_by_researcher: bool = False


class EvaluationCompareInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evaluation_ids: list[str] = Field(default_factory=list, max_length=20)
    published_baselines: list[PublishedBaselineInput] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def _require_items(self) -> "EvaluationCompareInput":
        if len(set(self.evaluation_ids)) + len(self.published_baselines) < 2:
            raise ValueError("Provide at least two evaluations or baselines to compare.")
        return self


class StatisticalAnalysisInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    baseline_evaluation_id: str = Field(min_length=1)
    test_method: StatisticalTestMethod | None = None
    metric_name: str = Field(min_length=1, max_length=120)
    alpha: float = Field(default=0.05, gt=0.0, lt=0.5)
    alternative: Literal["two-sided", "greater", "less"] = "two-sided"
    paired: bool | None = None
    n_bootstrap: int = Field(default=500, ge=100, le=5000)
    n_permutations: int = Field(default=500, ge=100, le=5000)
    multiple_testing_correction: MultipleTestingCorrection = "holm"
    family_p_values: list[float] = Field(default_factory=list, max_length=100)
    seed: int = Field(default=42, ge=0, le=2147483647)

    @field_validator("family_p_values")
    @classmethod
    def _valid_pvals(cls, vals: list[float]) -> list[float]:
        for v in vals:
            if not (0.0 <= float(v) <= 1.0) or not math.isfinite(float(v)):
                raise ValueError("All p-values must be finite numbers in [0, 1].")
        return [float(v) for v in vals]


class AblationVariantInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variant_name: str = Field(min_length=1, max_length=200)
    experiment_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    evaluation_id: str | None = None
    architecture_version_id: str = Field(min_length=1)
    removed_components: list[str] = Field(default_factory=list)
    modified_components: list[str] = Field(default_factory=list)


class AblationStudyCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    baseline_run_id: str = Field(min_length=1)
    baseline_evaluation_id: str | None = None
    target_metric: str = Field(min_length=1, max_length=120)
    variants: list[AblationVariantInput] = Field(min_length=1, max_length=20)


class ErrorAnalysisInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group_by_field: str | None = Field(default=None, max_length=80)
    max_examples: int = Field(default=25, ge=1, le=200)
    researcher_annotations: dict[str, str] = Field(default_factory=dict)


class RobustnessEvaluationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evaluation_id: str = Field(min_length=1)
    domain_id: str = Field(default="general", min_length=1, max_length=64)
    transformation_id: str = Field(min_length=1, max_length=120)
    transformation_parameters: dict[str, Any] = Field(default_factory=dict)
    severity_level: float = Field(default=0.2, ge=0.0, le=1.0)
    random_seed: int = Field(default=42, ge=0, le=2147483647)
    perturbed_predictions_artifact_id: str | None = None
    notes: str = Field(default="", max_length=2000)


class SearchParameterSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=120)
    param_type: Literal["float", "int", "categorical"]
    low: float | None = None
    high: float | None = None
    log_scale: bool = False
    choices: list[Any] = Field(default_factory=list)
    condition: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _validate_bounds(self) -> "SearchParameterSpec":
        if self.param_type in {"float", "int"}:
            if self.low is None or self.high is None or self.low >= self.high:
                raise ValueError(f"Numeric hyperparameter '{self.name}' requires finite low < high bounds.")
            if self.log_scale and self.low <= 0:
                raise ValueError(f"Log-scale hyperparameter '{self.name}' requires low > 0.")
        elif not self.choices:
            raise ValueError(f"Categorical hyperparameter '{self.name}' requires non-empty choices.")
        return self


class OptimizationStudyCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    strategy: OptimizationStrategy = "random_search"
    objective_metric: str = Field(min_length=1, max_length=120)
    direction: Literal["maximize", "minimize"] = "maximize"
    evaluation_split: str = Field(default="validation", min_length=1, max_length=60)
    search_space: list[SearchParameterSpec] = Field(min_length=1, max_length=20)
    trial_budget: int = Field(default=5, ge=1, le=50)
    max_concurrent_trials: int = Field(default=1, ge=1, le=5)
    time_budget_seconds: int = Field(default=1800, ge=60, le=14400)
    compute_budget_cpu_seconds: int = Field(default=3600, ge=60, le=36000)
    early_stopping_patience: int = Field(default=3, ge=1, le=20)
    seed: int = Field(default=42, ge=0, le=2147483647)

    @model_validator(mode="after")
    def _forbid_test_set_hpo(self) -> "OptimizationStudyCreateInput":
        if self.evaluation_split.strip().lower() == "test":
            raise ValueError("Held-out test split cannot be used to drive hyperparameter optimization or model selection.")
        return self


class OptimizationApprovalInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approved_for_execution: bool = False
    gpu_confirmed: bool = False
    max_trials_to_submit: int = Field(default=3, ge=1, le=20)


class OptimizationProposalCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: Literal[
        "architecture_modification",
        "feature_extractor_change",
        "feature_fusion_change",
        "layer_configuration",
        "optimizer_change",
        "learning_rate_adjustment",
        "regularization_change",
        "batch_size_change",
        "preprocessing_change",
    ]
    title: str = Field(min_length=1, max_length=200)
    proposed_change: dict[str, Any] = Field(default_factory=dict)
    observed_evidence: dict[str, Any] = Field(default_factory=dict)
    expected_effect_hypothesis: str = Field(min_length=1, max_length=2000)
    reasoning: str = Field(min_length=1, max_length=3000)
    estimated_resource_implications: dict[str, Any] = Field(default_factory=dict)
    validation_plan: str = Field(min_length=1, max_length=2000)
    risks: list[str] = Field(default_factory=list)


class ProposalDecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    notes: str = Field(default="", max_length=2000)
    create_new_experiment_config: bool = True
