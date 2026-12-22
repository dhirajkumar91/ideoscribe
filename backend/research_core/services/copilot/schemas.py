"""Pydantic v2 contracts for the shared Stage 1-3 AI Research Co-pilot."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field

ArtifactType = Literal["hypothesis", "solution_design", "methodology"]
CopilotIntent = Literal["direct_discussion", "research_assisted", "revision_request"]
EvidenceType = Literal[
    "direct_evidence",
    "indirect_evidence",
    "interpretation",
    "unverified_claim",
    "contradictory_finding",
]
EvidenceStance = Literal["supporting", "contradicting", "neutral"]
RevisionStatus = Literal["proposed", "accepted", "rejected", "superseded"]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class EvidenceCitation(BaseModel):
    id: str | None = None
    source_title: str = Field(min_length=1, max_length=500)
    authors: list[str] = Field(default_factory=list)
    publication_year: str | None = None
    publisher_or_repo: str = ""
    url: str = ""
    doi: str | None = None
    retrieved_date: str = Field(default_factory=utc_now_iso)
    extracted_passage: str = ""
    evidence_type: EvidenceType = "indirect_evidence"
    stance: EvidenceStance = "neutral"
    source_provider: str = "web_search"
    is_peer_reviewed: bool | None = None


class RevisionDiffEntry(BaseModel):
    field: str
    label: str
    change_type: Literal["added", "modified", "removed"]
    before: Any = None
    after: Any = None
    reason: str = ""


class CandidateRevisionProposalData(BaseModel):
    id: str | None = None
    owner_id: str
    project_id: str
    development_workspace_id: str
    conversation_id: str | None = None
    artifact_type: ArtifactType
    artifact_id: str
    parent_version: int = 1
    parent_snapshot: dict[str, Any] = Field(default_factory=dict)
    proposed_content: dict[str, Any] = Field(default_factory=dict)
    changed_fields: list[str] = Field(default_factory=list)
    diff_items: list[RevisionDiffEntry] = Field(default_factory=list)
    explanation: str = ""
    evidence_references: list[EvidenceCitation] = Field(default_factory=list)
    ai_model: str = ""
    status: RevisionStatus = "proposed"
    reviewer_notes: str = ""
    accepted_version: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


# Compact branch-free Gemini structured output schema for revision proposals.
class _GeminiRevisionProposalSchema(BaseModel):
    explanation: str
    proposed_payload_json: str
    field_reasons_json: str
    cited_urls: list[str]
    limitations_note: str


# Compact branch-free Gemini structured output schema for evidence-backed extraction.
class _GeminiEvidenceClassificationItem(BaseModel):
    url: str
    evidence_type: str
    stance: str
    extracted_passage: str


class _GeminiEvidenceAnalysisSchema(BaseModel):
    items: list[_GeminiEvidenceClassificationItem]
