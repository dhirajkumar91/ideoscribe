"""add doi column and index to documents

Revision ID: d4e8a1b9c205
Revises: c5f2d8a17e63
Create Date: 2026-12-28
"""
from typing import Sequence, Union

from alembic import context, op
import sqlalchemy as sa


revision: str = "d4e8a1b9c205"
down_revision: Union[str, Sequence[str], None] = "c5f2d8a17e63"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _column_exists(table_name: str, column_name: str) -> bool:
    if context.is_offline_mode():
        return False
    inspector = sa.inspect(op.get_bind())
    return any(col["name"] == column_name for col in inspector.get_columns(table_name))


def _index_exists(table_name: str, index_name: str) -> bool:
    if context.is_offline_mode():
        return False
    inspector = sa.inspect(op.get_bind())
    return any(idx["name"] == index_name for idx in inspector.get_indexes(table_name))


def upgrade() -> None:
    if not _column_exists("documents", "doi"):
        op.add_column("documents", sa.Column("doi", sa.String(length=255), nullable=True))
    if not _index_exists("documents", "ix_documents_doi"):
        op.create_index("ix_documents_doi", "documents", ["doi"], unique=False)


def downgrade() -> None:
    if context.is_offline_mode() or _index_exists("documents", "ix_documents_doi"):
        op.drop_index("ix_documents_doi", table_name="documents")
    if context.is_offline_mode() or _column_exists("documents", "doi"):
        op.drop_column("documents", "doi")
