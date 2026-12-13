"""Composable paper analysis and gap-discovery workflow."""

from __future__ import annotations

from dataclasses import dataclass
import logging
import traceback
from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from research_core.exceptions import (
    AnalysisParsingError,
    AnalysisRepositoryError,
    ProviderGenerationError,
    ResearchInputValidationError,
    RepositoryStorageError,
)
from research_core.services.gap_analysis import GapAnalysisService
from research_core.services.paper_analysis import PaperAnalysisService

logger = logging.getLogger(__name__)


@dataclass
class ResearchWorkflowResult:
    status: str
    paper_analysis_id: str | None
    gap_report_id: str | None
    paper_analysis: dict[str, Any] | None
    gap_analysis: dict[str, Any] | None
    error: dict[str, Any] | None = None

    def model_dump(self, *, mode: str = "python") -> dict[str, Any]:
        return {
            "status": self.status,
            "paper_analysis_id": self.paper_analysis_id,
            "gap_report_id": self.gap_report_id,
            "paper_analysis": self.paper_analysis,
            "gap_analysis": self.gap_analysis,
            "error": self.error,
        }


class ResearchWorkflowService:
    """Runs the shared analysis services and preserves partial success."""

    def __init__(self, paper_service: PaperAnalysisService, gap_service: GapAnalysisService):
        self.paper_service = paper_service
        self.gap_service = gap_service

    def analyze_and_discover_gaps(
        self,
        document: str,
        configuration: dict[str, Any] | None = None,
        *,
        model: str | None = None,
        temperature: float = 0.2,
    ) -> ResearchWorkflowResult:
        analysis = self.paper_service.analyze(document, model=model, temperature=temperature)
        analysis_data = analysis.model_dump(mode="json")
        analysis_id = analysis.metadata.analysis_id
        try:
            gap = self.gap_service.analyze(analysis_data, configuration, model=model)
        except Exception as exc:
            correlation_id = getattr(exc, "correlation_id", None) or str(uuid4())
            provider_diagnostics = getattr(exc, "diagnostics", {})
            failure_stage = _failure_stage(exc)
            retry_attempted = bool(getattr(exc, "retry_attempted", False))
            # Keep the complete stack frames while excluding exception values,
            # validation input dumps, provider bodies, and local variables.
            safe_traceback = "".join(traceback.format_list(traceback.extract_tb(exc.__traceback__)))
            logger.error(
                "Gap discovery failed correlation_id=%s stage=%s category=%s "
                "corrective_retry_attempted=%s traceback=\n%s",
                correlation_id,
                failure_stage,
                type(exc).__name__,
                retry_attempted,
                safe_traceback,
            )
            return ResearchWorkflowResult(
                status="partial_success",
                paper_analysis_id=analysis_id,
                gap_report_id=None,
                paper_analysis=analysis_data,
                gap_analysis=None,
                error={
                    "code": "GAP_ANALYSIS_FAILED",
                    "message": "Paper analysis was saved, but gap discovery failed. Retry using the saved analysis.",
                    "correlation_id": correlation_id,
                    "exception_category": type(exc).__name__,
                    "diagnostic_message": _safe_diagnostic(exc, failure_stage),
                    "failure_stage": failure_stage,
                    "corrective_retry_attempted": retry_attempted,
                    "provider_diagnostics": {
                        key: provider_diagnostics[key]
                        for key in (
                            "api_mode",
                            "selected_model",
                            "fallback_model",
                            "failure_category",
                            "failure_message",
                            "http_status",
                            "provider_error_classification",
                            "structured_output",
                            "response_mime_type",
                        )
                        if key in provider_diagnostics
                    },
                },
            )
        gap_data = gap.model_dump(mode="json")
        return ResearchWorkflowResult(
            status="success",
            paper_analysis_id=analysis_id,
            gap_report_id=gap.metadata.analysis_id,
            paper_analysis=analysis_data,
            gap_analysis=gap_data,
        )

    def discover_gaps_for_saved_paper(
        self,
        analysis_id: str,
        repository: Any,
        configuration: dict[str, Any] | None = None,
        *,
        model: str | None = None,
    ) -> dict[str, Any]:
        if repository is None:
            from research_core.exceptions import AnalysisNotFoundError
            raise AnalysisNotFoundError("No repository is configured; saved-paper retrieval is unavailable")
        saved = repository.get_paper_analysis(analysis_id)
        if saved is None:
            from research_core.exceptions import AnalysisNotFoundError
            raise AnalysisNotFoundError("No paper analysis was found for that ID")
        gap = self.gap_service.analyze(saved, configuration, model=model)
        return {
            "paper_analysis_id": analysis_id,
            "gap_report_id": gap.metadata.analysis_id,
            "gap_analysis": gap.model_dump(mode="json"),
        }


def _failure_stage(error: Exception) -> str:
    if isinstance(error, (ResearchInputValidationError, ValidationError)):
        return "validation"
    if isinstance(error, ProviderGenerationError):
        return "provider_generation"
    if isinstance(error, AnalysisParsingError):
        return "schema_validation" if error.validation_errors else "response_parsing"
    if isinstance(error, (AnalysisRepositoryError, RepositoryStorageError)):
        return "persistence"
    return "response_parsing" if isinstance(error, (ValueError, TypeError)) else "provider_generation"


def _safe_diagnostic(error: Exception, stage: str) -> str:
    if stage == "validation":
        return "The research-gap input or configuration failed validation."
    if stage == "provider_generation":
        return "The configured language model could not generate a response. Check provider diagnostics using the correlation ID."
    if stage == "response_parsing":
        return "The provider response could not be parsed as one complete JSON object."
    if stage == "schema_validation":
        return "The provider response did not satisfy the research-gap response schema."
    if stage == "persistence":
        return "The validated research-gap report could not be persisted."
    return "Gap discovery failed. Check server diagnostics using the correlation ID."
