"""SQLAlchemy models for Phase 5 generated code projects, versions, and workspace file metadata."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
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


class ResearchCodeProject(Base):
    __tablename__ = "research_code_projects"
    __table_args__ = (
        Index("ix_research_code_projects_owner_project", "owner_id", "project_id"),
        Index("ix_research_code_projects_model", "model_design_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    model_design_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("model_designs.id", ondelete="CASCADE"),
        nullable=False,
    )
    architecture_version_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("model_architecture_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    dataset_version_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("dataset_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    methodology_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_methodologies.id", ondelete="CASCADE"),
        nullable=False,
    )
    research_gap_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    finalized_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    snapshot_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    development_workspace_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    framework: Mapped[str] = mapped_column(String(40), nullable=False)
    storage_uri: Mapped[str] = mapped_column(String(1000), nullable=False)
    current_version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    validation_status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending", server_default="pending")
    validation_report: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    review_status: Mapped[str] = mapped_column(String(30), nullable=False, default="proposed", server_default="proposed")
    review_notes: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    metadata_json: Mapped[dict] = mapped_column("metadata", _JSON_VARIANT, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class CodeGenerationVersion(Base):
    """Immutable code workspace snapshots, manifests, and proposed repairs."""

    __tablename__ = "code_generation_versions"
    __table_args__ = (
        UniqueConstraint("code_project_id", "version_number", name="uq_code_gen_version_number"),
        Index("ix_code_gen_versions_project", "code_project_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code_project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_code_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    parent_version_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("code_generation_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(String(40), nullable=False, default="committed", server_default="committed")
    is_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    manifest: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    files_snapshot: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    validation_report: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    repair_proposal: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    change_summary: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class CodeWorkspaceFile(Base):
    """Indexed metadata for active files inside a ResearchCodeProject workspace."""

    __tablename__ = "code_workspace_files"
    __table_args__ = (
        UniqueConstraint("code_project_id", "relative_path", name="uq_code_workspace_file_path"),
        Index("ix_code_workspace_files_project", "code_project_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    code_project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_code_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    relative_path: Mapped[str] = mapped_column(String(500), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
