"""Repository-backed retrieval and pagination services."""

from typing import Any

from pydantic import ValidationError

from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError, validation_issues
from research_core.repositories.base import AnalysisRepository
from research_core.schemas.comparison import ListPaperAnalysesInput


class AnalysisRetrievalService:
    def __init__(self, repository: AnalysisRepository | None) -> None:
        self.repository = repository

    def _require_repository(self) -> AnalysisRepository:
        if self.repository is None:
            raise AnalysisNotFoundError("No repository is configured; set RESEARCH_REPOSITORY_BACKEND=json to enable persistence")
        return self.repository

    def get_paper_analysis(self, analysis_id: str) -> dict[str, Any]:
        result = self._require_repository().get_paper_analysis(analysis_id)
        if result is None:
            raise AnalysisNotFoundError("No paper analysis was found for that ID")
        if isinstance(result.get("metadata"), dict):
            result["metadata"]["analysis_id"] = analysis_id
        return result

    def get_research_gap_report(self, report_id: str) -> dict[str, Any]:
        result = self._require_repository().get_gap_analysis(report_id)
        if result is None:
            raise AnalysisNotFoundError("No research-gap report was found for that ID")
        if isinstance(result.get("metadata"), dict):
            result["metadata"]["analysis_id"] = report_id
        return result

    def get_comparison_report(self, comparison_id: str) -> dict[str, Any]:
        result = self._require_repository().get_comparison(comparison_id)
        if result is None:
            raise AnalysisNotFoundError("No comparison report was found for that ID")
        if isinstance(result.get("metadata"), dict):
            result["metadata"]["analysis_id"] = comparison_id
        return result

    def list_paper_analyses(self, *, offset: int = 0, limit: int = 50) -> dict[str, Any]:
        try:
            request = ListPaperAnalysesInput.model_validate({"offset": offset, "limit": limit})
        except ValidationError as exc:
            raise ResearchInputValidationError("Paper-analysis pagination is invalid", validation_errors=validation_issues(exc)) from exc
        return self._require_repository().list_paper_analyses(offset=request.offset, limit=request.limit)
