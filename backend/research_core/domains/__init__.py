"""Domain-agnostic plugin interface for research and experimentation workflows."""

from research_core.domains.base import (
    DomainDatasetSpec,
    DomainDescriptor,
    DomainGapDimension,
    DomainMetricSpec,
    DomainModelGuidance,
    DomainPluginRegistry,
    ModelStrategy,
    ResearchDomainPlugin,
)
from research_core.domains.builtin import (
    GeneralResearchDomainPlugin,
    MachineLearningDomainPlugin,
    create_default_domain_registry,
)

__all__ = [
    "DomainDatasetSpec",
    "DomainDescriptor",
    "DomainGapDimension",
    "DomainMetricSpec",
    "DomainModelGuidance",
    "DomainPluginRegistry",
    "GeneralResearchDomainPlugin",
    "MachineLearningDomainPlugin",
    "ModelStrategy",
    "ResearchDomainPlugin",
    "create_default_domain_registry",
]
