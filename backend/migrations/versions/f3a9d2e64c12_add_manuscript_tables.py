"""Add Phase 9 research manuscript, version, section, claim, citation, artifact, and export tables.

Revision ID: f3a9d2e64c12
Revises: e9f2c4a17b08
Create Date: 2026-12-16 22:20:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "f3a9d2e64c12"
down_revision: Union[str, Sequence[str], None] = "e9f2c4a17b08"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    json_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")

    op.create_table(
        "research_manuscripts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("title", sa.String(length=400), nullable=False),
        sa.Column("abstract", sa.Text(), server_default="", nullable=False),
        sa.Column("research_area", sa.String(length=120), server_default="general", nullable=False),
        sa.Column("manuscript_type", sa.String(length=40), server_default="research_article", nullable=False),
        sa.Column("target_venue", sa.String(length=200), server_default="", nullable=False),
        sa.Column("citation_style", sa.String(length=20), server_default="IEEE", nullable=False),
        sa.Column("language", sa.String(length=40), server_default="en", nullable=False),
        sa.Column("status", sa.String(length=30), server_default="draft", nullable=False),
        sa.Column("current_version_id", sa.Uuid(), nullable=True),
        sa.Column("evidence_snapshot_digest", sa.String(length=64), server_default="", nullable=False),
        sa.Column("evidence_snapshot", json_type, nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_research_manuscripts_owner_id", "research_manuscripts", ["owner_id"])
    op.create_index("ix_research_manuscripts_owner_project", "research_manuscripts", ["owner_id", "project_id"])
    op.create_index("ix_research_manuscripts_project_updated", "research_manuscripts", ["project_id", "updated_at"])

    op.create_table(
        "manuscript_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("manuscript_id", sa.Uuid(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=400), nullable=False),
        sa.Column("status_at_snapshot", sa.String(length=30), server_default="draft", nullable=False),
        sa.Column("structured_content", json_type, nullable=False),
        sa.Column("source_snapshot", json_type, nullable=False),
        sa.Column("generation_metadata", json_type, nullable=False),
        sa.Column("content_checksum", sa.String(length=64), nullable=False),
        sa.Column("change_summary", sa.Text(), server_default="", nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["manuscript_id"], ["research_manuscripts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("manuscript_id", "version_number", name="uq_manuscript_version_number"),
    )
    op.create_index("ix_manuscript_versions_owner_id", "manuscript_versions", ["owner_id"])
    op.create_index("ix_manuscript_versions_manuscript_created", "manuscript_versions", ["manuscript_id", "created_at"])

    op.create_table(
        "manuscript_sections",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("manuscript_id", sa.Uuid(), nullable=False),
        sa.Column("section_type", sa.String(length=60), nullable=False),
        sa.Column("heading", sa.String(length=300), nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default="0", nullable=False),
        sa.Column("content", sa.Text(), server_default="", nullable=False),
        sa.Column("status", sa.String(length=30), server_default="pending", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("ai_generated", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("pending_suggestion", sa.Text(), nullable=True),
        sa.Column("suggestion_metadata", json_type, nullable=False),
        sa.Column("evidence_references", json_type, nullable=False),
        sa.Column("citation_references", json_type, nullable=False),
        sa.Column("reviewer_comments", json_type, nullable=False),
        sa.Column("revision_history", json_type, nullable=False),
        sa.Column("generation_metadata", json_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["manuscript_id"], ["research_manuscripts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_manuscript_sections_owner_id", "manuscript_sections", ["owner_id"])
    op.create_index("ix_manuscript_sections_manuscript_order", "manuscript_sections", ["manuscript_id", "sort_order"])

    op.create_table(
        "manuscript_claims",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("manuscript_id", sa.Uuid(), nullable=False),
        sa.Column("section_id", sa.Uuid(), nullable=False),
        sa.Column("claim_text", sa.Text(), nullable=False),
        sa.Column("claim_type", sa.String(length=40), nullable=False),
        sa.Column("evidence_references", json_type, nullable=False),
        sa.Column("validation_status", sa.String(length=40), server_default="pending_validation", nullable=False),
        sa.Column("confidence_or_support_level", sa.String(length=40), server_default="unverified", nullable=False),
        sa.Column("explanation", sa.Text(), server_default="", nullable=False),
        sa.Column("issues", json_type, nullable=False),
        sa.Column("reviewer_status", sa.String(length=40), server_default="pending", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["manuscript_id"], ["research_manuscripts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["section_id"], ["manuscript_sections.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_manuscript_claims_owner_id", "manuscript_claims", ["owner_id"])
    op.create_index("ix_manuscript_claims_manuscript_section", "manuscript_claims", ["manuscript_id", "section_id"])

    op.create_table(
        "manuscript_citations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("manuscript_id", sa.Uuid(), nullable=False),
        sa.Column("paper_id", sa.String(length=255), nullable=True),
        sa.Column("citation_key", sa.String(length=120), nullable=False),
        sa.Column("citation_style", sa.String(length=20), server_default="IEEE", nullable=False),
        sa.Column("bibliographic_metadata", json_type, nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("doi", sa.String(length=255), nullable=True),
        sa.Column("verification_status", sa.String(length=40), server_default="metadata_exists", nullable=False),
        sa.Column("formatted_reference", sa.Text(), server_default="", nullable=False),
        sa.Column("reference_number", sa.Integer(), nullable=True),
        sa.Column("missing_fields", json_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["manuscript_id"], ["research_manuscripts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("manuscript_id", "citation_key", name="uq_manuscript_citation_key"),
    )
    op.create_index("ix_manuscript_citations_owner_id", "manuscript_citations", ["owner_id"])
    op.create_index("ix_manuscript_citations_manuscript", "manuscript_citations", ["manuscript_id"])

    op.create_table(
        "manuscript_artifacts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("manuscript_id", sa.Uuid(), nullable=False),
        sa.Column("artifact_kind", sa.String(length=20), nullable=False),
        sa.Column("artifact_type", sa.String(length=80), nullable=False),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("caption", sa.Text(), server_default="", nullable=False),
        sa.Column("illustrative", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("source_artifact_ids", json_type, nullable=False),
        sa.Column("structured_payload", json_type, nullable=False),
        sa.Column("rendered_markdown", sa.Text(), server_default="", nullable=False),
        sa.Column("rendered_latex", sa.Text(), server_default="", nullable=False),
        sa.Column("storage_uri", sa.String(length=1000), server_default="", nullable=False),
        sa.Column("checksum", sa.String(length=64), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["manuscript_id"], ["research_manuscripts.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_manuscript_artifacts_owner_id", "manuscript_artifacts", ["owner_id"])
    op.create_index("ix_manuscript_artifacts_manuscript_kind", "manuscript_artifacts", ["manuscript_id", "artifact_kind"])

    op.create_table(
        "manuscript_exports",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("manuscript_id", sa.Uuid(), nullable=False),
        sa.Column("manuscript_version_id", sa.Uuid(), nullable=False),
        sa.Column("export_format", sa.String(length=20), nullable=False),
        sa.Column("target_venue", sa.String(length=200), server_default="", nullable=False),
        sa.Column("storage_reference", sa.String(length=1000), server_default="", nullable=False),
        sa.Column("filename", sa.String(length=255), server_default="", nullable=False),
        sa.Column("size_bytes", sa.Integer(), server_default="0", nullable=False),
        sa.Column("checksum", sa.String(length=64), server_default="", nullable=False),
        sa.Column("export_status", sa.String(length=30), server_default="completed", nullable=False),
        sa.Column("error_message", sa.Text(), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["manuscript_id"], ["research_manuscripts.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["manuscript_version_id"], ["manuscript_versions.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_manuscript_exports_owner_id", "manuscript_exports", ["owner_id"])
    op.create_index("ix_manuscript_exports_manuscript_created", "manuscript_exports", ["manuscript_id", "created_at"])


def downgrade() -> None:
    op.drop_table("manuscript_exports")
    op.drop_table("manuscript_artifacts")
    op.drop_table("manuscript_citations")
    op.drop_table("manuscript_claims")
    op.drop_table("manuscript_sections")
    op.drop_table("manuscript_versions")
    op.drop_table("research_manuscripts")
