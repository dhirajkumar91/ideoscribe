"""Shared Stage 1-3 AI Research Co-pilot package."""

from research_core.services.copilot.context_builder import (
    CandidateContextBuilder,
    CandidateContextBundle,
)
from research_core.services.copilot.intent_router import (
    QUICK_ACTIONS,
    CopilotIntentRouter,
    CopilotRouteDecision,
    quick_actions_for_artifact,
)
from research_core.services.copilot.research_search import (
    EvidenceExtractionService,
    HybridResearchSearchService,
    SearchExecutionReport,
    validate_citations_against_retrieved,
)
from research_core.services.copilot.revision_engine import (
    ARTIFACT_FIELD_SPECS,
    CandidateRevisionService,
    RevisionComparisonService,
    build_revision_history_entry,
)
from research_core.services.copilot.service import ResearchCopilotService

__all__ = [
    "ARTIFACT_FIELD_SPECS",
    "CandidateContextBuilder",
    "CandidateContextBundle",
    "CandidateRevisionService",
    "CopilotIntentRouter",
    "CopilotRouteDecision",
    "EvidenceExtractionService",
    "HybridResearchSearchService",
    "QUICK_ACTIONS",
    "ResearchCopilotService",
    "RevisionComparisonService",
    "SearchExecutionReport",
    "build_revision_history_entry",
    "quick_actions_for_artifact",
    "validate_citations_against_retrieved",
]
