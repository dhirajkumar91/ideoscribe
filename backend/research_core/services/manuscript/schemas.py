"""Typed Pydantic v2 schemas for Phase 9 Research Manuscript Generation & Scientific Writing."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

ManuscriptType = Literal[
    "research_article",
    "conference_paper",
    "review_article",
    "short_paper",
    "technical_report",
    "thesis_chapter",
    "research_proposal",
]

ManuscriptStatus = Literal[
    "draft",
    "generating",
    "review_required",
    "approved",
    "exported",
    "archived",
]

CitationStyle = Literal["IEEE", "APA 7", "ACM", "Chicago", "Vancouver"]

SectionType = Literal[
    "abstract",
    "introduction",
    "related_work",
    "problem_statement",
    "research_objectives",
    "contributions",
    "methodology",
    "experimental_setup",
    "results",
    "statistical_analysis",
    "ablation_study",
    "robustness_analysis",
    "discussion",
    "limitations",
    "conclusion",
    "references",
    "appendices",
    "expected_outcomes",
    "ethics_statement",
]

EvidenceCategory = Literal[
    "literature",
    "research_gap",
    "hypothesis",
    "methodology",
    "dataset",
    "model_architecture",
    "implementation",
    "experiment",
    "evaluation",
    "statistical",
    "ablation",
    "robustness",
    "reproducibility",
]

ClaimType = Literal[
    "literature_claim",
    "methodology_claim",
    "implementation_claim",
    "experimental_claim",
    "statistical_claim",
    "limitation_claim",
    "contribution_claim",
]

ClaimValidationStatus = Literal[
    "supported",
    "partially_supported",
    "unsupported",
    "conflicting_evidence",
    "requires_researcher_review",
    "pending_validation",
]

CitationVerificationStatus = Literal[
    "metadata_exists",
    "doi_verified",
    "content_inspected",
    "claim_supported",
    "incomplete_metadata",
]

ExportFormat = Literal["markdown", "latex", "docx", "pdf"]


class EvidenceRecord(BaseModel):
    evidence_id: str
    evidence_type: EvidenceCategory
    source_entity_id: str
    source_version: str | None = None
    source_location: str
    origin: Literal["literature_reported", "researcher_entered", "execution_generated", "derived_analysis"]
    content_summary: str
    raw_value_reference: dict[str, Any] = Field(default_factory=dict)
    provenance: dict[str, Any] = Field(default_factory=dict)
    verification_status: Literal["verified", "unverified", "conflicting", "failed", "inconclusive"]
    timestamp: str | None = None


class SectionCoverageItem(BaseModel):
    section_type: str
    heading: str
    readiness: Literal["generatable", "partial", "missing_evidence"]
    available_evidence_ids: list[str] = Field(default_factory=list)
    missing_inputs: list[str] = Field(default_factory=list)


class EvidenceCoverageReport(BaseModel):
    project_id: str
    snapshot_digest: str
    total_records: int
    verified_records: int
    unverified_records: int
    conflicting_records: int
    failed_or_inconclusive_records: int
    categories_present: list[str] = Field(default_factory=list)
    categories_missing: list[str] = Field(default_factory=list)
    section_coverage: list[SectionCoverageItem] = Field(default_factory=list)
    generatable_sections: list[str] = Field(default_factory=list)
    sections_needing_input: list[str] = Field(default_factory=list)


class ManuscriptCreateInput(BaseModel):
    title: str = Field(..., min_length=3, max_length=400)
    research_area: str = Field(default="general", min_length=2, max_length=120)
    manuscript_type: ManuscriptType = "research_article"
    target_venue: str = Field(default="", max_length=200)
    citation_style: CitationStyle = "IEEE"
    language: str = Field(default="en", min_length=2, max_length=40)


class ManuscriptUpdateInput(BaseModel):
    title: str | None = Field(default=None, min_length=3, max_length=400)
    abstract: str | None = None
    research_area: str | None = Field(default=None, min_length=2, max_length=120)
    manuscript_type: ManuscriptType | None = None
    target_venue: str | None = Field(default=None, max_length=200)
    citation_style: CitationStyle | None = None
    language: str | None = Field(default=None, min_length=2, max_length=40)


class OutlineSectionSpec(BaseModel):
    section_id: str | None = None
    section_type: SectionType
    heading: str = Field(..., min_length=2, max_length=300)
    evidence_references: list[str] = Field(default_factory=list)


class OutlineGenerateInput(BaseModel):
    include_planned_sections: bool = False
    research_question: str = ""
    domain_id: str = "general"


class OutlinePatchInput(BaseModel):
    sections: list[OutlineSectionSpec] = Field(..., min_length=1)


class SectionGenerateInput(BaseModel):
    objective: str = ""
    writing_style: str = "formal_academic"
    target_word_count: int = Field(default=400, ge=50, le=3000)
    model: str | None = None
    save_as_suggestion: bool = False


class SectionRewriteInput(BaseModel):
    mode: Literal[
        "rewrite",
        "grammar",
        "tone",
        "concise",
        "explain",
        "expand",
        "summarize",
        "cite",
    ] = "rewrite"
    instructions: str = ""
    citation_keys: list[str] = Field(default_factory=list)
    model: str | None = None
    save_as_suggestion: bool = True


class SectionPatchInput(BaseModel):
    heading: str | None = Field(default=None, min_length=2, max_length=300)
    content: str | None = None
    status: Literal["pending", "drafted", "review_required", "approved", "rejected"] | None = None
    confirm_replace_researcher_text: bool = False
    suggestion_action: Literal["accept", "reject"] | None = None
    reviewer_comment: str | None = None


class CitationValidateInput(BaseModel):
    citation_style: CitationStyle | None = None
    renumber_ieee: bool = True
    verified_dois: dict[str, bool] = Field(default_factory=dict)
    inspected_paper_ids: list[str] = Field(default_factory=list)


class CitationPatchInput(BaseModel):
    title: str | None = Field(default=None, max_length=500)
    authors: list[str] | None = None
    year: str | None = Field(default=None, max_length=20)
    venue: str | None = Field(default=None, max_length=300)
    doi: str | None = Field(default=None, max_length=200)
    source_url: str | None = Field(default=None, max_length=500)


class FigureGenerateInput(BaseModel):
    figure_type: Literal[
        "research_workflow",
        "model_architecture",
        "dataset_distribution",
        "metric_comparison",
        "confidence_intervals",
        "ablation_comparison",
        "robustness_comparison",
        "error_distribution",
    ]
    title: str | None = None
    evaluation_ids: list[str] = Field(default_factory=list)
    ablation_study_id: str | None = None
    statistical_analysis_id: str | None = None


class TableGenerateInput(BaseModel):
    table_type: Literal[
        "related_work_comparison",
        "dataset_statistics",
        "architecture_specification",
        "hyperparameter_configuration",
        "baseline_comparison",
        "main_evaluation_results",
        "statistical_significance",
        "ablation_results",
        "robustness_results",
    ]
    title: str | None = None


class VersionCompareInput(BaseModel):
    base_version_id: str
    target_version_id: str


class ManuscriptReviewActionInput(BaseModel):
    comment: str = ""
    change_summary: str = ""
    confirm_outdated_evidence: bool = False


class ManuscriptExportInput(BaseModel):
    export_format: ExportFormat
    target_venue: str = ""
    version_id: str | None = None


PaperLength = Literal["short", "full", "long"]


class GapPaperCreateInput(BaseModel):
    """Start writing a research proposal paper from a verified research gap."""

    citation_style: CitationStyle = "IEEE"
    target_venue: str = Field(default="", max_length=200)
    length: PaperLength = "full"
    research_area: str = Field(default="general", min_length=2, max_length=120)
    author_note: str = Field(
        default="",
        max_length=1500,
        description="Optional guidance from the researcher (angle, audience, emphasis).",
    )
    authors: str = Field(default="", max_length=600, description="Author names as they should appear, comma separated.")
    affiliation: str = Field(default="", max_length=400)
