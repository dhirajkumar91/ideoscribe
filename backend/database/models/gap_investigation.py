"""SQLAlchemy models for Interactive Research Gap Investigation & Decision Workflow.

Connects discovered gaps from AnalysisReport JSON payloads into first-class
versioned entities with strict lifecycle states, audit decisions, parent/child
relationships, pending researcher-approval proposals, gap-scoped investigation
sessions, and immutable finalized snapshots feeding Phase 1-9 development.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from database.base import Base

_JSON_VARIANT = JSON().with_variant(JSONB(), "postgresql")


class ResearchGap(Base):
    __tablename__ = "research_gaps"
    __table_args__ = (
        Index("ix_research_gaps_project_status", "project_id", "status"),
        Index("ix_research_gaps_owner_project", "owner_id", "project_id"),
        Index("ix_research_gaps_project_updated", "project_id", "updated_at"),
        CheckConstraint(
            "status IN ('identified', 'selected', 'under_investigation', "
            "'verification_in_progress', 'verification_completed', 'refinement_pending', "
            "'finalized', 'deferred', 'rejected', 'discarded')",
            name="ck_research_gaps_valid_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    external_gap_key: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    source_gap_report_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("analysis_reports.id", ondelete="SET NULL"),
        nullable=True,
    )

    title: Mapped[str] = mapped_column(String(400), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    research_question: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    primary_dimension: Mapped[str] = mapped_column(String(100), nullable=False, default="general", server_default="general")
    gap_origin: Mapped[str] = mapped_column(String(80), nullable=False, default="discovered", server_default="discovered")
    confidence: Mapped[str] = mapped_column(String(20), nullable=False, default="medium", server_default="medium")
    why_it_matters: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")

    originating_papers: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    source_paper_ids: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    evidence_summary: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    known_limitations: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    unresolved_assumptions: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)

    status: Mapped[str] = mapped_column(String(40), nullable=False, default="identified", server_default="identified")
    previous_status: Mapped[str | None] = mapped_column(String(40), nullable=True)

    current_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    current_version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")

    latest_verification_report_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    last_verification_status: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default="unverified",
        server_default="unverified",
    )
    supporting_evidence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    contradicting_evidence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")

    finalized_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finalized_by: Mapped[str | None] = mapped_column(String(64), nullable=True)

    decision_reason: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    is_discarded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    discarded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    discarded_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    discard_reason: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class ResearchGapVersion(Base):
    __tablename__ = "research_gap_versions"
    __table_args__ = (
        UniqueConstraint("research_gap_id", "version_number", name="uq_research_gap_version_number"),
        Index("ix_research_gap_versions_gap_created", "research_gap_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    research_gap_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_gaps.id", ondelete="CASCADE"),
        nullable=False,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(400), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    research_question: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    primary_dimension: Mapped[str] = mapped_column(String(100), nullable=False, default="general", server_default="general")
    originating_papers: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    known_limitations: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    unresolved_assumptions: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    change_type: Mapped[str] = mapped_column(String(40), nullable=False, default="initial_discovery", server_default="initial_discovery")
    change_reason: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    changed_by: Mapped[str] = mapped_column(String(64), nullable=False)
    verification_report_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    is_finalized_snapshot: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class GapFinalizedSnapshot(Base):
    __tablename__ = "gap_finalized_snapshots"
    __table_args__ = (
        Index("ix_gap_finalized_snapshots_gap", "research_gap_id", "approved_at"),
        Index("ix_gap_finalized_snapshots_project", "project_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    research_gap_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_gaps.id", ondelete="CASCADE"),
        nullable=False,
    )
    gap_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_gap_versions.id", ondelete="RESTRICT"),
        nullable=False,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(400), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    research_question: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    primary_dimension: Mapped[str] = mapped_column(String(100), nullable=False, default="general", server_default="general")
    originating_papers: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    supporting_evidence: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    contradicting_evidence: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    verification_report_ids: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    known_limitations: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    unresolved_assumptions: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    final_notes: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    approved_by: Mapped[str] = mapped_column(String(64), nullable=False)
    content_checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    immutable_locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    approved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class GapRelationship(Base):
    __tablename__ = "gap_relationships"
    __table_args__ = (
        UniqueConstraint(
            "source_gap_id",
            "target_gap_id",
            "relationship_type",
            name="uq_gap_relationship_edge",
        ),
        Index("ix_gap_relationships_source", "source_gap_id"),
        Index("ix_gap_relationships_target", "target_gap_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_gap_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_gaps.id", ondelete="CASCADE"),
        nullable=False,
    )
    target_gap_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_gaps.id", ondelete="CASCADE"),
        nullable=False,
    )
    relationship_type: Mapped[str] = mapped_column(String(40), nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class GapDecisionRecord(Base):
    __tablename__ = "gap_decisions"
    __table_args__ = (
        Index("ix_gap_decisions_gap_created", "research_gap_id", "created_at"),
        Index("ix_gap_decisions_project", "project_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    research_gap_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_gaps.id", ondelete="CASCADE"),
        nullable=False,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    gap_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    decision_type: Mapped[str] = mapped_column(String(40), nullable=False)
    from_status: Mapped[str] = mapped_column(String(40), nullable=False)
    to_status: Mapped[str] = mapped_column(String(40), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    decided_by: Mapped[str] = mapped_column(String(64), nullable=False)
    metadata_json: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class GapProposal(Base):
    __tablename__ = "gap_proposals"
    __table_args__ = (
        Index("ix_gap_proposals_project_status", "project_id", "status"),
        Index("ix_gap_proposals_gap", "research_gap_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    research_gap_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_gaps.id", ondelete="CASCADE"),
        nullable=True,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_conversations.id", ondelete="SET NULL"),
        nullable=True,
    )
    proposal_type: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", server_default="pending")
    proposal_payload: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    rationale: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    proposed_by: Mapped[str] = mapped_column(String(64), nullable=False, default="assistant", server_default="assistant")
    resolved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class GapInvestigationSession(Base):
    __tablename__ = "gap_investigation_sessions"
    __table_args__ = (
        UniqueConstraint("conversation_id", name="uq_gap_investigation_conversation"),
        Index("ix_gap_investigation_gap_updated", "research_gap_id", "last_activity_at"),
        Index("ix_gap_investigation_project", "project_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    research_gap_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_gaps.id", ondelete="CASCADE"),
        nullable=False,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_conversations.id", ondelete="CASCADE"),
        nullable=False,
    )
    active_gap_version_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_gap_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="active", server_default="active")
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    context_snapshot: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
    last_activity_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
