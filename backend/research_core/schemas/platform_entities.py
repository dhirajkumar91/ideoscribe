"""Domain contracts and ER relationship metadata for future platform phases.

Phase 0 defines these typed metadata schemas without modifying live PostgreSQL
tables. Binary payloads (datasets, model weights/checkpoints, plots, logs)
must always be stored externally and referenced via ``storage_uri`` + ``sha256``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from research_core.domains.base import ModelStrategy

RunStatus = Literal["queued", "running", "completed", "failed", "cancelled"]
ManuscriptStatus = Literal["draft", "review", "exported"]


class HypothesisRecord(BaseModel):
    id: str
    owner_id: str
    project_id: str
    domain_id: str = "general"
    source_gap_report_id: str | None = None
    statement: str = Field(min_length=1)
    rationale: str = ""
    verifiable_predictions: list[str] = Field(default_factory=list)
    created_at: datetime | None = None


class SolutionDesignRecord(BaseModel):
    id: str
    owner_id: str
    project_id: str
    hypothesis_id: str
    model_strategy: ModelStrategy
    justification: str = ""
    architecture_summary: str = Field(min_length=1)
    proposed_components: list[str] = Field(default_factory=list)
    created_at: datetime | None = None

    @model_validator(mode="after")
    def _validate_pretrained_justification(self) -> "SolutionDesignRecord":
        if self.model_strategy == "pretrained_adaptation" and not self.justification.strip():
            raise ValueError(
                "pretrained_adaptation requires an explicit justification explaining why custom/hybrid designs are insufficient."
            )
        return self


class DatasetRecord(BaseModel):
    id: str
    owner_id: str
    project_id: str
    domain_id: str = "general"
    name: str = Field(min_length=1, max_length=200)
    format_name: str = Field(min_length=1, max_length=40)
    storage_uri: str = Field(min_length=1)
    sha256: str = Field(min_length=64, max_length=64)
    size_bytes: int = Field(ge=1)
    schema_summary: dict[str, Any] = Field(default_factory=dict)
    split_metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | None = None


class ModelDesignRecord(BaseModel):
    id: str
    owner_id: str
    project_id: str
    solution_design_id: str | None = None
    name: str = Field(min_length=1, max_length=200)
    strategy: ModelStrategy
    framework: str = "pytorch"
    entrypoint_path: str = Field(min_length=1)
    checkpoint_storage_uri: str | None = None
    checkpoint_sha256: str | None = None
    hyperparameters: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | None = None


class ExperimentRunRecord(BaseModel):
    id: str
    owner_id: str
    project_id: str
    model_id: str
    dataset_id: str
    domain_id: str = "general"
    status: RunStatus = "queued"
    seed: int = 42
    config_snapshot: dict[str, Any] = Field(default_factory=dict)
    metrics: dict[str, float] = Field(default_factory=dict)
    correlation_id: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None


class ExperimentArtifactRecord(BaseModel):
    id: str
    owner_id: str
    project_id: str
    experiment_run_id: str
    artifact_type: Literal["stdout_log", "stderr_log", "metrics_json", "plot", "checkpoint", "evaluation_report"]
    filename: str = Field(min_length=1)
    storage_uri: str = Field(min_length=1)
    sha256: str = Field(min_length=64, max_length=64)
    size_bytes: int = Field(ge=1)
    created_at: datetime | None = None


class ManuscriptDraftRecord(BaseModel):
    id: str
    owner_id: str
    project_id: str
    title: str = Field(min_length=1, max_length=300)
    status: ManuscriptStatus = "draft"
    cited_paper_ids: list[str] = Field(default_factory=list)
    cited_experiment_ids: list[str] = Field(default_factory=list)
    artifact_storage_uri: str | None = None
    created_at: datetime | None = None
