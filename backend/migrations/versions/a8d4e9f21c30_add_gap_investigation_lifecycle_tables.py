"""Add interactive research gap lifecycle, versioning, sessions, proposals, and snapshots.

Revision ID: a8d4e9f21c30
Revises: f3a9d2e64c12
Create Date: 2026-12-18 00:40:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "a8d4e9f21c30"
down_revision: Union[str, Sequence[str], None] = "f3a9d2e64c12"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    json_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")

    op.create_table(
        "research_gaps",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("external_gap_key", sa.String(length=200), nullable=False),
        sa.Column("source_gap_report_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.String(length=400), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("research_question", sa.Text(), server_default="", nullable=False),
        sa.Column("primary_dimension", sa.String(length=100), server_default="general", nullable=False),
        sa.Column("gap_origin", sa.String(length=80), server_default="discovered", nullable=False),
        sa.Column("confidence", sa.String(length=20), server_default="medium", nullable=False),
        sa.Column("why_it_matters", sa.Text(), server_default="", nullable=False),
        sa.Column("originating_papers", json_type, nullable=False),
        sa.Column("source_paper_ids", json_type, nullable=False),
        sa.Column("evidence_summary", json_type, nullable=False),
        sa.Column("known_limitations", json_type, nullable=False),
        sa.Column("unresolved_assumptions", json_type, nullable=False),
        sa.Column("status", sa.String(length=40), server_default="identified", nullable=False),
        sa.Column("previous_status", sa.String(length=40), nullable=True),
        sa.Column("current_version_id", sa.Uuid(), nullable=True),
        sa.Column("current_version_number", sa.Integer(), server_default="1", nullable=False),
        sa.Column("latest_verification_report_id", sa.Uuid(), nullable=True),
        sa.Column("last_verification_status", sa.String(length=40), server_default="unverified", nullable=False),
        sa.Column("supporting_evidence_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("contradicting_evidence_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("finalized_snapshot_id", sa.Uuid(), nullable=True),
        sa.Column("finalized_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finalized_by", sa.String(length=64), nullable=True),
        sa.Column("decision_reason", sa.Text(), server_default="", nullable=False),
        sa.Column("is_discarded", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("discarded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("discarded_by", sa.String(length=64), nullable=True),
        sa.Column("discard_reason", sa.Text(), server_default="", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('identified', 'selected', 'under_investigation', "
            "'verification_in_progress', 'verification_completed', 'refinement_pending', "
            "'finalized', 'deferred', 'rejected', 'discarded')",
            name="ck_research_gaps_valid_status",
        ),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_gap_report_id"], ["analysis_reports.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_research_gaps_owner_id", "research_gaps", ["owner_id"])
    op.create_index("ix_research_gaps_external_gap_key", "research_gaps", ["external_gap_key"])
    op.create_index("ix_research_gaps_project_status", "research_gaps", ["project_id", "status"])
    op.create_index("ix_research_gaps_owner_project", "research_gaps", ["owner_id", "project_id"])
    op.create_index("ix_research_gaps_project_updated", "research_gaps", ["project_id", "updated_at"])

    op.create_table(
        "research_gap_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("research_gap_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=400), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("research_question", sa.Text(), server_default="", nullable=False),
        sa.Column("primary_dimension", sa.String(length=100), server_default="general", nullable=False),
        sa.Column("originating_papers", json_type, nullable=False),
        sa.Column("known_limitations", json_type, nullable=False),
        sa.Column("unresolved_assumptions", json_type, nullable=False),
        sa.Column("change_type", sa.String(length=40), server_default="initial_discovery", nullable=False),
        sa.Column("change_reason", sa.Text(), server_default="", nullable=False),
        sa.Column("changed_by", sa.String(length=64), nullable=False),
        sa.Column("verification_report_id", sa.Uuid(), nullable=True),
        sa.Column("is_finalized_snapshot", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["research_gap_id"], ["research_gaps.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("research_gap_id", "version_number", name="uq_research_gap_version_number"),
    )
    op.create_index("ix_research_gap_versions_owner_id", "research_gap_versions", ["owner_id"])
    op.create_index("ix_research_gap_versions_gap_created", "research_gap_versions", ["research_gap_id", "created_at"])

    op.create_table(
        "gap_finalized_snapshots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("research_gap_id", sa.Uuid(), nullable=False),
        sa.Column("gap_version_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=400), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("research_question", sa.Text(), server_default="", nullable=False),
        sa.Column("primary_dimension", sa.String(length=100), server_default="general", nullable=False),
        sa.Column("originating_papers", json_type, nullable=False),
        sa.Column("supporting_evidence", json_type, nullable=False),
        sa.Column("contradicting_evidence", json_type, nullable=False),
        sa.Column("verification_report_ids", json_type, nullable=False),
        sa.Column("known_limitations", json_type, nullable=False),
        sa.Column("unresolved_assumptions", json_type, nullable=False),
        sa.Column("final_notes", sa.Text(), server_default="", nullable=False),
        sa.Column("approved_by", sa.String(length=64), nullable=False),
        sa.Column("content_checksum", sa.String(length=64), nullable=False),
        sa.Column("immutable_locked", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["gap_version_id"], ["research_gap_versions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["research_gap_id"], ["research_gaps.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_gap_finalized_snapshots_owner_id", "gap_finalized_snapshots", ["owner_id"])
    op.create_index("ix_gap_finalized_snapshots_gap", "gap_finalized_snapshots", ["research_gap_id", "approved_at"])
    op.create_index("ix_gap_finalized_snapshots_project", "gap_finalized_snapshots", ["project_id"])

    op.create_table(
        "gap_relationships",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("source_gap_id", sa.Uuid(), nullable=False),
        sa.Column("target_gap_id", sa.Uuid(), nullable=False),
        sa.Column("relationship_type", sa.String(length=40), nullable=False),
        sa.Column("rationale", sa.Text(), server_default="", nullable=False),
        sa.Column("created_by", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_gap_id"], ["research_gaps.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["target_gap_id"], ["research_gaps.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("source_gap_id", "target_gap_id", "relationship_type", name="uq_gap_relationship_edge"),
    )
    op.create_index("ix_gap_relationships_owner_id", "gap_relationships", ["owner_id"])
    op.create_index("ix_gap_relationships_source", "gap_relationships", ["source_gap_id"])
    op.create_index("ix_gap_relationships_target", "gap_relationships", ["target_gap_id"])

    op.create_table(
        "gap_decisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("research_gap_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("gap_version_id", sa.Uuid(), nullable=True),
        sa.Column("decision_type", sa.String(length=40), nullable=False),
        sa.Column("from_status", sa.String(length=40), nullable=False),
        sa.Column("to_status", sa.String(length=40), nullable=False),
        sa.Column("reason", sa.Text(), server_default="", nullable=False),
        sa.Column("notes", sa.Text(), server_default="", nullable=False),
        sa.Column("decided_by", sa.String(length=64), nullable=False),
        sa.Column("metadata_json", json_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["research_gap_id"], ["research_gaps.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_gap_decisions_owner_id", "gap_decisions", ["owner_id"])
    op.create_index("ix_gap_decisions_gap_created", "gap_decisions", ["research_gap_id", "created_at"])
    op.create_index("ix_gap_decisions_project", "gap_decisions", ["project_id"])

    op.create_table(
        "gap_proposals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("research_gap_id", sa.Uuid(), nullable=True),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=True),
        sa.Column("proposal_type", sa.String(length=30), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="pending", nullable=False),
        sa.Column("proposal_payload", json_type, nullable=False),
        sa.Column("rationale", sa.Text(), server_default="", nullable=False),
        sa.Column("proposed_by", sa.String(length=64), server_default="assistant", nullable=False),
        sa.Column("resolved_by", sa.String(length=64), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["conversation_id"], ["research_conversations.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["research_gap_id"], ["research_gaps.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_gap_proposals_owner_id", "gap_proposals", ["owner_id"])
    op.create_index("ix_gap_proposals_project_status", "gap_proposals", ["project_id", "status"])
    op.create_index("ix_gap_proposals_gap", "gap_proposals", ["research_gap_id", "created_at"])

    op.create_table(
        "gap_investigation_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("research_gap_id", sa.Uuid(), nullable=False),
        sa.Column("project_id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("conversation_id", sa.Uuid(), nullable=False),
        sa.Column("active_gap_version_id", sa.Uuid(), nullable=True),
        sa.Column("status", sa.String(length=30), server_default="active", nullable=False),
        sa.Column("is_primary", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("context_snapshot", json_type, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("last_activity_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["active_gap_version_id"], ["research_gap_versions.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["conversation_id"], ["research_conversations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["research_projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["research_gap_id"], ["research_gaps.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("conversation_id", name="uq_gap_investigation_conversation"),
    )
    op.create_index("ix_gap_investigation_sessions_owner_id", "gap_investigation_sessions", ["owner_id"])
    op.create_index("ix_gap_investigation_gap_updated", "gap_investigation_sessions", ["research_gap_id", "last_activity_at"])
    op.create_index("ix_gap_investigation_project", "gap_investigation_sessions", ["project_id"])

    # Extend existing tables gently without breaking existing rows.
    op.add_column("research_conversations", sa.Column("research_gap_id", sa.Uuid(), nullable=True))
    op.add_column("research_conversations", sa.Column("gap_version_id", sa.Uuid(), nullable=True))
    op.create_index("ix_research_conversations_research_gap_id", "research_conversations", ["research_gap_id"])

    op.add_column("gap_verification_reports", sa.Column("research_gap_id", sa.Uuid(), nullable=True))
    op.add_column("gap_verification_reports", sa.Column("gap_version_id", sa.Uuid(), nullable=True))
    op.add_column(
        "gap_verification_reports",
        sa.Column("verification_mode", sa.String(length=20), server_default="combined", nullable=False),
    )
    op.add_column(
        "gap_verification_reports",
        sa.Column("verification_questions", json_type, server_default=sa.text("'[]'"), nullable=False),
    )
    op.add_column(
        "gap_verification_reports",
        sa.Column("neutral_count", sa.Integer(), server_default="0", nullable=False),
    )
    op.add_column(
        "gap_verification_reports",
        sa.Column("competing_approaches", json_type, server_default=sa.text("'[]'"), nullable=False),
    )
    op.add_column(
        "gap_verification_reports",
        sa.Column("alternative_explanations", json_type, server_default=sa.text("'[]'"), nullable=False),
    )
    op.add_column(
        "gap_verification_reports",
        sa.Column("recommended_revised_statement", sa.Text(), nullable=True),
    )
    op.add_column(
        "gap_verification_reports",
        sa.Column("confidence_explanation", sa.Text(), server_default="", nullable=False),
    )
    op.add_column(
        "gap_verification_reports",
        sa.Column("outstanding_questions", json_type, server_default=sa.text("'[]'"), nullable=False),
    )
    op.create_index("ix_gap_verification_reports_research_gap_id", "gap_verification_reports", ["research_gap_id"])

    op.add_column("research_hypotheses", sa.Column("research_gap_id", sa.Uuid(), nullable=True))
    op.add_column("research_hypotheses", sa.Column("gap_version_id", sa.Uuid(), nullable=True))
    op.add_column("research_hypotheses", sa.Column("finalized_snapshot_id", sa.Uuid(), nullable=True))
    op.create_index("ix_research_hypotheses_research_gap_id", "research_hypotheses", ["research_gap_id"])


def downgrade() -> None:
    op.drop_index("ix_research_hypotheses_research_gap_id", table_name="research_hypotheses")
    op.drop_column("research_hypotheses", "finalized_snapshot_id")
    op.drop_column("research_hypotheses", "gap_version_id")
    op.drop_column("research_hypotheses", "research_gap_id")

    op.drop_index("ix_gap_verification_reports_research_gap_id", table_name="gap_verification_reports")
    op.drop_column("gap_verification_reports", "outstanding_questions")
    op.drop_column("gap_verification_reports", "confidence_explanation")
    op.drop_column("gap_verification_reports", "recommended_revised_statement")
    op.drop_column("gap_verification_reports", "alternative_explanations")
    op.drop_column("gap_verification_reports", "competing_approaches")
    op.drop_column("gap_verification_reports", "neutral_count")
    op.drop_column("gap_verification_reports", "verification_questions")
    op.drop_column("gap_verification_reports", "verification_mode")
    op.drop_column("gap_verification_reports", "gap_version_id")
    op.drop_column("gap_verification_reports", "research_gap_id")

    op.drop_index("ix_research_conversations_research_gap_id", table_name="research_conversations")
    op.drop_column("research_conversations", "gap_version_id")
    op.drop_column("research_conversations", "research_gap_id")

    op.drop_table("gap_investigation_sessions")
    op.drop_table("gap_proposals")
    op.drop_table("gap_decisions")
    op.drop_table("gap_relationships")
    op.drop_table("gap_finalized_snapshots")
    op.drop_table("research_gap_versions")
    op.drop_table("research_gaps")
