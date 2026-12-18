"""HTTP schemas for Phase 4 Model Workspace & Architecture Design endpoints."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from research_core.domains.base import ModelStrategy
from research_core.schemas.model_architecture import FrameworkName


class ModelDesignCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    architecture_spec: dict[str, Any]
    dataset_version_id: str | None = None
    environment_id: str | None = None


class ModelDesignGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    methodology_id: str | None = None
    dataset_version_id: str | None = None
    environment_id: str | None = None
    domain_id: str = Field(default="general", max_length=64)
    framework: FrameworkName = "pytorch"
    strategies: list[ModelStrategy] | None = None
    count: int = Field(default=2, ge=1, le=4)


class ModelDesignPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    architecture_spec: dict[str, Any] = Field(default_factory=dict)
    change_summary: str = Field(default="Updated architecture specification", max_length=500)


class ModelDesignCompareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    other_model_design_ids: list[str] = Field(min_length=1, max_length=10)


class ModelDesignReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_notes: str = Field(default="", max_length=2000)
