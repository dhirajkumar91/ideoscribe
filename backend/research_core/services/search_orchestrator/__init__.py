"""Parallel Exa, Brave, conditional Tavily, and Jina Reader search orchestrator."""

from research_core.services.search_orchestrator.brave import BraveSearchAdapter
from research_core.services.search_orchestrator.exa import ExaSearchAdapter
from research_core.services.search_orchestrator.jina_reader import JinaReaderClient
from research_core.services.search_orchestrator.orchestrator import (
    ResearchSearchOrchestrator,
    assess_coverage,
    deduplicate_results,
)
from research_core.services.search_orchestrator.schemas import (
    CoverageAssessment,
    OrchestratedSearchResponse,
    SearchResult,
    normalize_canonical_url,
)

__all__ = [
    "BraveSearchAdapter",
    "CoverageAssessment",
    "ExaSearchAdapter",
    "JinaReaderClient",
    "OrchestratedSearchResponse",
    "ResearchSearchOrchestrator",
    "SearchResult",
    "assess_coverage",
    "deduplicate_results",
    "normalize_canonical_url",
]
