"""Typed contracts for Phase 1 Research Lifecycle services and persistence."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

from research_core.domains.base import ModelStrategy

VerificationStatus = Literal["verified_open", "partially_addressed", "already_solved", "inconclusive"]
NoveltyVerdict = Literal["requires_further_verification", "challenged_by_literature", "insufficient_search_evidence"]
EvidenceType = Literal["academic_literature", "external_web", "benchmark_or_code", "citation"]
EvidenceClassification = Literal["supporting", "contradicting", "potentially_solved", "neutral"]
ConfidenceLevel = Literal["low", "medium", "high"]
HypothesisStatus = Literal["proposed", "under_review", "approved", "rejected", "archived"]
SolutionStatus = Literal["proposed", "under_review", "approved", "rejected"]
ComplexityLevel = Literal["low", "medium", "high"]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class GapVerificationInput(BaseModel):
    project_id: str = Field(min_length=1)
    gap_id: str = Field(min_length=1, max_length=200)
    gap_title: str = Field(min_length=1, max_length=400)
    gap_description: str = Field(min_length=1, max_length=8000)
    domain_id: str = "general"
    source_gap_report_id: str | None = None
    search_queries: list[str] = Field(default_factory=list, max_length=5)
    max_literature_results: int = Field(default=6, ge=1, le=15)
    max_web_results: int = Field(default=5, ge=1, le=8)
    include_web_search: bool = True


class ProvenanceEvidenceRecord(BaseModel):
    source_title: str = Field(min_length=1, max_length=500)
    source_identifier_or_url: str = Field(min_length=1, max_length=1000)
    publication_date: str | None = None
    retrieval_date: str = Field(default_factory=utc_now_iso)
    evidence_type: EvidenceType
    classification: EvidenceClassification
    explanation: str = Field(min_length=1)
    confidence: ConfidenceLevel = "medium"
    limitations: str = Field(min_length=1)


class GapVerificationDraft(BaseModel):
    """Structured LLM synthesis grounded strictly on retrieved candidates."""

    verification_status: VerificationStatus = "inconclusive"
    summary: str = Field(min_length=1)
    already_solved_papers: list[str] = Field(default_factory=list)
    evidence: list[ProvenanceEvidenceRecord] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    novelty_verdict: NoveltyVerdict = "requires_further_verification"


class GapVerificationReportData(BaseModel):
    id: str | None = None
    project_id: str
    owner_id: str
    gap_id: str
    gap_title: str
    gap_description: str
    source_gap_report_id: str | None = None
    verification_status: VerificationStatus
    novelty_verdict: NoveltyVerdict
    summary: str
    supporting_count: int = 0
    contradicting_count: int = 0
    potentially_solved_count: int = 0
    already_solved_papers: list[str] = Field(default_factory=list)
    evidence: list[ProvenanceEvidenceRecord] = Field(default_factory=list)
    search_queries_used: list[str] = Field(default_factory=list)
    search_coverage_notes: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    created_at: datetime | None = None


class HypothesisVariable(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    role: Literal["independent", "dependent", "control", "mediating", "other"] = "other"
    metric: str = ""
    description: str = ""


class HypothesisCreateInput(BaseModel):
    project_id: str = Field(min_length=1)
    source_gap_id: str = Field(min_length=1, max_length=200)
    research_gap_id: str | None = None
    gap_version_id: str | None = None
    finalized_snapshot_id: str | None = None
    snapshot_digest: str | None = None
    development_workspace_id: str | None = None
    verification_report_id: str | None = None
    title: str = Field(min_length=1, max_length=300)
    problem_statement: str = Field(min_length=1, max_length=4000)
    hypothesis_statement: str = Field(min_length=1, max_length=4000)
    expected_outcome: str = Field(min_length=1, max_length=4000)
    measurable_variables: list[HypothesisVariable | dict[str, Any] | str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    validation_criteria: list[str] = Field(min_length=1)
    status: HypothesisStatus = "proposed"


class HypothesisUpdateInput(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    problem_statement: str | None = Field(default=None, min_length=1, max_length=4000)
    hypothesis_statement: str | None = Field(default=None, min_length=1, max_length=4000)
    expected_outcome: str | None = Field(default=None, min_length=1, max_length=4000)
    measurable_variables: list[HypothesisVariable | dict[str, Any] | str] | None = None
    assumptions: list[str] | None = None
    validation_criteria: list[str] | None = None
    status: HypothesisStatus | None = None
    review_notes: str | None = Field(default=None, max_length=2000)


class HypothesisData(BaseModel):
    id: str | None = None
    project_id: str
    owner_id: str
    source_gap_id: str
    research_gap_id: str | None = None
    gap_version_id: str | None = None
    finalized_snapshot_id: str | None = None
    snapshot_digest: str | None = None
    development_workspace_id: str | None = None
    verification_report_id: str | None = None
    title: str
    problem_statement: str
    hypothesis_statement: str
    expected_outcome: str
    measurable_variables: list[dict[str, Any]] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    validation_criteria: list[str] = Field(default_factory=list)
    status: HypothesisStatus = "proposed"
    review_notes: str = ""
    version: int = 1
    version_history: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None


class SolutionDesignCreateInput(BaseModel):
    project_id: str = Field(min_length=1)
    hypothesis_id: str = Field(min_length=1)
    title: str = Field(min_length=1, max_length=300)
    model_strategy: ModelStrategy
    pretrained_justification: str = ""
    research_problem: str = Field(min_length=1, max_length=4000)
    proposed_approach: str = Field(min_length=1, max_length=6000)
    technical_reasoning: str = Field(min_length=1, max_length=6000)
    expected_advantages: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(min_length=1)
    implementation_complexity: ComplexityLevel = "medium"
    dataset_requirements: list[str] = Field(default_factory=list)
    computational_requirements: dict[str, Any] | list[str] | str = Field(default_factory=dict)
    evaluation_metrics: list[str] = Field(default_factory=list)
    relevant_literature: list[str] = Field(default_factory=list)
    unresolved_questions: list[str] = Field(default_factory=list)
    status: SolutionStatus = "proposed"

    @model_validator(mode="after")
    def _validate_pretrained_justification(self) -> "SolutionDesignCreateInput":
        if self.model_strategy == "pretrained_adaptation" and not self.pretrained_justification.strip():
            raise ValueError(
                "pretrained_adaptation requires an explicit pretrained_justification explaining why custom_from_scratch or hybrid_architecture is insufficient."
            )
        return self


class SolutionDesignUpdateInput(BaseModel):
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


class SolutionDesignData(BaseModel):
    id: str | None = None
    project_id: str
    owner_id: str
    hypothesis_id: str
    research_gap_id: str | None = None
    finalized_snapshot_id: str | None = None
    snapshot_digest: str | None = None
    development_workspace_id: str | None = None
    title: str
    model_strategy: ModelStrategy
    pretrained_justification: str = ""
    research_problem: str
    proposed_approach: str
    technical_reasoning: str
    expected_advantages: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    implementation_complexity: ComplexityLevel = "medium"
    dataset_requirements: list[str] = Field(default_factory=list)
    computational_requirements: dict[str, Any] | list[str] | str = Field(default_factory=dict)
    evaluation_metrics: list[str] = Field(default_factory=list)
    relevant_literature: list[str] = Field(default_factory=list)
    unresolved_questions: list[str] = Field(default_factory=list)
    status: SolutionStatus = "proposed"
    review_notes: str = ""
    version: int = 1
    version_history: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @model_validator(mode="after")
    def _validate_pretrained_justification(self) -> "SolutionDesignData":
        if self.model_strategy == "pretrained_adaptation" and not self.pretrained_justification.strip():
            raise ValueError(
                "pretrained_adaptation requires a non-empty pretrained_justification."
            )
        return self


class MethodologyCreateInput(BaseModel):
    project_id: str = Field(min_length=1)
    solution_design_id: str = Field(min_length=1)
    title: str = Field(min_length=1, max_length=300)
    architecture_description: str = Field(min_length=1)
    component_descriptions: list[dict[str, Any] | str] = Field(min_length=1)
    data_preprocessing: list[str] | str = Field(min_length=1)
    dataset_split_strategy: str = Field(min_length=1)
    baseline_methods: list[str] = Field(min_length=1)
    proposed_method: str = Field(min_length=1)
    training_strategy: str = Field(min_length=1)
    hyperparameters: dict[str, Any] = Field(default_factory=dict)
    evaluation_metrics: list[str] = Field(min_length=1)
    ablation_studies: list[str] = Field(default_factory=list)
    reproducibility_requirements: list[str] | dict[str, Any] = Field(default_factory=list)
    expected_computational_resources: dict[str, Any] | str = Field(default_factory=dict)


class MethodologyUpdateInput(BaseModel):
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


class MethodologyData(BaseModel):
    id: str | None = None
    project_id: str
    owner_id: str
    solution_design_id: str
    research_gap_id: str | None = None
    finalized_snapshot_id: str | None = None
    snapshot_digest: str | None = None
    development_workspace_id: str | None = None
    title: str
    version: int = 1
    architecture_description: str
    component_descriptions: list[Any] = Field(default_factory=list)
    data_preprocessing: list[str] | str
    dataset_split_strategy: str
    baseline_methods: list[str] = Field(default_factory=list)
    proposed_method: str
    training_strategy: str
    hyperparameters: dict[str, Any] = Field(default_factory=dict)
    evaluation_metrics: list[str] = Field(default_factory=list)
    ablation_studies: list[str] = Field(default_factory=list)
    reproducibility_requirements: list[str] | dict[str, Any] = Field(default_factory=list)
    expected_computational_resources: dict[str, Any] | str = Field(default_factory=dict)
    version_history: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None
