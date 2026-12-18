"""Repository contract. Hosts supply concrete persistence implementations."""

from abc import ABC, abstractmethod
from typing import Any


class AnalysisRepository(ABC):
    """Hosts persist results and return the canonical UUID used by retrieval.

    ``save_paper_analysis`` may receive ``metadata.analysis_id=None``. The ID
    it returns becomes the result ID exposed to the caller and must be accepted
    unchanged by ``get_paper_analysis``.
    """

    @abstractmethod
    def save_paper_analysis(self, analysis: dict[str, Any]) -> str: ...

    @abstractmethod
    def get_paper_analysis(self, analysis_id: str) -> dict[str, Any] | None: ...

    @abstractmethod
    def save_gap_analysis(self, analysis: dict[str, Any]) -> str: ...

    @abstractmethod
    def get_gap_analysis(self, analysis_id: str) -> dict[str, Any] | None: ...

    @abstractmethod
    def save_comparison(self, analysis: dict[str, Any]) -> str: ...

    @abstractmethod
    def get_comparison(self, analysis_id: str) -> dict[str, Any] | None: ...

    @abstractmethod
    def list_paper_analyses(self, *, offset: int = 0, limit: int = 50) -> dict[str, Any]: ...

    @abstractmethod
    def analysis_exists(self, analysis_id: str) -> bool: ...

    def find_paper_analysis(self, source_sha256: str, *, model: str | None = None, prompt_version: str | None = None) -> dict[str, Any] | None:
        """Find a prior result for the same source/model/prompt, if supported."""
        return None

    def find_gap_analysis(self, source_analysis_ids: list[str], configuration: dict[str, Any], *, model: str | None = None, prompt_version: str = "research-gap-v2") -> dict[str, Any] | None:
        """Find a valid prior gap result for the same request, if supported."""
        return None

    def find_comparison(self, source_analysis_ids: list[str], *, model: str | None = None, prompt_version: str = "cross-paper-comparison-v1") -> dict[str, Any] | None:
        """Find a prior comparison for the same sources/model, if supported."""
        return None
