"""create document_figures table

Revision ID: d41f7c9b2a10
Revises: f3a8c1d2e4b7
Create Date: 2026-12-12
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from pgvector.sqlalchemy import VECTOR


# revision identifiers, used by Alembic.
revision: str = "d41f7c9b2a10"
down_revision: Union[str, Sequence[str], None] = "f3a8c1d2e4b7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "document_figures",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("figure_index", sa.Integer(), nullable=False),
        sa.Column("figure_number", sa.Integer(), nullable=True),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("bbox", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("image_path", sa.Text(), nullable=True),
        sa.Column("image_width", sa.Integer(), nullable=True),
        sa.Column("image_height", sa.Integer(), nullable=True),
        sa.Column("image_hash", sa.Text(), nullable=True),
        sa.Column("figure_type", sa.Text(), server_default="other", nullable=False),
        sa.Column("caption", sa.Text(), nullable=True),
        sa.Column("referenced_by", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("data_json", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("latex", sa.Text(), nullable=True),
        sa.Column("method", sa.Text(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("status", sa.Text(), server_default="extracted", nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("search_text", sa.Text(), nullable=True),
        sa.Column(
            "search_vector",
            postgresql.TSVECTOR(),
            sa.Computed(
                "to_tsvector('english'::regconfig, coalesce(search_text, ''))",
                persisted=True,
            ),
            nullable=False,
        ),
        sa.Column("embedding", VECTOR(dim=768), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("figure_index > 0", name="ck_document_figures_figure_index"),
        sa.CheckConstraint("page_number > 0", name="ck_document_figures_page_number"),
        sa.ForeignKeyConstraint(["document_id"], ["documents.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "document_id",
            "figure_index",
            name="uq_document_figures_document_index",
        ),
    )

    op.create_index(
        "ix_document_figures_document_id",
        "document_figures",
        ["document_id"],
        unique=False,
    )
    op.create_index(
        "ix_document_figures_embedding_hnsw",
        "document_figures",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )
    op.create_index(
        "ix_document_figures_search_vector",
        "document_figures",
        ["search_vector"],
        unique=False,
        postgresql_using="gin",
    )


def downgrade() -> None:
    op.drop_index("ix_document_figures_search_vector", table_name="document_figures")
    op.drop_index("ix_document_figures_embedding_hnsw", table_name="document_figures")
    op.drop_index("ix_document_figures_document_id", table_name="document_figures")
    op.drop_table("document_figures")
