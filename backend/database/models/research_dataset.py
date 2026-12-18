"""SQLAlchemy models for Phase 3 Dataset Intelligence & Management."""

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


class ResearchDataset(Base):
    """Project-scoped dataset metadata header (binary payloads live in DatasetStore)."""

    __tablename__ = "research_datasets"
    __table_args__ = (
        Index("ix_research_datasets_owner_project", "owner_id", "project_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    domain_id: Mapped[str] = mapped_column(String(64), nullable=False, default="general", server_default="general")
    format_name: Mapped[str] = mapped_column(String(40), nullable=False)
    latest_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    metadata_json: Mapped[dict] = mapped_column("metadata", _JSON_VARIANT, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="active", server_default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class DatasetVersion(Base):
    """Immutable dataset version pointing to stored artifacts + sealed SHA-256 manifest."""

    __tablename__ = "dataset_versions"
    __table_args__ = (
        UniqueConstraint("dataset_id", "version_number", name="uq_dataset_version_number"),
        Index("ix_dataset_versions_dataset_created", "dataset_id", "created_at"),
        Index("ix_dataset_versions_project", "project_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    dataset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_datasets.id", ondelete="CASCADE"),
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
        ForeignKey("dataset_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    storage_uri: Mapped[str] = mapped_column(String(1000), nullable=False)
    relative_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    file_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    manifest: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    schema_summary: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    inspection_report_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="ready", server_default="ready")
    is_locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class DatasetInspectionReport(Base):
    """Measured facts, inferred suggestions, and validation results for a dataset version."""

    __tablename__ = "dataset_inspection_reports"
    __table_args__ = (
        Index("ix_dataset_inspection_dataset", "dataset_id", "created_at"),
        Index("ix_dataset_inspection_version", "version_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    dataset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_datasets.id", ondelete="CASCADE"),
        nullable=False,
    )
    version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("dataset_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    domain_id: Mapped[str] = mapped_column(String(64), nullable=False, default="general", server_default="general")
    detected_format: Mapped[str] = mapped_column(String(40), nullable=False)
    measured_facts: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    inferred_suggestions: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    validation_status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending", server_default="pending")
    validation_report: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class DatasetSplit(Base):
    """Reproducible, leakage-checked dataset split configuration and assignments."""

    __tablename__ = "dataset_splits"
    __table_args__ = (
        Index("ix_dataset_splits_version", "version_id", "created_at"),
        Index("ix_dataset_splits_project", "project_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    dataset_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_datasets.id", ondelete="CASCADE"),
        nullable=False,
    )
    version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("dataset_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    strategy: Mapped[str] = mapped_column(String(40), nullable=False)
    random_seed: Mapped[int] = mapped_column(Integer, nullable=False, default=42, server_default="42")
    split_ratios: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    grouping_column: Mapped[str | None] = mapped_column(String(200), nullable=True)
    stratification_column: Mapped[str | None] = mapped_column(String(200), nullable=True)
    record_counts: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    split_assignments: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    leakage_check_passed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="proposed", server_default="proposed")
    approved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class MethodologyDatasetLink(Base):
    """Explicit researcher-approved link between a Phase 1 methodology and an approved dataset version."""

    __tablename__ = "methodology_dataset_links"
    __table_args__ = (
        UniqueConstraint("methodology_id", "dataset_version_id", name="uq_methodology_dataset_version"),
        Index("ix_methodology_dataset_project", "project_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    methodology_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_methodologies.id", ondelete="CASCADE"),
        nullable=False,
    )
    dataset_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("dataset_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    compatibility_status: Mapped[str] = mapped_column(String(30), nullable=False, default="compatible", server_default="compatible")
    compatibility_report: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    researcher_approved: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
