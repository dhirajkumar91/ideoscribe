"""Pydantic v2 contracts for Phase 7 Experiment Tracking & Reproducibility Engine."""

from __future__ import annotations

import math
import posixpath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from research_core.schemas.execution import ExecutionRequestConfig

ExperimentStatus = Literal["draft", "active", "archived"]

MetricVerificationStatus = Literal["reported", "parsed", "validated", "researcher_approved"]
MetricSourceType = Literal["execution_generated", "researcher_entered"]
MetricEvaluationPhase = Literal["training", "validation", "test", "evaluation", "inference"]

LineageRelationshipType = Literal[
    "baseline",
    "derived",
    "ablation",
    "replication",
    "follow_up",
    "parameter_variation",
    "architecture_variation",
    "dataset_variation",
]


def validate_safe_relative_ref(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = str(value).replace("\\", "/").strip()
    if not cleaned:
        return None
    if "\x00" in cleaned or cleaned.startswith("/") or ":" in cleaned.split("/")[0]:
        raise ValueError("Source file references must be safe project-relative paths.")
    normalized = posixpath.normpath(cleaned)
    if normalized in {".", ".."} or ".." in normalized.split("/"):
        raise ValueError("Path traversal is forbidden in metric source references.")
    return normalized


class ResourceRequirementsSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cpu_cores: float = Field(default=2.0, gt=0.0, le=8.0)
    ram_mb: int = Field(default=2048, ge=128, le=16384)
    gpu_requested: bool = False
    timeout_seconds: int = Field(default=300, ge=10, le=3600)
    max_disk_mb: int = Field(default=1024, ge=64, le=4096)


class ExperimentConfigSnapshot(BaseModel):
    """Canonical immutable snapshot capturing everything required to reconstruct experiment inputs."""

    model_config = ConfigDict(extra="forbid")

    hypothesis_id: str = Field(min_length=1)
    solution_design_id: str = Field(min_length=1)
    methodology_id: str = Field(min_length=1)
    methodology_version: int | None = Field(default=None, ge=1)
    model_design_id: str = Field(min_length=1)
    architecture_version_id: str = Field(min_length=1)
    code_project_id: str = Field(min_length=1)
    code_generation_version_id: str = Field(min_length=1)
    dataset_version_id: str = Field(min_length=1)
    dataset_split_id: str = Field(min_length=1)
    environment_id: str = Field(min_length=1)
    framework: str = Field(min_length=1, max_length=40)
    entry_point: str = Field(default="src/training/trainer.py", min_length=1, max_length=300)
    training_config: dict[str, Any] = Field(default_factory=dict)
    hyperparameters: dict[str, Any] = Field(default_factory=dict)
    optimizer: str = Field(default="adamw", min_length=1, max_length=80)
    learning_rate: float = Field(default=0.001, gt=0.0, le=10.0)
    batch_size: int = Field(default=32, ge=1, le=2048)
    epoch_count: int = Field(default=10, ge=1, le=200)
    random_seed: int = Field(default=42, ge=0, le=2147483647)
    selected_metrics: list[str] = Field(default_factory=list, max_length=40)
    baseline_reference: str = Field(default="", max_length=300)
    ablation_configuration: dict[str, Any] = Field(default_factory=dict)
    resource_requirements: ResourceRequirementsSchema = Field(default_factory=ResourceRequirementsSchema)
    researcher_notes: str = Field(default="", max_length=4000)

    @field_validator("selected_metrics")
    @classmethod
    def _clean_metrics(cls, items: list[str]) -> list[str]:
        return [m.strip() for m in items if isinstance(m, str) and m.strip()]


class ExperimentCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=4000)
    research_objective: str = Field(min_length=1, max_length=2000)
    configuration: ExperimentConfigSnapshot
    change_summary: str = Field(default="Initial experiment configuration", max_length=500)
    tags: list[str] = Field(default_factory=list, max_length=20)


class ExperimentUpdateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    research_objective: str | None = Field(default=None, min_length=1, max_length=2000)
    tags: list[str] | None = Field(default=None, max_length=20)


class ConfigVersionCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    configuration: ExperimentConfigSnapshot
    parent_version_id: str | None = None
    change_summary: str = Field(min_length=1, max_length=500)


class ExperimentRunSubmitInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    config_version_id: str | None = None
    approved_for_execution: bool = False
    gpu_confirmed: bool = False
    notes: str = Field(default="", max_length=2000)
    execution_overrides: dict[str, Any] = Field(default_factory=dict)

    def to_execution_request(self, snapshot: ExperimentConfigSnapshot) -> ExecutionRequestConfig:
        overrides = dict(self.execution_overrides or {})
        if overrides.get("network_enabled"):
            raise ValueError("Execution container network access cannot be enabled via run submission.")
        return ExecutionRequestConfig(
            code_generation_version_id=snapshot.code_generation_version_id,
            architecture_version_id=snapshot.architecture_version_id,
            dataset_version_id=snapshot.dataset_version_id,
            dataset_split_id=snapshot.dataset_split_id,
            environment_id=snapshot.environment_id,
            entry_point=str(overrides.get("entry_point") or snapshot.entry_point),
            training_config=dict(snapshot.training_config),
            batch_size=int(overrides.get("batch_size") or snapshot.batch_size),
            epoch_limit=int(overrides.get("epoch_limit") or snapshot.epoch_count),
            seed=int(overrides.get("seed") if "seed" in overrides else snapshot.random_seed),
            cpu_cores=float(overrides.get("cpu_cores") or snapshot.resource_requirements.cpu_cores),
            ram_mb=int(overrides.get("ram_mb") or snapshot.resource_requirements.ram_mb),
            gpu_requested=bool(snapshot.resource_requirements.gpu_requested),
            gpu_confirmed=bool(self.gpu_confirmed),
            timeout_seconds=int(overrides.get("timeout_seconds") or snapshot.resource_requirements.timeout_seconds),
            max_disk_mb=int(overrides.get("max_disk_mb") or snapshot.resource_requirements.max_disk_mb),
            dependency_policy="locked_approved_only",
            network_enabled=False,
        )


class ExperimentMetricInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric_name: str = Field(min_length=1, max_length=120)
    metric_value: float
    metric_type: str = Field(default="scalar", min_length=1, max_length=40)
    metric_unit: str = Field(default="", max_length=40)
    dataset_split: str = Field(default="validation", min_length=1, max_length=60)
    evaluation_phase: MetricEvaluationPhase = "validation"
    step: int | None = Field(default=None, ge=0)
    epoch: int | None = Field(default=None, ge=0)
    source_type: MetricSourceType = "execution_generated"
    verification_status: MetricVerificationStatus = "reported"
    source_artifact_id: str | None = None
    source_file: str | None = Field(default=None, max_length=400)
    used_for_selection: bool = False
    series_points: list[dict[str, Any]] = Field(default_factory=list, max_length=2000)

    @field_validator("metric_value")
    @classmethod
    def _finite_value(cls, val: float) -> float:
        if not math.isfinite(float(val)):
            raise ValueError("Metric value must be a finite numeric value.")
        return float(val)

    @field_validator("source_file")
    @classmethod
    def _safe_source_file(cls, val: str | None) -> str | None:
        return validate_safe_relative_ref(val)

    @model_validator(mode="after")
    def _enforce_test_holdout_and_verification(self) -> "ExperimentMetricInput":
        split_lower = self.dataset_split.strip().lower()
        if split_lower == "test":
            if self.evaluation_phase == "training":
                raise ValueError("Training metrics cannot be labelled as held-out test split metrics.")
            if self.used_for_selection:
                raise ValueError("Phase 3/7 holdout policy forbids using held-out test metrics for iterative tuning or model selection.")
        if self.verification_status == "validated" and self.source_type == "execution_generated" and not (self.source_artifact_id or self.source_file):
            raise ValueError("Execution-generated validated metrics must reference a source artifact or verified file.")
        return self


class ExperimentLineageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    parent_experiment_id: str = Field(min_length=1)
    relationship_type: LineageRelationshipType
    rationale: str = Field(default="", max_length=2000)


class ExperimentCompareInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    experiment_ids: list[str] = Field(default_factory=list, max_length=12)
    run_ids: list[str] = Field(default_factory=list, max_length=20)
    metric_names: list[str] = Field(default_factory=list, max_length=40)

    @model_validator(mode="after")
    def _require_targets(self) -> "ExperimentCompareInput":
        total = len(set(self.experiment_ids)) + len(set(self.run_ids))
        if total < 2:
            raise ValueError("Provide at least two experiments or runs to compare.")
        return self
