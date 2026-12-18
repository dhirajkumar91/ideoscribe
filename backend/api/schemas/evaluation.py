"""API request schemas for Phase 8 Evaluation, Statistical Analysis & Optimization endpoints."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from research_core.services.evaluation.schemas import (
    AblationStudyCreateInput,
    ErrorAnalysisInput,
    EvaluationCompareInput,
    EvaluationCreateInput,
    OptimizationApprovalInput,
    OptimizationProposalCreateInput,
    OptimizationStudyCreateInput,
    ProposalDecisionInput,
    RobustnessEvaluationInput,
    StatisticalAnalysisInput,
)


class ExportReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: Literal["json", "markdown", "html"] = "json"


class ProposalApprovalRequest(ProposalDecisionInput):
    notes: str = Field(default="", max_length=2000)


__all__ = [
    "AblationStudyCreateInput",
    "ErrorAnalysisInput",
    "EvaluationCompareInput",
    "EvaluationCreateInput",
    "ExportReportRequest",
    "OptimizationApprovalInput",
    "OptimizationProposalCreateInput",
    "OptimizationStudyCreateInput",
    "ProposalApprovalRequest",
    "ProposalDecisionInput",
    "RobustnessEvaluationInput",
    "StatisticalAnalysisInput",
]
