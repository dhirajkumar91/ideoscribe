"""add used_by to ai_usage (daily AI limit per person)

Revision ID: c5f2d8a17e63
Revises: b7d1e4c60a25
Create Date: 2026-12-23
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c5f2d8a17e63"
down_revision: Union[str, Sequence[str], None] = "b7d1e4c60a25"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ai_usage", sa.Column("used_by", sa.String(80), nullable=True))
    op.create_index("ix_ai_usage_used_by_created_at", "ai_usage", ["used_by", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_ai_usage_used_by_created_at", table_name="ai_usage")
    op.drop_column("ai_usage", "used_by")
