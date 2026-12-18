"""Typed Pydantic contracts for the interactive Research Gap Investigation workflow."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

VerificationMode = Literal["llm", "web", "combined"]
GapRelationshipType = Literal["split_child", "related_to", "derived_from"]


class GapSyncItem(BaseModel):
    external_gap_key: str = Field(min_length=1, max_length=200)
    source_gap_report_id: str | None = None
    title: str = Field(min_length=1, max_length=400)
    description: str = Field(min_length=1, max_length=12000)
    research_question: str = ""
    primary_dimension: str = "general"
    gap_origin: str = "discovered"
    confidence: str = "medium"
    why_it_matters: str = ""
    originating_papers: list[str] = Field(default_factory=list)
    source_paper_ids: list[str] = Field(default_factory=list)
    evidence_summary: list[dict[str, Any]] = Field(default_factory=list)
    known_limitations: list[str] = Field(default_factory=list)
    unresolved_assumptions: list[str] = Field(default_factory=list)


class GapVerificationRunRequest(BaseModel):
    mode: VerificationMode = "combined"
    search_queries: list[str] = Field(default_factory=list, max_length=6)
    focus_contradictions: bool = True
    max_literature_results: int = Field(default=6, ge=1, le=15)
    max_web_results: int = Field(default=5, ge=1, le=8)
    conversation_id: str | None = None


class GapEditProposalRequest(BaseModel):
    proposed_title: str | None = Field(default=None, min_length=1, max_length=400)
    proposed_description: str | None = Field(default=None, min_length=1, max_length=12000)
    proposed_research_question: str | None = Field(default=None, max_length=4000)
    proposed_primary_dimension: str | None = Field(default=None, max_length=100)
    proposed_limitations: list[str] | None = None
    proposed_assumptions: list[str] | None = None
    rationale: str = Field(default="", max_length=2000)
    use_llm: bool = False
    instruction: str = Field(default="", max_length=2000)
    conversation_id: str | None = None


class GapSplitChildInput(BaseModel):
    title: str = Field(min_length=1, max_length=400)
    description: str = Field(min_length=1, max_length=8000)
    research_question: str = ""
    primary_dimension: str = "general"


class GapSplitProposalRequest(BaseModel):
    children: list[GapSplitChildInput] = Field(default_factory=list, max_length=6)
    rationale: str = Field(default="", max_length=2000)
    use_llm: bool = False
    conversation_id: str | None = None


class RelatedGapProposalRequest(BaseModel):
    title: str = Field(default="", max_length=400)
    description: str = Field(default="", max_length=8000)
    research_question: str = ""
    primary_dimension: str = "general"
    relationship_type: GapRelationshipType = "related_to"
    rationale: str = Field(default="", max_length=2000)
    use_llm: bool = False
    prompt_hint: str = Field(default="", max_length=2000)
    conversation_id: str | None = None


class GapDecisionRequest(BaseModel):
    reason: str = Field(default="", max_length=2000)
    notes: str = Field(default="", max_length=4000)


class GapFinalizeRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=400)
    description: str | None = Field(default=None, min_length=1, max_length=12000)
    research_question: str | None = Field(default=None, max_length=4000)
    known_limitations: list[str] | None = None
    unresolved_assumptions: list[str] | None = None
    final_notes: str = Field(default="", max_length=4000)
    confirmed: bool = True


class GapStartInvestigationRequest(BaseModel):
    force_new_conversation: bool = False
    web_search_enabled: bool = False
    title: str | None = Field(default=None, max_length=200)


class GapDevelopHypothesesRequest(BaseModel):
    count: int = Field(default=2, ge=1, le=5)
    use_llm: bool = True
    manual_hypothesis: dict[str, Any] | None = None
