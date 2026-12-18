"""Typed Pydantic specifications for Phase 4 Model Workspace & Architecture Design."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from research_core.domains.base import ModelStrategy

FrameworkName = Literal["pytorch", "tensorflow", "jax", "other"]
ArchitectureReviewStatus = Literal["proposed", "revision_requested", "approved", "rejected"]
ComplexityLevel = Literal["low", "medium", "high"]


class ArchitectureComponentSpec(BaseModel):
    component_id: str = Field(min_length=1, max_length=120)
    registry_key: str = Field(min_length=1, max_length=120)
    category: str = Field(min_length=1, max_length=80)
    description: str = ""
    config: dict[str, Any] = Field(default_factory=dict)
    input_shape: list[int | str] | None = None
    output_shape: list[int | str] | None = None
    activation: str | None = None
    normalization: str | None = None


class ComponentConnectionSpec(BaseModel):
    source: str = Field(min_length=1, max_length=120)
    target: str = Field(min_length=1, max_length=120)
    tensor_shape: list[int | str] | None = None
    notes: str = ""


class PretrainedProvenanceSpec(BaseModel):
    backbone_name: str = ""
    source_registry: str = ""
    license_name: str = ""
    adaptation_strategy: str = ""
    auto_download_permitted: bool = False


class ArchitectureSpecification(BaseModel):
    model_name: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1, max_length=4000)
    research_hypothesis_id: str = Field(min_length=1)
    solution_design_id: str = Field(min_length=1)
    methodology_id: str = Field(min_length=1)
    dataset_version_id: str | None = None
    environment_id: str | None = None
    domain_id: str = "general"
    framework: FrameworkName = "pytorch"
    model_strategy: ModelStrategy
    pretrained_justification: str = ""
    pretrained_provenance: PretrainedProvenanceSpec | dict[str, Any] = Field(default_factory=dict)
    architecture_type: str = Field(min_length=1, max_length=120)
    input_specification: dict[str, Any] = Field(default_factory=dict)
    output_specification: dict[str, Any] = Field(default_factory=dict)
    components: list[ArchitectureComponentSpec] = Field(min_length=1)
    component_connections: list[ComponentConnectionSpec] = Field(default_factory=list)
    tensor_shapes: dict[str, Any] = Field(default_factory=dict)
    layer_configurations: dict[str, Any] = Field(default_factory=dict)
    activation_functions: list[str] = Field(default_factory=list)
    normalization: list[str] = Field(default_factory=list)
    attention_mechanisms: list[str] = Field(default_factory=list)
    fusion_mechanisms: list[str] = Field(default_factory=list)
    loss_functions: list[str] = Field(min_length=1)
    optimization_strategy: dict[str, Any] = Field(default_factory=dict)
    parameter_configuration: dict[str, Any] = Field(default_factory=dict)
    expected_memory_requirements: dict[str, Any] = Field(default_factory=dict)
    computational_complexity_estimates: dict[str, Any] = Field(default_factory=dict)
    evaluation_metrics: list[str] = Field(min_length=1)
    limitations: list[str] = Field(min_length=1)
    assumptions: list[str] = Field(default_factory=list)
    references: list[str] = Field(default_factory=list)
    unresolved_questions: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_strategy_requirements(self) -> "ArchitectureSpecification":
        if self.model_strategy == "pretrained_adaptation" and not self.pretrained_justification.strip():
            raise ValueError(
                "pretrained_adaptation architectures require explicit pretrained_justification explaining why custom/hybrid designs are insufficient."
            )
        return self


class ArchitectureCandidateBundle(BaseModel):
    architecture_spec: ArchitectureSpecification
    technical_rationale: str = Field(min_length=1)
    expected_advantages: list[str] = Field(default_factory=list)
    expected_limitations: list[str] = Field(min_length=1)
    dataset_compatibility: dict[str, Any] = Field(default_factory=dict)
    compute_feasibility: dict[str, Any] = Field(default_factory=dict)
    implementation_complexity: ComplexityLevel = "medium"
    estimated_resource_requirements: dict[str, Any] = Field(default_factory=dict)
    suggested_baselines: list[str] = Field(default_factory=list)
    suggested_ablation_studies: list[str] = Field(default_factory=list)
    unresolved_assumptions: list[str] = Field(default_factory=list)
    gap_alignment_summary: str = ""
    hypothesis_alignment_summary: str = ""


class ModelDesignRecordData(BaseModel):
    id: str | None = None
    project_id: str
    owner_id: str
    hypothesis_id: str
    solution_design_id: str
    methodology_id: str
    dataset_version_id: str | None = None
    environment_id: str | None = None
    model_name: str
    strategy: ModelStrategy
    framework: FrameworkName = "pytorch"
    architecture_spec: ArchitectureSpecification
    validation_report: dict[str, Any] = Field(default_factory=dict)
    estimated_resources: dict[str, Any] = Field(default_factory=dict)
    review_status: ArchitectureReviewStatus = "proposed"
    review_notes: str = ""
    version_number: int = 1
    created_at: datetime | None = None
    updated_at: datetime | None = None
