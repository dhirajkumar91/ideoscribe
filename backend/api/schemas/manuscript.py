"""FastAPI schemas for Phase 9 Research Manuscript routes."""

from research_core.services.manuscript.schemas import (
    CitationValidateInput,
    FigureGenerateInput,
    GapPaperCreateInput,
    ManuscriptCreateInput,
    ManuscriptExportInput,
    ManuscriptReviewActionInput,
    ManuscriptUpdateInput,
    OutlineGenerateInput,
    OutlinePatchInput,
    SectionGenerateInput,
    SectionPatchInput,
    SectionRewriteInput,
    TableGenerateInput,
    VersionCompareInput,
)

__all__ = [
    "CitationValidateInput",
    "FigureGenerateInput",
    "GapPaperCreateInput",
    "ManuscriptCreateInput",
    "ManuscriptExportInput",
    "ManuscriptReviewActionInput",
    "ManuscriptUpdateInput",
    "OutlineGenerateInput",
    "OutlinePatchInput",
    "SectionGenerateInput",
    "SectionPatchInput",
    "SectionRewriteInput",
    "TableGenerateInput",
    "VersionCompareInput",
]
