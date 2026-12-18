"""HTTP schemas for Phase 3 Dataset Intelligence and Management endpoints."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from research_core.services.dataset_management.split_manager import SplitStrategy


class DatasetInspectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version_id: str | None = None
    target_column: str | None = Field(default=None, max_length=200)
    domain_id: str | None = Field(default=None, max_length=64)


class DatasetValidateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_column: str | None = Field(default=None, max_length=200)


class DatasetSplitCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="split_v1", min_length=1, max_length=200)
    strategy: SplitStrategy = "random"
    random_seed: int = Field(default=42, ge=0, le=2147483647)
    split_ratios: dict[str, float] | None = None
    grouping_column: str | None = Field(default=None, max_length=200)
    stratification_column: str | None = Field(default=None, max_length=200)
    time_column: str | None = Field(default=None, max_length=200)
    id_column: str | None = Field(default=None, max_length=200)
    custom_assignments: dict[str, list[str]] | None = None


class MethodologyCompatibilityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    link_if_compatible: bool = False
    researcher_approved: bool = False
