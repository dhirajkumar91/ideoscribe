"""HTTP contracts for Phase 1 Research Lifecycle endpoints."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from research_core.domains.base import ModelStrategy
from research_core.schemas.lifecycle import (
    ComplexityLevel,
    HypothesisStatus,
    SolutionStatus,
)


class GapVerifyRequest(BaseModel):
    gap_title: str = Field(min_length=1, max_length=400)
    gap_description: str = Field(min_length=1, max_length=8000)
    domain_id: str = Field(default="general", max_length=64)
    source_gap_report_id: str | None = None
    search_queries: list[str] = Field(default_factory=list, max_length=5)
    max_literature_results: int = Field(default=6, ge=1, le=15)
    max_web_results: int = Field(default=5, ge=1, le=8)
    include_web_search: bool = True


class HypothesisCreateRequest(BaseModel):
    mode: Literal["manual", "generate"] = "manual"
    source_gap_id: str = Field(min_length=1, max_length=200)
    research_gap_id: str | None = None
    gap_version_id: str | None = None
    finalized_snapshot_id: str | None = None
    development_workspace_id: str | None = None
    verification_report_id: str | None = None
    # Generation inputs
    gap_title: str | None = Field(default=None, max_length=400)
    gap_description: str | None = Field(default=None, max_length=8000)
    count: int = Field(default=2, ge=1, le=5)
    # Manual creation fields
    title: str | None = Field(default=None, max_length=300)
    problem_statement: str | None = Field(default=None, max_length=4000)
    hypothesis_statement: str | None = Field(default=None, max_length=4000)
    expected_outcome: str | None = Field(default=None, max_length=4000)
    measurable_variables: list[Any] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    validation_criteria: list[str] = Field(default_factory=list)
    status: HypothesisStatus = "proposed"

    @model_validator(mode="after")
    def _validate_mode_fields(self) -> "HypothesisCreateRequest":
        if self.mode == "generate":
            if not (self.gap_title and self.gap_title.strip()) and not self.verification_report_id:
                raise ValueError("Generation mode requires gap_title/gap_description or a verification_report_id.")
        else:
            for req in ("title", "problem_statement", "hypothesis_statement", "expected_outcome"):
                val = getattr(self, req)
                if not val or not str(val).strip():
                    raise ValueError(f"Manual hypothesis creation requires '{req}'.")
            if not self.validation_criteria:
                raise ValueError("Manual hypothesis creation requires validation_criteria.")
        return self


class HypothesisPatchRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    problem_statement: str | None = Field(default=None, min_length=1, max_length=4000)
    hypothesis_statement: str | None = Field(default=None, min_length=1, max_length=4000)
    expected_outcome: str | None = Field(default=None, min_length=1, max_length=4000)
    measurable_variables: list[Any] | None = None
    assumptions: list[str] | None = None
    validation_criteria: list[str] | None = None
    status: HypothesisStatus | None = None
    review_notes: str | None = Field(default=None, max_length=2000)


class SolutionDesignCreateRequest(BaseModel):
    mode: Literal["manual", "generate"] = "generate"
    domain_id: str = Field(default="general", max_length=64)
    strategies: list[ModelStrategy] | None = None
    # Manual fields
    title: str | None = Field(default=None, max_length=300)
    model_strategy: ModelStrategy | None = None
    pretrained_justification: str = ""
    research_problem: str | None = Field(default=None, max_length=4000)
    proposed_approach: str | None = Field(default=None, max_length=6000)
    technical_reasoning: str | None = Field(default=None, max_length=6000)
    expected_advantages: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    implementation_complexity: ComplexityLevel = "medium"
    dataset_requirements: list[str] = Field(default_factory=list)
    computational_requirements: dict[str, Any] | list[str] | str = Field(default_factory=dict)
    evaluation_metrics: list[str] = Field(default_factory=list)
    relevant_literature: list[str] = Field(default_factory=list)
    unresolved_questions: list[str] = Field(default_factory=list)
    status: SolutionStatus = "proposed"

    @model_validator(mode="after")
    def _validate_manual_fields(self) -> "SolutionDesignCreateRequest":
        if self.mode == "manual":
            if self.model_strategy is None:
                raise ValueError("Manual solution design requires model_strategy.")
            if self.model_strategy == "pretrained_adaptation" and not self.pretrained_justification.strip():
                raise ValueError("pretrained_adaptation requires pretrained_justification.")
            for req in ("title", "research_problem", "proposed_approach", "technical_reasoning"):
                val = getattr(self, req)
                if not val or not str(val).strip():
                    raise ValueError(f"Manual solution design requires '{req}'.")
            if not self.limitations:
                raise ValueError("Manual solution design requires at least one limitation.")
        return self


class SolutionDesignPatchRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    model_strategy: ModelStrategy | None = None
    pretrained_justification: str | None = None
    proposed_approach: str | None = Field(default=None, min_length=1, max_length=6000)
    technical_reasoning: str | None = Field(default=None, min_length=1, max_length=6000)
    expected_advantages: list[str] | None = None
    limitations: list[str] | None = None
    implementation_complexity: ComplexityLevel | None = None
    dataset_requirements: list[str] | None = None
    computational_requirements: dict[str, Any] | list[str] | str | None = None
    evaluation_metrics: list[str] | None = None
    relevant_literature: list[str] | None = None
    unresolved_questions: list[str] | None = None
    status: SolutionStatus | None = None
    review_notes: str | None = Field(default=None, max_length=2000)


class MethodologyCreateRequest(BaseModel):
    mode: Literal["manual", "generate"] = "generate"
    title: str | None = Field(default=None, max_length=300)
    architecture_description: str | None = None
    component_descriptions: list[dict[str, Any] | str] = Field(default_factory=list)
    data_preprocessing: list[str] | str | None = None
    dataset_split_strategy: str | None = None
    baseline_methods: list[str] = Field(default_factory=list)
    proposed_method: str | None = None
    training_strategy: str | None = None
    hyperparameters: dict[str, Any] = Field(default_factory=dict)
    evaluation_metrics: list[str] = Field(default_factory=list)
    ablation_studies: list[str] = Field(default_factory=list)
    reproducibility_requirements: list[str] | dict[str, Any] = Field(default_factory=list)
    expected_computational_resources: dict[str, Any] | str = Field(default_factory=dict)


class MethodologyPatchRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    architecture_description: str | None = Field(default=None, min_length=1)
    component_descriptions: list[dict[str, Any] | str] | None = None
    data_preprocessing: list[str] | str | None = None
    dataset_split_strategy: str | None = Field(default=None, min_length=1)
    baseline_methods: list[str] | None = None
    proposed_method: str | None = Field(default=None, min_length=1)
    training_strategy: str | None = Field(default=None, min_length=1)
    hyperparameters: dict[str, Any] | None = None
    evaluation_metrics: list[str] | None = None
    ablation_studies: list[str] | None = None
    reproducibility_requirements: list[str] | dict[str, Any] | None = None
    expected_computational_resources: dict[str, Any] | str | None = None
    change_summary: str = Field(default="Updated methodology", max_length=500)
