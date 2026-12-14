"""create durable quick tools analysis reports

Revision ID: c973120ea241
Revises: b71c4a9d2f60
Create Date: 2026-12-08
"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "c973120ea241"
down_revision: Union[str, Sequence[str], None] = "b71c4a9d2f60"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Offline SQL generation cannot inspect a MockConnection. The offline
    # migration script starts at base, so the table is known to be absent.
    if context.is_offline_mode() or not sa.inspect(op.get_bind()).has_table("analysis_reports"):
        op.create_table(
            "analysis_reports",
            sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
            sa.Column("analysis_type", sa.String(40), nullable=False),
            sa.Column("cache_key", sa.String(64), nullable=False, unique=True),
            sa.Column("source_hashes", postgresql.JSONB, nullable=False),
            sa.Column("configuration", postgresql.JSONB, nullable=False),
            sa.Column("model", sa.String(200), nullable=False),
            sa.Column("prompt_version", sa.String(100), nullable=False),
            sa.Column("status", sa.String(20), nullable=False),
            sa.Column("report", postgresql.JSONB, nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        )
        op.create_index("ix_analysis_reports_analysis_type", "analysis_reports", ["analysis_type"])


def downgrade() -> None:
    op.drop_index("ix_analysis_reports_analysis_type", table_name="analysis_reports")
    op.drop_table("analysis_reports")
