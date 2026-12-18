"""API request schemas for Phase 7 Experiment Tracking & Reproducibility endpoints."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from research_core.schemas.experiment_tracking import (
    ConfigVersionCreateInput,
    ExperimentCompareInput,
    ExperimentCreateInput,
    ExperimentLineageInput,
    ExperimentMetricInput,
    ExperimentRunSubmitInput,
    ExperimentUpdateInput,
)


class CancelRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(default="Cancelled by researcher", max_length=300)


class RetryRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    gpu_confirmed: bool | None = None


__all__ = [
    "CancelRunRequest",
    "ConfigVersionCreateInput",
    "ExperimentCompareInput",
    "ExperimentCreateInput",
    "ExperimentLineageInput",
    "ExperimentMetricInput",
    "ExperimentRunSubmitInput",
    "ExperimentUpdateInput",
    "RetryRunRequest",
]
