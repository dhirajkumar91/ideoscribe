"""Database model for Phase 2 Research Environment configuration metadata."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    JSON,
    String,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from database.base import Base

_JSON_VARIANT = JSON().with_variant(JSONB(), "postgresql")


class ResearchEnvironment(Base):
    """Stores approved/candidate compute environment metadata (never raw secrets or file inventories)."""

    __tablename__ = "research_environments"
    __table_args__ = (
        Index("ix_research_environments_owner_active", "owner_id", "is_active"),
        Index("ix_research_environments_project", "project_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=True,
    )
    environment_name: Mapped[str] = mapped_column(String(200), nullable=False)
    operating_system: Mapped[str] = mapped_column(String(120), nullable=False)
    python_executable: Mapped[str] = mapped_column(String(500), nullable=False)
    python_version: Mapped[str] = mapped_column(String(40), nullable=False)
    framework: Mapped[str] = mapped_column(String(60), nullable=False, default="none", server_default="none")
    framework_version: Mapped[str | None] = mapped_column(String(60), nullable=True)
    compute_provider: Mapped[str] = mapped_column(String(60), nullable=False, default="local", server_default="local")
    device_type: Mapped[str] = mapped_column(String(30), nullable=False, default="cpu", server_default="cpu")
    storage_config: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    environment_config: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    validation_status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending", server_default="pending")
    validation_report: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
