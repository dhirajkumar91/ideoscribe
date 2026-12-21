"""SQLAlchemy models for Phase 1 Research Lifecycle entities.

Binary files (PDFs, datasets, weights, experiment plots) are never stored here;
these tables store metadata, provenance, hypotheses, solution designs, and
versioned experimental methodologies scoped by owner_id and project_id.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy import JSON
from sqlalchemy.orm import Mapped, mapped_column

from database.base import Base

_JSON_VARIANT = JSON().with_variant(JSONB(), "postgresql")


class GapVerificationReport(Base):
    __tablename__ = "gap_verification_reports"
    __table_args__ = (
        Index("ix_gap_verification_project_gap", "project_id", "gap_id"),
        Index("ix_gap_verification_owner_created", "owner_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    gap_id: Mapped[str] = mapped_column(String(200), nullable=False)
    gap_title: Mapped[str] = mapped_column(String(400), nullable=False)
    gap_description: Mapped[str] = mapped_column(Text, nullable=False)
    source_gap_report_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("analysis_reports.id", ondelete="SET NULL"),
        nullable=True,
    )
    research_gap_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    gap_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    verification_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="combined", server_default="combined")
    verification_questions: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    neutral_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    competing_approaches: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    alternative_explanations: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    recommended_revised_statement: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence_explanation: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    outstanding_questions: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    verification_status: Mapped[str] = mapped_column(String(40), nullable=False, default="inconclusive", server_default="inconclusive")
    novelty_verdict: Mapped[str] = mapped_column(
        String(60),
        nullable=False,
        default="requires_further_verification",
        server_default="requires_further_verification",
    )
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    supporting_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    contradicting_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    potentially_solved_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    already_solved_papers: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    search_queries_used: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    search_coverage_notes: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    limitations: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class GapEvidence(Base):
    __tablename__ = "gap_evidence"
    __table_args__ = (
        Index("ix_gap_evidence_report_class", "verification_report_id", "classification"),
        Index("ix_gap_evidence_project", "project_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    verification_report_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("gap_verification_reports.id", ondelete="CASCADE"),
        nullable=False,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_title: Mapped[str] = mapped_column(String(500), nullable=False)
    source_identifier_or_url: Mapped[str] = mapped_column(String(1000), nullable=False)
    publication_date: Mapped[str | None] = mapped_column(String(40), nullable=True)
    retrieval_date: Mapped[str] = mapped_column(String(64), nullable=False)
    evidence_type: Mapped[str] = mapped_column(String(40), nullable=False)
    classification: Mapped[str] = mapped_column(String(40), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[str] = mapped_column(String(20), nullable=False, default="medium", server_default="medium")
    limitations: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class ResearchHypothesis(Base):
    __tablename__ = "research_hypotheses"
    __table_args__ = (
        Index("ix_research_hypotheses_project_gap", "project_id", "source_gap_id"),
        Index("ix_research_hypotheses_owner_created", "owner_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_gap_id: Mapped[str] = mapped_column(String(200), nullable=False)
    research_gap_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    gap_version_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    finalized_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    snapshot_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    development_workspace_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    verification_report_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("gap_verification_reports.id", ondelete="SET NULL"),
        nullable=True,
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    problem_statement: Mapped[str] = mapped_column(Text, nullable=False)
    hypothesis_statement: Mapped[str] = mapped_column(Text, nullable=False)
    expected_outcome: Mapped[str] = mapped_column(Text, nullable=False)
    measurable_variables: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    assumptions: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    validation_criteria: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="proposed", server_default="proposed")
    review_notes: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    version_history: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class SolutionDesign(Base):
    __tablename__ = "solution_designs"
    __table_args__ = (
        Index("ix_solution_designs_hypothesis", "hypothesis_id", "created_at"),
        Index("ix_solution_designs_project", "project_id"),
        CheckConstraint(
            "model_strategy != 'pretrained_adaptation' OR length(trim(pretrained_justification)) > 0",
            name="ck_solution_design_pretrained_justification",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    hypothesis_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_hypotheses.id", ondelete="CASCADE"),
        nullable=False,
    )
    research_gap_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    finalized_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    snapshot_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    development_workspace_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    model_strategy: Mapped[str] = mapped_column(String(40), nullable=False)
    pretrained_justification: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    research_problem: Mapped[str] = mapped_column(Text, nullable=False)
    proposed_approach: Mapped[str] = mapped_column(Text, nullable=False)
    technical_reasoning: Mapped[str] = mapped_column(Text, nullable=False)
    expected_advantages: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    limitations: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    implementation_complexity: Mapped[str] = mapped_column(String(20), nullable=False, default="medium", server_default="medium")
    dataset_requirements: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    computational_requirements: Mapped[dict | list | str] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    evaluation_metrics: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    relevant_literature: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    unresolved_questions: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="proposed", server_default="proposed")
    review_notes: Mapped[str] = mapped_column(Text, nullable=False, default="", server_default="")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    version_history: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )


class ResearchMethodology(Base):
    __tablename__ = "research_methodologies"
    __table_args__ = (
        UniqueConstraint("solution_design_id", name="uq_research_methodology_solution_design"),
        Index("ix_research_methodologies_project", "project_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    project_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("research_projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    solution_design_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("solution_designs.id", ondelete="CASCADE"),
        nullable=False,
    )
    research_gap_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    finalized_snapshot_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    snapshot_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    development_workspace_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    architecture_description: Mapped[str] = mapped_column(Text, nullable=False)
    component_descriptions: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    data_preprocessing: Mapped[list | str] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    dataset_split_strategy: Mapped[str] = mapped_column(Text, nullable=False)
    baseline_methods: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    proposed_method: Mapped[str] = mapped_column(Text, nullable=False)
    training_strategy: Mapped[str] = mapped_column(Text, nullable=False)
    hyperparameters: Mapped[dict] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    evaluation_metrics: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    ablation_studies: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    reproducibility_requirements: Mapped[list | dict] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    expected_computational_resources: Mapped[dict | str] = mapped_column(_JSON_VARIANT, nullable=False, default=dict)
    version_history: Mapped[list] = mapped_column(_JSON_VARIANT, nullable=False, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
