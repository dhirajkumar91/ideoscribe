"""Schemas for research-gap and cross-paper synthesis results."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .common import AnalysisMetadata, FlexibleOutput
from .research_gap import ResearchGapConfig


class ResearchGapResult(BaseModel):
    metadata: AnalysisMetadata
    configuration_applied: dict[str, Any] = Field(default_factory=dict)
    source_analysis_ids: list[str] = Field(default_factory=list)
    report: FlexibleOutput


class GapEvidence(FlexibleOutput):
    paper: str = Field(description="Source paper title or filename")
    observation: str = Field(description="Evidence-based observation from the paper analysis")
    page_or_section: str = Field(description="Page or section reference, or an empty string if unavailable")


class ResearchGapFinding(FlexibleOutput):
    gap_id: str | None = None
    gap_title: str
    primary_dimension: str
    related_dimensions: list[str] = Field(default_factory=list)
    gap_description: str
    why_it_matters: str
    gap_origin: Literal["author_stated_limitation", "cross_paper_inference", "contradictory_findings", "underexplored_in_collection", "hypothesis"]
    supporting_papers: list[str]
    evidence: list[GapEvidence]
    confidence: Literal["low", "medium", "high"]
    confidence_reason: str


class DimensionAnalysis(FlexibleOutput):
    dimension: str
    dimension_label: str
    coverage_summary: str
    status: Literal["gaps_found", "insufficient_evidence", "no_gap_identified"]
    gaps: list[ResearchGapFinding]


class ResearchOpportunity(FlexibleOutput):
    related_gap_ids: list[str]
    research_question: str
    proposed_approach: str
    techniques: list[str]
    potential_datasets: list[str]
    experimental_design: str
    baselines: list[str]
    evaluation_metrics: list[str]
    expected_contribution: str
    risks_and_limitations: list[str]


class MultiDimensionalGap(FlexibleOutput):
    gap_id: str
    gap_title: str
    dimensions_involved: list[str]
    relationship_observed: str
    gap_description: str
    supporting_papers: list[str]
    evidence: list[GapEvidence]
    gap_origin: Literal["cross_paper_inference", "hypothesis", "contradictory_findings"]
    confidence: Literal["low", "medium", "high"]
    causality_status: Literal["directly_tested", "association_only", "hypothesis"]


class CrossPaperComparison(FlexibleOutput):
    common_research_areas: list[Any]
    methodological_comparison: list[Any]
    contradictory_findings: list[Any]


class SinglePaperGapReport(FlexibleOutput):
    research_domain: str = Field(description="Research field represented in the supplied analysis")
    analysis_scope: Literal["single_paper"]
    configuration_applied: ResearchGapConfig
    dimension_wise_analysis: list[DimensionAnalysis]
    potential_research_gaps: list[ResearchGapFinding]
    proposed_research_opportunities: list[ResearchOpportunity]
    overall_conclusion: str


class CrossPaperGapReport(FlexibleOutput):
    research_domain: str
    configuration_applied: ResearchGapConfig
    cross_paper_comparison: CrossPaperComparison
    dimension_wise_analysis: list[DimensionAnalysis]
    potential_research_gaps: list[ResearchGapFinding]
    multi_dimensional_gaps: list[MultiDimensionalGap]
    proposed_research_opportunities: list[ResearchOpportunity]
    gap_count_summary: dict[str, Any]
    novelty_verification_needed: list[Any]
    overall_conclusion: str


class ComparisonInput(BaseModel):
    analyses: list[dict[str, Any]] = Field(min_length=2)
    model: str | None = None
    temperature: float = Field(default=0.2, ge=0, le=2)

    @field_validator("analyses")
    @classmethod
    def validate_analysis_entries(cls, analyses):
        for item in analyses:
            analysis = item.get("analysis", item)
            if not isinstance(analysis, dict) or not analysis:
                raise ValueError("Each paper analysis must be a non-empty object")
        return analyses


class ListPaperAnalysesInput(BaseModel):
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=50, ge=1, le=500)


class ComparisonResult(BaseModel):
    metadata: AnalysisMetadata
    source_analysis_ids: list[str] = Field(default_factory=list)
    report: FlexibleOutput


class GapAnalysisInput(BaseModel):
    analysis: dict[str, Any] | list[dict[str, Any]]
    configuration: ResearchGapConfig = Field(default_factory=ResearchGapConfig)


class AnalysisError(BaseModel):
    code: str
    message: str


class AnalysisStatus(BaseModel):
    status: str
    error: AnalysisError | None = None
