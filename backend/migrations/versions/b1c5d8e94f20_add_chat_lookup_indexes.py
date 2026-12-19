"""Add composite owner/archived/updated index for fast conversation lookups.

Revision ID: b1c5d8e94f20
Revises: a8d4e9f21c30
Create Date: 2026-12-18 22:55:00.000000
"""

from typing import Sequence, Union

from alembic import op


revision: str = "b1c5d8e94f20"
down_revision: Union[str, Sequence[str], None] = "a8d4e9f21c30"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index(
        "ix_research_conversations_owner_archived_updated",
        "research_conversations",
        ["owner_id", "archived_at", "updated_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_research_conversations_owner_archived_updated",
        table_name="research_conversations",
    )
