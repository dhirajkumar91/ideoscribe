"""Add research_environments table for Phase 2 Research Environment Manager.

Revision ID: e1f4a9c28b02
Revises: d8e2c4f19a01
Create Date: 2026-12-16 16:00:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "e1f4a9c28b02"
down_revision: Union[str, Sequence[str], None] = "d8e2c4f19a01"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "research_environments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_projects.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("environment_name", sa.String(length=200), nullable=False),
        sa.Column("operating_system", sa.String(length=120), nullable=False),
        sa.Column("python_executable", sa.String(length=500), nullable=False),
        sa.Column("python_version", sa.String(length=40), nullable=False),
        sa.Column("framework", sa.String(length=60), nullable=False, server_default="none"),
        sa.Column("framework_version", sa.String(length=60), nullable=True),
        sa.Column("compute_provider", sa.String(length=60), nullable=False, server_default="local"),
        sa.Column("device_type", sa.String(length=30), nullable=False, server_default="cpu"),
        sa.Column("storage_config", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("environment_config", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("validation_status", sa.String(length=30), nullable=False, server_default="pending"),
        sa.Column("validation_report", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_research_environments_owner_id", "research_environments", ["owner_id"])
    op.create_index("ix_research_environments_owner_active", "research_environments", ["owner_id", "is_active"])
    op.create_index("ix_research_environments_project", "research_environments", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_research_environments_project", table_name="research_environments")
    op.drop_index("ix_research_environments_owner_active", table_name="research_environments")
    op.drop_index("ix_research_environments_owner_id", table_name="research_environments")
    op.drop_table("research_environments")
