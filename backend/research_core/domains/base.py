"""Base contracts and registry for pluggable research domains."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Literal

from pydantic import BaseModel, Field

from research_core.exceptions import ResearchInputValidationError

ModelStrategy = Literal[
    "custom_from_scratch",
    "hybrid_architecture",
    "pretrained_adaptation",
]


class DomainGapDimension(BaseModel):
    key: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=120)
    description: str = ""


class DomainDatasetSpec(BaseModel):
    format_name: str = Field(min_length=1, max_length=40)
    file_extensions: list[str] = Field(default_factory=list)
    description: str = ""


class DomainMetricSpec(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    higher_is_better: bool = True
    description: str = ""


class DomainModelGuidance(BaseModel):
    strategy: ModelStrategy
    summary: str = Field(min_length=1)
    when_appropriate: str = Field(min_length=1)
    requires_justification: bool = False


class DomainDescriptor(BaseModel):
    domain_id: str = Field(min_length=1, max_length=64)
    display_name: str = Field(min_length=1, max_length=120)
    description: str
    default_model_strategy: ModelStrategy = "custom_from_scratch"
    dataset_formats: list[DomainDatasetSpec] = Field(default_factory=list)
    gap_dimensions: list[DomainGapDimension] = Field(default_factory=list)
    evaluation_metrics: list[DomainMetricSpec] = Field(default_factory=list)
    model_strategies: list[DomainModelGuidance] = Field(default_factory=list)


class ResearchDomainPlugin(ABC):
    """Contract implemented by each domain plugin (e.g., general, ML, bio, systems)."""

    @property
    @abstractmethod
    def domain_id(self) -> str: ...

    @property
    @abstractmethod
    def display_name(self) -> str: ...

    @property
    @abstractmethod
    def description(self) -> str: ...

    @abstractmethod
    def gap_dimensions(self) -> list[DomainGapDimension]: ...

    @abstractmethod
    def supported_dataset_formats(self) -> list[DomainDatasetSpec]: ...

    @abstractmethod
    def evaluation_metrics(self) -> list[DomainMetricSpec]: ...

    def model_strategy_guidance(self) -> list[DomainModelGuidance]:
        """Default strategy guidance covering scratch, hybrid, and justified pretrained paths."""
        return [
            DomainModelGuidance(
                strategy="custom_from_scratch",
                summary="Implement a custom architecture or algorithm tailored directly to the research hypothesis.",
                when_appropriate="Novel inductive biases, mathematical formulations, or architectures not captured by existing backbones.",
                requires_justification=False,
            ),
            DomainModelGuidance(
                strategy="hybrid_architecture",
                summary="Compose custom modules with proven building blocks or domain-specific components.",
                when_appropriate="Combining existing feature extractors, solvers, or retrieval modules with custom heads or fusion layers.",
                requires_justification=False,
            ),
            DomainModelGuidance(
                strategy="pretrained_adaptation",
                summary="Adapt an existing pretrained backbone only when empirically or computationally justified.",
                when_appropriate="Large-scale representation transfer is demonstrably beneficial and baseline comparisons justify adaptation over scratch/hybrid designs.",
                requires_justification=True,
            ),
        ]

    def validate_dataset_metadata(self, metadata: dict[str, Any]) -> list[str]:
        """Return validation issue messages for proposed dataset metadata (empty if valid)."""
        issues: list[str] = []
        fmt = str(metadata.get("format") or "").strip().lower()
        allowed = {spec.format_name.lower() for spec in self.supported_dataset_formats()}
        if not fmt:
            issues.append("Dataset metadata must specify a 'format'.")
        elif allowed and fmt not in allowed:
            issues.append(f"Unsupported dataset format '{fmt}' for domain '{self.domain_id}'.")
        return issues

    def preprocessing_recommendations(self, profile: dict[str, Any]) -> list[str]:
        """Domain-specific preprocessing suggestions grounded on dataset profile facts."""
        return []

    def relevant_split_strategies(self) -> list[str]:
        """Split strategies appropriate for this research domain."""
        return ["random", "stratified", "group", "time", "custom"]

    def domain_quality_checks(
        self,
        profile: dict[str, Any],
        metadata: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Return structured domain quality findings (code, severity, detail)."""
        return []

    def inspect_dataset(
        self,
        profile: dict[str, Any],
        metadata: dict[str, Any],
    ) -> dict[str, Any]:
        """Produce domain-specific inspection notes without altering core factual metrics."""
        return {
            "domain_id": self.domain_id,
            "metadata_issues": self.validate_dataset_metadata(metadata),
            "quality_checks": self.domain_quality_checks(profile, metadata),
            "preprocessing_recommendations": self.preprocessing_recommendations(profile),
            "recommended_split_strategies": self.relevant_split_strategies(),
        }

    def architecture_design_guidance(self) -> list[str]:
        """Domain-specific architectural design principles (specification only)."""
        return [
            "Prefer inductive biases tailored directly to the hypothesis and data modality.",
            "Document input/output tensor contracts and measurable ablation axes.",
        ]

    def suitable_component_categories(self) -> list[str]:
        """Recommended component registry categories for this domain."""
        return ["input", "dense", "normalization", "activation", "classification_head", "regression_head", "output"]

    def architecture_io_conventions(self) -> dict[str, Any]:
        """Conventional input/output rank expectations for this domain."""
        return {"input_rank": "flexible", "output_format": "task_dependent"}

    def architecture_constraints(self) -> list[dict[str, Any]]:
        """Domain-specific structural constraints inspected during architecture validation."""
        return []

    def validate_architecture_domain(self, spec: dict[str, Any]) -> list[dict[str, Any]]:
        """Validate an architecture specification against domain conventions without executing code."""
        findings: list[dict[str, Any]] = []
        allowed_metrics = {m.name.lower() for m in self.evaluation_metrics()}
        declared_metrics = {str(m).strip().lower() for m in (spec.get("evaluation_metrics") or [])}
        if allowed_metrics and declared_metrics and not (allowed_metrics & declared_metrics):
            findings.append({
                "severity": "warning",
                "code": "domain_metric_alignment",
                "detail": (
                    f"Declared metrics {sorted(declared_metrics)} do not overlap standard '{self.domain_id}' metrics "
                    f"{sorted(allowed_metrics)}."
                ),
            })
        return findings

    def descriptor(self) -> DomainDescriptor:
        return DomainDescriptor(
            domain_id=self.domain_id,
            display_name=self.display_name,
            description=self.description,
            default_model_strategy="custom_from_scratch",
            dataset_formats=self.supported_dataset_formats(),
            gap_dimensions=self.gap_dimensions(),
            evaluation_metrics=self.evaluation_metrics(),
            model_strategies=self.model_strategy_guidance(),
        )

    def evaluation_protocol(self) -> dict[str, Any]:
        """Default task evaluation protocol hooks for Phase 8."""
        return {
            "domain_id": self.domain_id,
            "default_task_type": "classification",
            "requires_group_aware_stats": False,
            "preferred_split_strategies": self.relevant_split_strategies(),
        }

    def prediction_contract_spec(self) -> dict[str, Any]:
        """Required and optional sample-level prediction fields."""
        return {
            "required_fields": ["sample_id", "prediction", "ground_truth"],
            "optional_fields": ["probability_scores", "confidence", "group_id", "speaker_id", "split_name", "metadata"],
        }

    def error_analysis_hooks(self) -> list[str]:
        return ["misclassified_samples", "confidence_buckets", "class_distribution", "group_breakdown"]

    def robustness_transformations(self) -> list[dict[str, Any]]:
        return [
            {"id": "missing_data_mask", "label": "Missing Feature Masking", "preserves_labels": True},
            {"id": "gaussian_noise", "label": "Additive Gaussian Noise", "preserves_labels": True},
            {"id": "subgroup_shift", "label": "Subgroup Stratified Resampling", "preserves_labels": True},
        ]

    def statistical_comparison_constraints(self) -> dict[str, Any]:
        return {
            "require_identical_split": True,
            "require_identical_dataset_version": True,
            "prefer_nonparametric_for_skewed": True,
        }

    def prompt_context(self) -> dict[str, Any]:
        return self.descriptor().model_dump(mode="json")


class DomainPluginRegistry:
    """In-memory registry mapping domain IDs to ResearchDomainPlugin instances."""

    def __init__(self, plugins: list[ResearchDomainPlugin] | None = None) -> None:
        self._plugins: dict[str, ResearchDomainPlugin] = {}
        for plugin in plugins or []:
            self.register(plugin)

    def register(self, plugin: ResearchDomainPlugin) -> None:
        key = plugin.domain_id.strip().lower()
        if not key:
            raise ResearchInputValidationError("Domain plugin domain_id cannot be empty.")
        if key in self._plugins:
            raise ResearchInputValidationError(f"Domain plugin already registered: {key}")
        self._plugins[key] = plugin

    def get(self, domain_id: str) -> ResearchDomainPlugin | None:
        return self._plugins.get(str(domain_id or "").strip().lower())

    def require(self, domain_id: str) -> ResearchDomainPlugin:
        plugin = self.get(domain_id)
        if plugin is None:
            raise ResearchInputValidationError(f"Unknown research domain plugin: {domain_id}")
        return plugin

    def list_domains(self) -> list[DomainDescriptor]:
        return [plugin.descriptor() for plugin in self._plugins.values()]
