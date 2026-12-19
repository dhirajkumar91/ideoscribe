"""SQLAlchemy model for Verified Research Gap Development Workspaces."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    JSON,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from database.base import Base

_JSON_VARIANT = JSON().with_variant(JSONB(), "postgresql")


class GapDevelopmentWorkspace(Base):
    """Tracks independent 7-stage research development progress bound to an immutable GapFinalizedSnapshot."""

    __tablename__ = "gap_development_workspaces"
    __table_args__ = (
        UniqueConstraint("finalized_snapshot_id", name="uq_gap_dev_workspace_snapshot"),
        Index("ix_gap_dev_workspace_owner_project", "owner_id", "project_id"),
        Index("ix_gap_dev_workspace_gap", "research_gap_id", "created_at"),
        CheckConstraint(
            "current_stage IN ('hypothesis', 'solution_design', 'methodology', "
            "'architecture', 'experiment_planning', 'implementation', 'evaluation', 'completed')",
            name="ck_gap_dev_workspace_stage",
        ),
        CheckConstraint(
            "status IN ('active', 'superseded', 'completed')",
            name="ck_gap_dev_workspace_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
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
    finalized_snapshot_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("gap_finalized_snapshots.id", ondelete="RESTRICT"),
        nullable=False,
    )
    snapshot_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(400), nullable=False)

    current_stage: Mapped[str] = mapped_column(
        String(40),
        nullable=False,
        default="hypothesis",
        server_default="hypothesis",
    )
    stage_statuses: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    stage_history: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)

    selected_hypothesis_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    selected_solution_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    selected_methodology_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    selected_model_design_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    selected_architecture_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    selected_dataset_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    selected_dataset_split_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    selected_environment_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    selected_code_project_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    selected_code_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    selected_experiment_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    selected_experiment_run_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    selected_evaluation_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)

    provenance_summary: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="active",
        server_default="active",
    )

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
