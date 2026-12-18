"""Phase 9 Research Manuscript Generation & Scientific Writing Engine exports."""

from research_core.services.manuscript.citation_manager import CitationManagerService
from research_core.services.manuscript.claim_validator import ClaimValidatorService
from research_core.services.manuscript.evidence_aggregator import EvidenceAggregatorService
from research_core.services.manuscript.export_service import (
    ManuscriptExportService,
    UnsupportedExportCapabilityError,
)
from research_core.services.manuscript.figure_generator import FigureGeneratorService
from research_core.services.manuscript.manuscript_registry import ManuscriptRegistry
from research_core.services.manuscript.outline_generator import OutlineGeneratorService
from research_core.services.manuscript.review_service import ManuscriptReviewService
from research_core.services.manuscript.table_generator import TableGeneratorService
from research_core.services.manuscript.versioning_service import ManuscriptVersioningService
from research_core.services.manuscript.writing_engine import ScientificWritingEngine

__all__ = [
    "CitationManagerService",
    "ClaimValidatorService",
    "EvidenceAggregatorService",
    "FigureGeneratorService",
    "ManuscriptExportService",
    "ManuscriptRegistry",
    "ManuscriptReviewService",
    "ManuscriptVersioningService",
    "OutlineGeneratorService",
    "ScientificWritingEngine",
    "TableGeneratorService",
    "UnsupportedExportCapabilityError",
]
