"""Single-paper analysis orchestration independent of API and transport."""

import json
from typing import Any

import file_storage
from pydantic import ValidationError

from research_core.adapters.pdf_adapter import PDFAdapter
from research_core.exceptions import AnalysisParsingError, AnalysisRepositoryError, DocumentValidationError, ResearchInputValidationError, validation_issues
from research_core.prompts.paper_analysis import PAPER_ANALYSIS_PROMPT
from research_core.providers.llm.base import LLMProvider
from research_core.schemas.common import AnalysisMetadata, ProviderMetadata
from research_core.schemas.paper_analysis import PaperAnalysisData, PaperAnalysisInput, PaperAnalysisResult
from research_core.utils.json_parser import parse_json_response


class PaperAnalysisService:
    def __init__(self, provider: LLMProvider, pdf_adapter: PDFAdapter | None = None, repository: Any | None = None) -> None:
        self.provider = provider
        self.pdf_adapter = pdf_adapter or PDFAdapter()
        self.repository = repository

    def analyze(self, document: str, *, model: str | None = None, temperature: float = 0.2) -> PaperAnalysisResult:
        try:
            request = PaperAnalysisInput.model_validate({"document": document, "model": model, "temperature": temperature})
        except ValidationError as exc:
            raise ResearchInputValidationError("Paper-analysis input is invalid", validation_errors=validation_issues(exc)) from exc
        # Papers kept in R2 are downloaded for the time of the analysis.
        with file_storage.LocalFiles() as files:
            try:
                path = files.path(request.document, file_storage.WORKSPACE)
            except OSError as exc:
                raise DocumentValidationError(f"The PDF could not be opened: {exc}") from exc
            return self._analyze_file(request, path)

    def _analyze_file(self, request: PaperAnalysisInput, path) -> PaperAnalysisResult:
        validated = self.pdf_adapter.validate(path)
        requested_model = request.model or getattr(self.provider, "model", None)
        identity = json.dumps(
            ["paper_analysis", validated.sha256, requested_model, "paper-analysis-v1"],
            sort_keys=True,
            separators=(",", ":"),
        )
        lock_factory = getattr(self.repository, "generation_lock", None) if self.repository else None
        if callable(lock_factory):
            with lock_factory(identity):
                return self._analyze_validated(request, validated, requested_model)
        return self._analyze_validated(request, validated, requested_model)

    def _analyze_validated(self, request: PaperAnalysisInput, validated, requested_model: str | None) -> PaperAnalysisResult:
        if self.repository:
            find_existing = getattr(self.repository, "find_paper_analysis", None)
            if callable(find_existing):
                existing = find_existing(validated.sha256, model=requested_model, prompt_version="paper-analysis-v1")
                if existing is not None:
                    try:
                        return PaperAnalysisResult.model_validate(existing)
                    except ValidationError as exc:
                        raise AnalysisRepositoryError("A stored paper analysis failed schema validation") from exc
        remote = None
        try:
            with self.pdf_adapter.safe_copy(validated) as safe_path:
                try:
                    remote = self.provider.upload_document(str(safe_path))
                except NotImplementedError:
                    remote = None
                contents: Any = [remote, PAPER_ANALYSIS_PROMPT] if remote is not None else [PAPER_ANALYSIS_PROMPT, safe_path.read_bytes()]
                response = self.provider.generate(contents, model=request.model, temperature=request.temperature, response_mime_type="application/json")
            try:
                raw = parse_json_response(response.text)
                analysis = PaperAnalysisData.model_validate(raw)
            except (AnalysisParsingError, ValidationError, ValueError) as exc:
                raise AnalysisParsingError("Paper analysis response was invalid or incomplete") from exc
            metadata_values: dict[str, Any] = {
                "requested_model": requested_model,
                "provider": ProviderMetadata(provider=response.provider, model=response.model, usage=response.usage)
            }
            if self.repository:
                metadata_values["analysis_id"] = None
            result = PaperAnalysisResult(
                metadata=AnalysisMetadata(**metadata_values),
                document_name=validated.name,
                source_metadata={
                    "source_sha256": validated.sha256,
                    "size_bytes": validated.size_bytes,
                    "requested_model": requested_model,
                    "prompt_version": "paper-analysis-v1",
                },
                analysis=analysis,
            )
            if self.repository:
                # The repository owns the canonical persistent key. Do not
                # generate a separate UUID that could disagree with retrieval.
                canonical_id = self.repository.save_paper_analysis(result.model_dump(mode="json"))
                if canonical_id is None or not str(canonical_id).strip():
                    raise AnalysisRepositoryError("Repository did not return a paper-analysis identifier")
                result.metadata.analysis_id = str(canonical_id)
                persisted = self.repository.get_paper_analysis(result.metadata.analysis_id)
                if persisted is not None:
                    try:
                        result = PaperAnalysisResult.model_validate(persisted)
                    except ValidationError as exc:
                        raise AnalysisRepositoryError("The canonical stored paper analysis failed schema validation") from exc
                    result.metadata.analysis_id = str(canonical_id)
            return result
        finally:
            if remote is not None:
                try:
                    self.provider.delete_document(remote)
                except NotImplementedError:
                    pass
