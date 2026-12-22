"""SQLAlchemy models for Stage 1-3 AI Research Co-pilot conversations, evidence, and revision proposals."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from database.base import Base

_JSON_VARIANT = JSON().with_variant(JSONB(), "postgresql")


class CandidateConversation(Base):
    """Persistent conversation thread bound strictly to one Stage 1-3 candidate artifact."""

    __tablename__ = "candidate_conversations"
    __table_args__ = (
        Index(
            "ix_cand_conv_owner_ws_artifact",
            "owner_id",
            "development_workspace_id",
            "artifact_type",
            "artifact_id",
            "status",
        ),
        Index("ix_cand_conv_project_updated", "project_id", "updated_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    development_workspace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("gap_development_workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )
    research_gap_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    finalized_snapshot_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    snapshot_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    artifact_type: Mapped[str] = mapped_column(String(40), nullable=False)
    artifact_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    artifact_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    title: Mapped[str] = mapped_column(String(300), nullable=False, default="Co-pilot Discussion")
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="active", server_default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class CandidateConversationMessage(Base):
    """Message inside a candidate-scoped AI Co-pilot conversation."""

    __tablename__ = "candidate_conversation_messages"
    __table_args__ = (
        Index("ix_cand_msg_conv_created", "conversation_id", "created_at"),
        Index("ix_cand_msg_owner", "owner_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("candidate_conversations.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    intent: Mapped[str] = mapped_column(String(40), nullable=False, default="direct_discussion")
    action_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    artifact_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    search_queries: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    citations: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    revision_proposal_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    telemetry: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class CandidateRevisionProposal(Base):
    """AI-suggested revision proposal with field diff, rationale, citations, and optimistic version lock."""

    __tablename__ = "candidate_revision_proposals"
    __table_args__ = (
        Index("ix_cand_rev_artifact_status", "artifact_type", "artifact_id", "status", "created_at"),
        Index("ix_cand_rev_ws_owner", "owner_id", "development_workspace_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    development_workspace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("gap_development_workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("candidate_conversations.id", ondelete="SET NULL"),
        nullable=True,
    )
    artifact_type: Mapped[str] = mapped_column(String(40), nullable=False)
    artifact_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    parent_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    parent_snapshot: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    proposed_content: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    changed_fields: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    diff_items: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    explanation: Mapped[str] = mapped_column(Text, nullable=False, default="")
    evidence_references: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    ai_model: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="proposed", server_default="proposed")
    reviewer_notes: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    accepted_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class CandidateEvidenceReference(Base):
    """Structured provenance record for external academic/web sources retrieved during Co-pilot research."""

    __tablename__ = "candidate_evidence_references"
    __table_args__ = (
        Index("ix_cand_ev_conv_artifact", "conversation_id", "artifact_id"),
        Index("ix_cand_ev_rev", "revision_proposal_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    development_workspace_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("gap_development_workspaces.id", ondelete="CASCADE"),
        nullable=False,
    )
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("candidate_conversations.id", ondelete="CASCADE"),
        nullable=True,
    )
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("candidate_conversation_messages.id", ondelete="CASCADE"),
        nullable=True,
    )
    revision_proposal_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("candidate_revision_proposals.id", ondelete="SET NULL"),
        nullable=True,
    )
    artifact_type: Mapped[str] = mapped_column(String(40), nullable=False)
    artifact_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False, index=True)
    source_title: Mapped[str] = mapped_column(String(500), nullable=False)
    authors: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    publication_year: Mapped[str | None] = mapped_column(String(20), nullable=True)
    publisher_or_repo: Mapped[str] = mapped_column(String(250), nullable=False, default="", server_default="")
    url: Mapped[str] = mapped_column(String(1000), nullable=False, default="", server_default="")
    doi: Mapped[str | None] = mapped_column(String(200), nullable=True)
    retrieved_date: Mapped[str] = mapped_column(String(64), nullable=False)
    extracted_passage: Mapped[str] = mapped_column(Text, nullable=False, default="")
    evidence_type: Mapped[str] = mapped_column(String(40), nullable=False, default="indirect_evidence")
    stance: Mapped[str] = mapped_column(String(30), nullable=False, default="neutral")
    source_provider: Mapped[str] = mapped_column(String(64), nullable=False, default="web_search")
    is_peer_reviewed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
