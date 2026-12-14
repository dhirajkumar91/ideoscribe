"""Persist conversation scope and allow owner-scoped general chats.

Revision ID: c4f91e7a2b30
Revises: 0a8b4f91c2d3, d41f7c9b2a10
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "c4f91e7a2b30"
down_revision: Union[str, Sequence[str], None] = ("0a8b4f91c2d3", "d41f7c9b2a10")
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("research_conversations", "project_id", nullable=True)
    op.add_column(
        "research_conversations",
        sa.Column("scope", sa.String(length=20), nullable=False, server_default="project"),
    )
    op.add_column(
        "research_conversations",
        sa.Column("selected_paper_ids", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
    )
    op.create_index(
        "ix_research_conversations_owner_updated",
        "research_conversations",
        ["owner_id", "updated_at"],
    )
    op.create_check_constraint(
        "ck_research_conversation_scope_project_consistency",
        "research_conversations",
        "(scope = 'general' AND project_id IS NULL AND selected_paper_ids = '[]'::jsonb) "
        "OR (scope IN ('project', 'selected') AND project_id IS NOT NULL)",
    )


def downgrade() -> None:
    bind = op.get_bind()
    has_non_project_scope = bind.execute(
        sa.text(
            "SELECT 1 FROM research_conversations "
            "WHERE scope <> 'project' OR selected_paper_ids <> '[]'::jsonb LIMIT 1"
        )
    ).first()
    if has_non_project_scope:
        raise RuntimeError(
            "Cannot downgrade while general or selected-paper conversations exist; "
            "this would delete their scope restrictions."
        )
    op.drop_constraint("ck_research_conversation_scope_project_consistency", "research_conversations", type_="check")
    op.drop_index("ix_research_conversations_owner_updated", table_name="research_conversations")
    op.drop_column("research_conversations", "selected_paper_ids")
    op.drop_column("research_conversations", "scope")
    op.alter_column("research_conversations", "project_id", nullable=False)
