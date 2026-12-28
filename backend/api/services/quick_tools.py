"""Quick Tools HTTP adapter over the shared research-core services."""

import hashlib
import logging
import tempfile
from uuid import uuid4
from pathlib import Path

from fastapi import HTTPException

from api.services.research_repository import create_research_repository
from research_core.adapters.pdf_adapter import PDFAdapter
from research_core.config import PlatformSettings
from research_core.exceptions import ResearchCoreError
from research_core.providers.llm.gemini import create_research_provider
from research_core.providers.llm.routed_provider import get_routed_llm_provider
from research_core.schemas.research_gap import ResearchGapConfig
from research_core.services.comparison import ComparisonService
from research_core.services.gap_analysis import GapAnalysisService
from research_core.services.paper_analysis import PaperAnalysisService
from research_core.services.research_workflow import ResearchWorkflowService

MAX_PDF_BYTES = 50 * 1024 * 1024
MAX_PAPERS = 20
logger = logging.getLogger(__name__)


def _prepare_paper(filename, content):
    filename = Path(str(filename or "").replace("\\", "/")).name
    if Path(filename).suffix.lower() != ".pdf":
        raise HTTPException(status_code=415, detail="Only PDF files are supported.")
    if not content:
        raise HTTPException(status_code=422, detail=f"{filename} is empty.")
    if len(content) > MAX_PDF_BYTES:
        raise HTTPException(status_code=413, detail=f"{filename} exceeds the 50 MB limit.")
    if b"%PDF-" not in content[:1024]:
        raise HTTPException(status_code=415, detail=f"{filename} does not appear to be a valid PDF.")
    return filename, content, hashlib.sha256(content).hexdigest()


def _prepare_collection(files, minimum_count):
    if len(files) < minimum_count:
        raise HTTPException(status_code=422, detail=f"Upload at least {minimum_count} PDF file(s).")
    if len(files) > MAX_PAPERS:
        raise HTTPException(status_code=422, detail=f"Upload no more than {MAX_PAPERS} PDF files.")
    papers = [_prepare_paper(name, content) for name, content in files]
    if minimum_count > 1 and len({paper[2] for paper in papers}) < 2:
        raise HTTPException(status_code=422, detail="Cross-paper analysis requires at least two different PDFs.")
    return papers


def _services(*, model_override: str | None = None):
    settings = PlatformSettings.from_env()
    if model_override:
        paper_provider = create_research_provider(model_override=model_override, requires_tool_calling=True)
        gap_provider = paper_provider
        comparison_provider = paper_provider
    else:
        paper_provider = get_routed_llm_provider(
            role="paper_analyst",
            requires_structured_output=True,
            requires_tool_calling=False,
            max_output_tokens=4096,
        )
        gap_provider = get_routed_llm_provider(
            role="gap_researcher",
            requires_structured_output=True,
            requires_tool_calling=False,
            max_output_tokens=12288,
        )
        comparison_provider = get_routed_llm_provider(
            role="cross_paper_analyst",
            requires_structured_output=True,
            requires_tool_calling=False,
            max_output_tokens=8192,
        )
    repository = create_research_repository()
    pdf_adapter = PDFAdapter(settings.storage.upload_temp_dir, settings.storage.max_pdf_bytes)
    paper_service = PaperAnalysisService(paper_provider, pdf_adapter, repository)
    gap_service = GapAnalysisService(gap_provider, repository)
    comparison_service = ComparisonService(comparison_provider, repository)
    workflow = ResearchWorkflowService(paper_service, gap_service)
    return repository, paper_service, gap_service, comparison_service, workflow


def _analyze_file(paper, paper_service):
    name, content, digest = paper
    cached = paper_service.repository.find_paper_analysis(
        digest, model=getattr(paper_service.provider, "model", None), prompt_version="paper-analysis-v1"
    ) is not None
    with tempfile.TemporaryDirectory(prefix="topicdoc_quick_tool_") as directory:
        path = Path(directory) / name
        path.write_bytes(content)
        result = paper_service.analyze(str(path))
    return result, cached


