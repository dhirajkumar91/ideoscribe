"""SQLAlchemy models for Phase 9 Research Manuscript Generation & Scientific Writing."""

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
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from database.base import Base

_JSON_VARIANT = JSON().with_variant(JSONB(), "postgresql")


class ResearchManuscript(Base):
    __tablename__ = "research_manuscripts"
    __table_args__ = (
        Index("ix_research_manuscripts_owner_project", "owner_id", "project_id"),
        Index("ix_research_manuscripts_project_updated", "project_id", "updated_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("research_projects.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(400), nullable=False)
    abstract: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    research_area: Mapped[str] = mapped_column(String(120), nullable=False, default="general", server_default="general")
    manuscript_type: Mapped[str] = mapped_column(
        String(40), nullable=False, default="research_article", server_default="research_article"
    )
    target_venue: Mapped[str] = mapped_column(String(200), nullable=False, default="", server_default="")
    citation_style: Mapped[str] = mapped_column(String(20), nullable=False, default="IEEE", server_default="IEEE")
    language: Mapped[str] = mapped_column(String(40), nullable=False, default="en", server_default="en")
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="draft", server_default="draft")
    current_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    evidence_snapshot_digest: Mapped[str] = mapped_column(String(64), nullable=False, default="", server_default="")
    evidence_snapshot: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    # Set when the manuscript was written from a verified research gap (Gap-to-Paper).
    source_gap_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    source_snapshot_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Step-by-step generation job: steps, progress, library papers, fact cards, errors.
    generation_state: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class ManuscriptVersion(Base):
    __tablename__ = "manuscript_versions"
    __table_args__ = (
        UniqueConstraint("manuscript_id", "version_number", name="uq_manuscript_version_number"),
        Index("ix_manuscript_versions_manuscript_created", "manuscript_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    manuscript_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("research_manuscripts.id", ondelete="CASCADE"), nullable=False
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(400), nullable=False)
    status_at_snapshot: Mapped[str] = mapped_column(String(30), nullable=False, default="draft", server_default="draft")
    structured_content: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    source_snapshot: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    generation_metadata: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    content_checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    change_summary: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    created_by: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class ManuscriptSection(Base):
    __tablename__ = "manuscript_sections"
    __table_args__ = (
        Index("ix_manuscript_sections_manuscript_order", "manuscript_id", "sort_order"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    manuscript_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("research_manuscripts.id", ondelete="CASCADE"), nullable=False
    )
    section_type: Mapped[str] = mapped_column(String(60), nullable=False)
    heading: Mapped[str] = mapped_column(String(300), nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    content: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending", server_default="pending")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    ai_generated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    pending_suggestion: Mapped[str | None] = mapped_column(Text, nullable=True)
    suggestion_metadata: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    evidence_references: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    citation_references: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    reviewer_comments: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    revision_history: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    generation_metadata: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class ManuscriptClaim(Base):
    __tablename__ = "manuscript_claims"
    __table_args__ = (
        Index("ix_manuscript_claims_manuscript_section", "manuscript_id", "section_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    manuscript_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("research_manuscripts.id", ondelete="CASCADE"), nullable=False
    )
    section_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("manuscript_sections.id", ondelete="CASCADE"), nullable=False
    )
    claim_text: Mapped[str] = mapped_column(Text, nullable=False)
    claim_type: Mapped[str] = mapped_column(String(40), nullable=False)
    evidence_references: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    validation_status: Mapped[str] = mapped_column(
        String(40), nullable=False, default="pending_validation", server_default="pending_validation"
    )
    confidence_or_support_level: Mapped[str] = mapped_column(
        String(40), nullable=False, default="unverified", server_default="unverified"
    )
    explanation: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    issues: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    reviewer_status: Mapped[str] = mapped_column(
        String(40), nullable=False, default="pending", server_default="pending"
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class ManuscriptCitation(Base):
    __tablename__ = "manuscript_citations"
    __table_args__ = (
        UniqueConstraint("manuscript_id", "citation_key", name="uq_manuscript_citation_key"),
        Index("ix_manuscript_citations_manuscript", "manuscript_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    manuscript_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("research_manuscripts.id", ondelete="CASCADE"), nullable=False
    )
    paper_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    citation_key: Mapped[str] = mapped_column(String(120), nullable=False)
    citation_style: Mapped[str] = mapped_column(String(20), nullable=False, default="IEEE", server_default="IEEE")
    bibliographic_metadata: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    doi: Mapped[str | None] = mapped_column(String(255), nullable=True)
    verification_status: Mapped[str] = mapped_column(
        String(40), nullable=False, default="metadata_exists", server_default="metadata_exists"
    )
    formatted_reference: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    reference_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    missing_fields: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class ManuscriptArtifact(Base):
    """Generated figures and tables grounded in actual project evaluation/experiment records."""

    __tablename__ = "manuscript_artifacts"
    __table_args__ = (
        Index("ix_manuscript_artifacts_manuscript_kind", "manuscript_id", "artifact_kind"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    manuscript_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("research_manuscripts.id", ondelete="CASCADE"), nullable=False
    )
    artifact_kind: Mapped[str] = mapped_column(String(20), nullable=False)  # figure | table
    artifact_type: Mapped[str] = mapped_column(String(80), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    caption: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    illustrative: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    source_artifact_ids: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    structured_payload: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    rendered_markdown: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    rendered_latex: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    storage_uri: Mapped[str] = mapped_column(String(1000), nullable=False, default="", server_default="")
    checksum: Mapped[str] = mapped_column(String(64), nullable=False, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class ManuscriptExport(Base):
    __tablename__ = "manuscript_exports"
    __table_args__ = (
        Index("ix_manuscript_exports_manuscript_created", "manuscript_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    manuscript_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("research_manuscripts.id", ondelete="CASCADE"), nullable=False
    )
    manuscript_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("manuscript_versions.id", ondelete="RESTRICT"), nullable=False
    )
    export_format: Mapped[str] = mapped_column(String(20), nullable=False)
    target_venue: Mapped[str] = mapped_column(String(200), nullable=False, default="", server_default="")
    storage_reference: Mapped[str] = mapped_column(String(1000), nullable=False, default="", server_default="")
    filename: Mapped[str] = mapped_column(String(255), nullable=False, default="", server_default="")
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    checksum: Mapped[str] = mapped_column(String(64), nullable=False, default="", server_default="")
    export_status: Mapped[str] = mapped_column(String(30), nullable=False, default="completed", server_default="completed")
    error_message: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
