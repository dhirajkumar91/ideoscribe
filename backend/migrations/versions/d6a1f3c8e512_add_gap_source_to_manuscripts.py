"""add gap source and generation state to research manuscripts (Gap-to-Paper)

Revision ID: d6a1f3c8e512
Revises: d4e8a1b9c205
Create Date: 2026-12-27
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "d6a1f3c8e512"
down_revision: Union[str, Sequence[str], None] = "d4e8a1b9c205"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("research_manuscripts", sa.Column("source_gap_id", sa.String(64), nullable=True))
    op.add_column("research_manuscripts", sa.Column("source_snapshot_id", sa.String(64), nullable=True))
    op.add_column(
        "research_manuscripts",
        sa.Column(
            "generation_state",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.create_index("ix_research_manuscripts_source_gap_id", "research_manuscripts", ["source_gap_id"])


def downgrade() -> None:
    op.drop_index("ix_research_manuscripts_source_gap_id", table_name="research_manuscripts")
    op.drop_column("research_manuscripts", "generation_state")
    op.drop_column("research_manuscripts", "source_snapshot_id")
    op.drop_column("research_manuscripts", "source_gap_id")