def _raise_http(error):
    if isinstance(error, HTTPException):
        raise error
    if isinstance(error, ResearchCoreError):
        etype = type(error).__name__
        if etype in {"DocumentValidationError", "ResearchInputValidationError", "InsufficientAnalysisInputError"}:
            msg = str(error)
            status = 413 if "byte limit" in msg.lower() or "size limit" in msg.lower() or "exceeds the" in msg.lower() else 422
            raise HTTPException(status_code=status, detail=msg) from error
        if etype == "ProviderConfigurationError":
            raise HTTPException(
                status_code=503,
                detail=f"No compatible AI model is currently available for this request. {error}",
            ) from error
        if etype == "ProviderGenerationError":
            diag = getattr(error, "diagnostics", None) or {}
            corr = getattr(error, "correlation_id", None) or str(uuid4())
            raise HTTPException(
                status_code=502,
                detail={
                    "message": str(error),
                    "error_type": etype,
                    "category": diag.get("provider_error_classification") or "provider_generation_failed",
                    "correlation_id": corr,
                },
            ) from error
        if etype == "AnalysisParsingError":
            corr = str(uuid4())
            issues = list(getattr(error, "validation_errors", None) or [])
            safe_issues = [
                {
                    "field_path": str(item.get("field_path", "$")),
                    "error_type": str(item.get("error_type", "validation_error")),
                    "expected": str(item.get("expected", "")),
                }
                for item in issues[:20]
                if isinstance(item, dict)
            ]
            raise HTTPException(
                status_code=502,
                detail={
                    "message": str(error),
                    "error_type": etype,
                    "category": getattr(error, "error_category", None) or "schema_validation",
                    "retry_attempted": bool(getattr(error, "retry_attempted", False)),
                    "validation_errors": safe_issues,
                    "correlation_id": corr,
                },
            ) from error
        raise HTTPException(status_code=502, detail=str(error)) from error
    if hasattr(error, "category") and hasattr(error, "retryable"):
        corr = str(uuid4())
        logger.warning(
            "Provider failure in Quick Tools correlation_id=%s category=%s provider=%s",
            corr,
            getattr(error, "category", "unknown"),
            getattr(error, "provider", "unknown"),
        )
        raise HTTPException(
            status_code=502,
            detail={
                "message": str(error),
                "error_type": type(error).__name__,
                "category": getattr(error, "category", "provider_error"),
                "correlation_id": corr,
            },
        ) from error
    correlation_id = str(uuid4())
    logger.exception("Unexpected Quick Tools failure correlation_id=%s", correlation_id)
    raise HTTPException(
        status_code=500,
        detail=f"An unexpected error occurred during research analysis. Reference: {correlation_id}",
    ) from error


def analyze_paper(filename, content):
    paper = _prepare_paper(filename, content)
    try:
        _repository, paper_service, _gap, _comparison, _workflow = _services()
        result, cached = _analyze_file(paper, paper_service)
        return {
            "status": "completed", "cached": cached, "report_id": result.metadata.analysis_id,
            "report": result.analysis.model_dump(mode="json"),
        }
    except Exception as error:
        _raise_http(error)


def run_research_gap(files, config):
    papers = _prepare_collection(files, minimum_count=1)
    try:
        repository, paper_service, gap_service, _comparison, workflow = _services()
        normalized_config = ResearchGapConfig.model_validate(config or {}).model_dump()
        if len(papers) == 1:
            name, content, digest = papers[0]
            reused_analysis = repository.find_paper_analysis(
                digest,
                model=getattr(paper_service.provider, "model", None),
                prompt_version="paper-analysis-v1",
            ) is not None
            with tempfile.TemporaryDirectory(prefix="topicdoc_quick_tool_") as directory:
                path = Path(directory) / name
                path.write_bytes(content)
                result = workflow.analyze_and_discover_gaps(str(path), normalized_config)
            if result.status == "partial_success":
                return {
                    "status": result.status, "cached": reused_analysis, "report_id": None,
                    "paper_analysis_ids": [result.paper_analysis_id],
                    "paper_analysis": result.paper_analysis, "report": None, "error": result.error,
                }
            return {
                "status": "completed", "cached": reused_analysis, "report_id": result.gap_report_id,
                "paper_analysis_ids": [result.paper_analysis_id],
                "paper_analysis": result.paper_analysis, "report": result.gap_analysis["report"],
            }

        analyses, ids, reused = [], [], True
        for paper in papers:
            analysis, was_cached = _analyze_file(paper, paper_service)
            analyses.append(analysis.model_dump(mode="json"))
            ids.append(analysis.metadata.analysis_id)
            reused = reused and was_cached
        report = gap_service.analyze(analyses, normalized_config)
        return {
            "status": "completed", "cached": reused, "report_id": report.metadata.analysis_id,
            "paper_analysis_ids": ids, "report": report.report.model_dump(mode="json"),
        }
    except Exception as error:
        _raise_http(error)


def run_cross_paper(files):
    papers = _prepare_collection(files, minimum_count=2)
    try:
        _repository, paper_service, _gap, comparison_service, _workflow = _services()
        analyses, reused = [], True
        for paper in papers:
            analysis, was_cached = _analyze_file(paper, paper_service)
            analyses.append(analysis.model_dump(mode="json"))
            reused = reused and was_cached
        result = comparison_service.compare(analyses)
        return {
            "status": "completed", "cached": reused, "report_id": result.metadata.analysis_id,
            "report": result.report.model_dump(mode="json"),
        }
    except Exception as error:
        _raise_http(error)
