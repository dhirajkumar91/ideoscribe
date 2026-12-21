"""Add Stage 1-3 AI Research Co-pilot tables and hypothesis/solution version history.

Revision ID: e2a4c7b91f30
Revises: d9f3b2a81e10
Create Date: 2026-12-21 22:50:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "e2a4c7b91f30"
down_revision: Union[str, Sequence[str], None] = "d9f3b2a81e10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    json_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")

    # Add version + version_history to research_hypotheses and solution_designs
    op.add_column(
        "research_hypotheses",
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column(
        "research_hypotheses",
        sa.Column("version_history", json_type, nullable=False, server_default=sa.text("'[]'")),
    )
    op.add_column(
        "solution_designs",
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column(
        "solution_designs",
        sa.Column("version_history", json_type, nullable=False, server_default=sa.text("'[]'")),
    )

    op.create_table(
        "candidate_conversations",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.Uuid(), sa.ForeignKey("research_projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "development_workspace_id",
            sa.Uuid(),
            sa.ForeignKey("gap_development_workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("research_gap_id", sa.Uuid(), nullable=False),
        sa.Column("finalized_snapshot_id", sa.Uuid(), nullable=False),
        sa.Column("snapshot_digest", sa.String(length=64), nullable=False),
        sa.Column("artifact_type", sa.String(length=40), nullable=False),
        sa.Column("artifact_id", sa.Uuid(), nullable=False),
        sa.Column("artifact_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("title", sa.String(length=300), nullable=False, server_default="Co-pilot Discussion"),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_cand_conv_owner_id", "candidate_conversations", ["owner_id"])
    op.create_index("ix_cand_conv_artifact_id", "candidate_conversations", ["artifact_id"])
    op.create_index(
        "ix_cand_conv_owner_ws_artifact",
        "candidate_conversations",
        ["owner_id", "development_workspace_id", "artifact_type", "artifact_id", "status"],
    )
    op.create_index("ix_cand_conv_project_updated", "candidate_conversations", ["project_id", "updated_at"])

    op.create_table(
        "candidate_conversation_messages",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "conversation_id",
            sa.Uuid(),
            sa.ForeignKey("candidate_conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("content", sa.Text(), nullable=False, server_default=""),
        sa.Column("intent", sa.String(length=40), nullable=False, server_default="direct_discussion"),
        sa.Column("action_key", sa.String(length=80), nullable=True),
        sa.Column("artifact_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("search_queries", json_type, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("citations", json_type, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("revision_proposal_id", sa.Uuid(), nullable=True),
        sa.Column("telemetry", json_type, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_cand_msg_conv_created", "candidate_conversation_messages", ["conversation_id", "created_at"])
    op.create_index("ix_cand_msg_owner", "candidate_conversation_messages", ["owner_id", "created_at"])

    op.create_table(
        "candidate_revision_proposals",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.Uuid(), sa.ForeignKey("research_projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "development_workspace_id",
            sa.Uuid(),
            sa.ForeignKey("gap_development_workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "conversation_id",
            sa.Uuid(),
            sa.ForeignKey("candidate_conversations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("artifact_type", sa.String(length=40), nullable=False),
        sa.Column("artifact_id", sa.Uuid(), nullable=False),
        sa.Column("parent_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("parent_snapshot", json_type, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("proposed_content", json_type, nullable=False, server_default=sa.text("'{}'")),
        sa.Column("changed_fields", json_type, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("diff_items", json_type, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("explanation", sa.Text(), nullable=False, server_default=""),
        sa.Column("evidence_references", json_type, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("ai_model", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="proposed"),
        sa.Column("reviewer_notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("accepted_version", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_cand_rev_owner_id", "candidate_revision_proposals", ["owner_id"])
    op.create_index("ix_cand_rev_artifact_id", "candidate_revision_proposals", ["artifact_id"])
    op.create_index(
        "ix_cand_rev_artifact_status",
        "candidate_revision_proposals",
        ["artifact_type", "artifact_id", "status", "created_at"],
    )
    op.create_index("ix_cand_rev_ws_owner", "candidate_revision_proposals", ["owner_id", "development_workspace_id"])

    op.create_table(
        "candidate_evidence_references",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("project_id", sa.Uuid(), sa.ForeignKey("research_projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "development_workspace_id",
            sa.Uuid(),
            sa.ForeignKey("gap_development_workspaces.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "conversation_id",
            sa.Uuid(),
            sa.ForeignKey("candidate_conversations.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "message_id",
            sa.Uuid(),
            sa.ForeignKey("candidate_conversation_messages.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "revision_proposal_id",
            sa.Uuid(),
            sa.ForeignKey("candidate_revision_proposals.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("artifact_type", sa.String(length=40), nullable=False),
        sa.Column("artifact_id", sa.Uuid(), nullable=False),
        sa.Column("source_title", sa.String(length=500), nullable=False),
        sa.Column("authors", json_type, nullable=False, server_default=sa.text("'[]'")),
        sa.Column("publication_year", sa.String(length=20), nullable=True),
        sa.Column("publisher_or_repo", sa.String(length=250), nullable=False, server_default=""),
        sa.Column("url", sa.String(length=1000), nullable=False, server_default=""),
        sa.Column("doi", sa.String(length=200), nullable=True),
        sa.Column("retrieved_date", sa.String(length=64), nullable=False),
        sa.Column("extracted_passage", sa.Text(), nullable=False, server_default=""),
        sa.Column("evidence_type", sa.String(length=40), nullable=False, server_default="indirect_evidence"),
        sa.Column("stance", sa.String(length=30), nullable=False, server_default="neutral"),
        sa.Column("source_provider", sa.String(length=64), nullable=False, server_default="web_search"),
        sa.Column("is_peer_reviewed", sa.Boolean(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_cand_ev_owner_id", "candidate_evidence_references", ["owner_id"])
    op.create_index("ix_cand_ev_artifact_id", "candidate_evidence_references", ["artifact_id"])
    op.create_index(
        "ix_cand_ev_conv_artifact",
        "candidate_evidence_references",
        ["conversation_id", "artifact_id"],
    )
    op.create_index("ix_cand_ev_rev", "candidate_evidence_references", ["revision_proposal_id"])


def downgrade() -> None:
    op.drop_table("candidate_evidence_references")
    op.drop_table("candidate_revision_proposals")
    op.drop_table("candidate_conversation_messages")
    op.drop_table("candidate_conversations")
    op.drop_column("solution_designs", "version_history")
    op.drop_column("solution_designs", "version")
    op.drop_column("research_hypotheses", "version_history")
    op.drop_column("research_hypotheses", "version")
