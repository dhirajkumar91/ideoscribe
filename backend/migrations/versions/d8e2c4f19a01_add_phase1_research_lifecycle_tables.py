"""Add Phase 1 research lifecycle tables.

Revision ID: d8e2c4f19a01
Revises: ab72cad46c57
Create Date: 2026-12-16 15:45:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "d8e2c4f19a01"
down_revision: Union[str, Sequence[str], None] = "ab72cad46c57"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "gap_verification_reports",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("gap_id", sa.String(length=200), nullable=False),
        sa.Column("gap_title", sa.String(length=400), nullable=False),
        sa.Column("gap_description", sa.Text(), nullable=False),
        sa.Column(
            "source_gap_report_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("analysis_reports.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("verification_status", sa.String(length=40), nullable=False, server_default="inconclusive"),
        sa.Column(
            "novelty_verdict",
            sa.String(length=60),
            nullable=False,
            server_default="requires_further_verification",
        ),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("supporting_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("contradicting_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("potentially_solved_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("already_solved_papers", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("search_queries_used", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("search_coverage_notes", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("limitations", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_gap_verification_reports_owner_id", "gap_verification_reports", ["owner_id"])
    op.create_index("ix_gap_verification_project_gap", "gap_verification_reports", ["project_id", "gap_id"])
    op.create_index("ix_gap_verification_owner_created", "gap_verification_reports", ["owner_id", "created_at"])

    op.create_table(
        "gap_evidence",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "verification_report_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("gap_verification_reports.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("source_title", sa.String(length=500), nullable=False),
        sa.Column("source_identifier_or_url", sa.String(length=1000), nullable=False),
        sa.Column("publication_date", sa.String(length=40), nullable=True),
        sa.Column("retrieval_date", sa.String(length=64), nullable=False),
        sa.Column("evidence_type", sa.String(length=40), nullable=False),
        sa.Column("classification", sa.String(length=40), nullable=False),
        sa.Column("explanation", sa.Text(), nullable=False),
        sa.Column("confidence", sa.String(length=20), nullable=False, server_default="medium"),
        sa.Column("limitations", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_gap_evidence_owner_id", "gap_evidence", ["owner_id"])
    op.create_index("ix_gap_evidence_report_class", "gap_evidence", ["verification_report_id", "classification"])
    op.create_index("ix_gap_evidence_project", "gap_evidence", ["project_id"])

    op.create_table(
        "research_hypotheses",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("source_gap_id", sa.String(length=200), nullable=False),
        sa.Column(
            "verification_report_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("gap_verification_reports.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("problem_statement", sa.Text(), nullable=False),
        sa.Column("hypothesis_statement", sa.Text(), nullable=False),
        sa.Column("expected_outcome", sa.Text(), nullable=False),
        sa.Column("measurable_variables", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("assumptions", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("validation_criteria", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="proposed"),
        sa.Column("review_notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_research_hypotheses_owner_id", "research_hypotheses", ["owner_id"])
    op.create_index("ix_research_hypotheses_project_gap", "research_hypotheses", ["project_id", "source_gap_id"])
    op.create_index("ix_research_hypotheses_owner_created", "research_hypotheses", ["owner_id", "created_at"])

    op.create_table(
        "solution_designs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column(
            "hypothesis_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_hypotheses.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("model_strategy", sa.String(length=40), nullable=False),
        sa.Column("pretrained_justification", sa.Text(), nullable=False, server_default=""),
        sa.Column("research_problem", sa.Text(), nullable=False),
        sa.Column("proposed_approach", sa.Text(), nullable=False),
        sa.Column("technical_reasoning", sa.Text(), nullable=False),
        sa.Column("expected_advantages", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("limitations", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("implementation_complexity", sa.String(length=20), nullable=False, server_default="medium"),
        sa.Column("dataset_requirements", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("computational_requirements", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("evaluation_metrics", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("relevant_literature", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("unresolved_questions", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="proposed"),
        sa.Column("review_notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "model_strategy != 'pretrained_adaptation' OR length(trim(pretrained_justification)) > 0",
            name="ck_solution_design_pretrained_justification",
        ),
    )
    op.create_index("ix_solution_designs_owner_id", "solution_designs", ["owner_id"])
    op.create_index("ix_solution_designs_hypothesis", "solution_designs", ["hypothesis_id", "created_at"])
    op.create_index("ix_solution_designs_project", "solution_designs", ["project_id"])

    op.create_table(
        "research_methodologies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "project_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("research_projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column(
            "solution_design_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("solution_designs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=300), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("architecture_description", sa.Text(), nullable=False),
        sa.Column("component_descriptions", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("data_preprocessing", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("dataset_split_strategy", sa.Text(), nullable=False),
        sa.Column("baseline_methods", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("proposed_method", sa.Text(), nullable=False),
        sa.Column("training_strategy", sa.Text(), nullable=False),
        sa.Column("hyperparameters", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("evaluation_metrics", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("ablation_studies", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("reproducibility_requirements", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("expected_computational_resources", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("version_history", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("solution_design_id", name="uq_research_methodology_solution_design"),
    )
    op.create_index("ix_research_methodologies_owner_id", "research_methodologies", ["owner_id"])
    op.create_index("ix_research_methodologies_project", "research_methodologies", ["project_id"])


def downgrade() -> None:
    op.drop_index("ix_research_methodologies_project", table_name="research_methodologies")
    op.drop_index("ix_research_methodologies_owner_id", table_name="research_methodologies")
    op.drop_table("research_methodologies")

    op.drop_index("ix_solution_designs_project", table_name="solution_designs")
    op.drop_index("ix_solution_designs_hypothesis", table_name="solution_designs")
    op.drop_index("ix_solution_designs_owner_id", table_name="solution_designs")
    op.drop_table("solution_designs")

    op.drop_index("ix_research_hypotheses_owner_created", table_name="research_hypotheses")
    op.drop_index("ix_research_hypotheses_project_gap", table_name="research_hypotheses")
    op.drop_index("ix_research_hypotheses_owner_id", table_name="research_hypotheses")
    op.drop_table("research_hypotheses")

    op.drop_index("ix_gap_evidence_project", table_name="gap_evidence")
    op.drop_index("ix_gap_evidence_report_class", table_name="gap_evidence")
    op.drop_index("ix_gap_evidence_owner_id", table_name="gap_evidence")
    op.drop_table("gap_evidence")

    op.drop_index("ix_gap_verification_owner_created", table_name="gap_verification_reports")
    op.drop_index("ix_gap_verification_project_gap", table_name="gap_verification_reports")
    op.drop_index("ix_gap_verification_reports_owner_id", table_name="gap_verification_reports")
    op.drop_table("gap_verification_reports")
