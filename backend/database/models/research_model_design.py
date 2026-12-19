"""SQLAlchemy models for Phase 4 Model Workspace & immutable Architecture Versions.

Source code generation and trained checkpoints belong to later phases and are
never stored inside PostgreSQL here.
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


class ModelDesign(Base):
    __tablename__ = "model_designs"
    __table_args__ = (
        Index("ix_model_designs_owner_project", "owner_id", "project_id"),
        Index("ix_model_designs_solution", "solution_design_id"),
        Index("ix_model_designs_methodology", "methodology_id"),
        CheckConstraint(
            "strategy != 'pretrained_adaptation' OR length(trim(pretrained_justification)) > 0",
            name="ck_model_design_pretrained_justification",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    hypothesis_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_hypotheses.id", ondelete="CASCADE"),
        nullable=False,
    )
    solution_design_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("solution_designs.id", ondelete="CASCADE"),
        nullable=False,
    )
    methodology_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_methodologies.id", ondelete="CASCADE"),
        nullable=False,
    )
    dataset_version_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("dataset_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    environment_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_environments.id", ondelete="SET NULL"),
        nullable=True,
    )
    research_gap_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    finalized_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    snapshot_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    development_workspace_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    model_name: Mapped[str] = mapped_column(String(200), nullable=False)
    strategy: Mapped[str] = mapped_column(String(40), nullable=False)
    pretrained_justification: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    framework: Mapped[str] = mapped_column(String(40), nullable=False, default="pytorch", server_default="pytorch")
    architecture_spec: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    validation_report: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    estimated_resources: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    review_status: Mapped[str] = mapped_column(String(30), nullable=False, default="proposed", server_default="proposed")
    review_notes: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class ModelArchitectureVersion(Base):
    """Immutable append-only architecture snapshot."""

    __tablename__ = "model_architecture_versions"
    __table_args__ = (
        UniqueConstraint("model_design_id", "version_number", name="uq_model_arch_version_number"),
        Index("ix_model_arch_versions_design_created", "model_design_id", "created_at"),
        Index("ix_model_arch_versions_project", "project_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    model_design_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("model_designs.id", ondelete="CASCADE"),
        nullable=False,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    parent_version_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("model_architecture_versions.id", ondelete="SET NULL"),
        nullable=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    strategy: Mapped[str] = mapped_column(String(40), nullable=False)
    framework: Mapped[str] = mapped_column(String(40), nullable=False)
    architecture_spec: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    validation_report: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    estimated_resources: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    review_status: Mapped[str] = mapped_column(String(30), nullable=False, default="proposed", server_default="proposed")
    change_summary: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="")
    is_locked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
