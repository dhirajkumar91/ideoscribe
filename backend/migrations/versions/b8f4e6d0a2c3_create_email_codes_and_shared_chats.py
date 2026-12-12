"""create email codes (OTP) and shared chats

Revision ID: b8f4e6d0a2c3
Revises: a7e3d5c9f1b2
Create Date: 2026-12-13
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "b8f4e6d0a2c3"
down_revision: Union[str, Sequence[str], None] = "a7e3d5c9f1b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "email_codes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("purpose", sa.String(32), nullable=False),
        sa.Column("code_hash", sa.String(160), nullable=False),
        sa.Column("payload", postgresql.JSONB, nullable=True),
        sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_email_codes_email_purpose_created",
        "email_codes",
        ["email", "purpose", "created_at"],
    )

    op.create_table(
        "shared_chats",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("token", sa.String(64), nullable=False),
        sa.Column(
            "session_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.String(64), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("entries", postgresql.JSONB, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("token", name="uq_shared_chats_token"),
        sa.UniqueConstraint("session_id", name="uq_shared_chats_session_id"),
    )


def downgrade() -> None:
    op.drop_table("shared_chats")
    op.drop_index("ix_email_codes_email_purpose_created", table_name="email_codes")
    op.drop_table("email_codes")
