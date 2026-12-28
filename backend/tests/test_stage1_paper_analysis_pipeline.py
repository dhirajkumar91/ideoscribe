"""Comprehensive tests for Stage 1 PDF extraction/map-reduce, cache lock, API errors, and Stage 2 compatibility."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import fitz
import pytest
from fastapi.testclient import TestClient

from adapters.persistence.cached_research import CachedAnalysisRepository, RedisResearchCache
from api.services import quick_tools
from main import app
from research_core.adapters.pdf_adapter import PDFAdapter
from research_core.exceptions import (
    AnalysisParsingError,
    DocumentValidationError,
    ProviderConfigurationError,
    ProviderGenerationError,
)
from research_core.prompts.paper_analysis import PAPER_ANALYSIS_PROMPT
from research_core.providers.llm.base import LLMResponse
from research_core.providers.llm.errors import ClassifiedProviderError
from research_core.providers.llm.routed_provider import RoutedLLMProvider
from research_core.schemas.paper_analysis import PaperAnalysisData
from research_core.services.gap_analysis import GapAnalysisService
from research_core.services.paper_analysis import PaperAnalysisService
from research_core.services.paper_batch.context_budget import estimate_tokens
from research_core.services.research_workflow import ResearchWorkflowService

EXPECTED_PAPER_KEYS = {
    "paper_title",
    "research_objectives",
    "problem_statement",
    "methodology",
    "algorithms",
    "datasets",
    "evaluation_metrics",
    "major_findings",
    "limitations",
    "unanswered_questions",
    "future_research_directions",
    "supporting_evidence",
}


def _sample_analysis(title: str = "Dysarthria Speech Study", evidence: list[str] | None = None) -> dict[str, Any]:
    return {
        "paper_title": title,
        "research_objectives": ["Improve dysarthric speech recognition"],
        "problem_statement": "ASR accuracy degrades on severe dysarthric speech.",
        "methodology": ["Evaluated cross-speaker acoustic models (Page 2, methodology)"],
        "algorithms": ["Transformer-CTC"],
        "datasets": ["TORGO"],
        "evaluation_metrics": ["WER"],
        "major_findings": ["Model lowered WER by 4.2% (Page 4, results)"],
        "limitations": ["Small speaker pool acknowledged by authors (Page 5, limitations)"],
        "unanswered_questions": ["Cross-lingual generalization remains untested"],
        "future_research_directions": ["Evaluate multilingual dysarthric corpora"],
        "supporting_evidence": evidence or ["Page 4, Section results: WER improved from 22.1% to 17.9%."],
    }


def _sample_chunk_extraction(batch_index: int, sections: list[str], pages: list[int], finding: str) -> dict[str, Any]:
    return {
        "batch_index": batch_index,
        "sections": sections,
        "page_numbers": pages,
        "paper_title_mentions": ["Long Survey Paper"],
        "research_objectives": [f"Objective from batch {batch_index}"],
        "problem_statements": ["Long-context acoustic modeling"],
        "methodology": [f"Method from batch {batch_index} (Pages {pages})"],
        "algorithms": ["Conformer"],
        "datasets": ["UASpeech"],
        "evaluation_metrics": ["WER"],
        "major_findings": [finding],
        "limitations": ["Author-stated: limited noisy recordings"],
        "unanswered_questions": ["Robustness under overlapping speech"],
        "future_research_directions": ["Noise-robust pretraining"],
        "supporting_evidence": [f"Page {pages[0]}, Section {sections[0]}: {finding}"],
        "references_cited": ["Smith et al. 2024"],
        "conflicting_or_uncertain_points": ["Result differs on severe subgroup (Page 3)"],
    }


def _make_pdf(path: Path, pages_text: list[str]) -> Path:
    doc = fitz.open()
    for text in pages_text:
        page = doc.new_page()
        page.insert_textbox(fitz.Rect(50, 50, 545, 780), text, fontsize=10)
    doc.save(str(path))
    doc.close()
    return path


def _make_blank_pdf(path: Path) -> Path:
    doc = fitz.open()
    doc.new_page()
    doc.save(str(path))
    doc.close()
    return path


class _RoutedLikeFakeProvider:
    """Mimics RoutedLLMProvider: no upload_document(), configurable input budget, rejects binary bytes."""

    def __init__(self, handler, *, budget_tokens: int = 20_000, model: str = "auto"):
        self.handler = handler
        self.budget_tokens = budget_tokens
        self.model = model
        self.calls: list[dict[str, Any]] = []

    def upload_document(self, _path: str):
        raise NotImplementedError("Routed provider uses extracted text")

    def usable_input_budget(
        self,
        *,
        system_prompt: str = "",
        output_reserve_tokens: int | None = None,
        requires_structured_output: bool | None = None,
        conservative: bool = False,
    ) -> int:
        # Subtract system_prompt overhead conservatively just like RoutedLLMProvider.
        return max(400, self.budget_tokens - estimate_tokens(system_prompt))

    def generate(
        self,
        prompt: Any,
        *,
        model: str | None = None,
        temperature: float = 0.2,
        response_mime_type: str | None = None,
        response_schema: Any | None = None,
        max_output_tokens: int | None = None,
    ) -> LLMResponse:
        assert not isinstance(prompt, (bytes, bytearray, memoryview)), "Raw bytes must never reach generate()"
        if isinstance(prompt, list):
            assert not any(isinstance(x, (bytes, bytearray, memoryview)) for x in prompt), "Raw bytes in list!"
        self.calls.append({"prompt": prompt, "model": model, "max_output_tokens": max_output_tokens})
        return self.handler(prompt, len(self.calls), max_output_tokens)


class _MemRepo:
    def __init__(self):
        self.records: dict[str, dict[str, Any]] = {}
        self.counter = 0

    def find_paper_analysis(self, source_sha256: str, *, model=None, prompt_version=None):
        for rec in self.records.values():
            if rec.get("source_metadata", {}).get("source_sha256") == source_sha256:
                return rec
        return None

    def save_paper_analysis(self, payload: dict[str, Any]) -> str:
        self.counter += 1
        aid = f"analysis-{self.counter}"
        payload = json.loads(json.dumps(payload))
        payload["metadata"]["analysis_id"] = aid
        self.records[aid] = payload
        return aid

    def get_paper_analysis(self, analysis_id: str):
        return self.records.get(analysis_id)

    def save_gap_analysis(self, payload: dict[str, Any]) -> str:
        self.counter += 1
        gid = f"gap-{self.counter}"
        payload = json.loads(json.dumps(payload))
        payload["metadata"]["analysis_id"] = gid
        self.records[gid] = payload
        return gid

    def get_gap_analysis(self, report_id: str):
        return self.records.get(report_id)


# 1, 4, 5, 6: Small PDF single-call analysis, no raw bytes, exact schema & provenance
def test_small_pdf_single_call_preserves_prompt_schema_and_provenance(tmp_path: Path):
    pdf = _make_pdf(
        tmp_path / "small.pdf",
        [
            "Title: Dysarthria Speech Study\n\nAbstract\nWe evaluate ASR on TORGO.",
            "2. Methodology\nWe train Transformer-CTC on speaker splits.\n\n3. Results\nWER dropped to 17.9%.",
        ],
    )
    provider = _RoutedLikeFakeProvider(
        lambda prompt, _n, _max: LLMResponse(json.dumps(_sample_analysis()), "mock-model", "groq", {"input_tokens": 120, "output_tokens": 80, "total_tokens": 200}),
        budget_tokens=20_000,
    )
    repo = _MemRepo()
    res = PaperAnalysisService(provider, PDFAdapter(tmp_path / "up"), repo).analyze(str(pdf))

    assert len(provider.calls) == 1
    sent_prompt = provider.calls[0]["prompt"]
    assert PAPER_ANALYSIS_PROMPT.strip() in sent_prompt
    assert "[Page 1 |" in sent_prompt
    assert "[Page 2 |" in sent_prompt
    assert set(res.analysis.model_dump().keys()) == EXPECTED_PAPER_KEYS
    assert res.source_metadata["processing_mode"] == "single_call"
    assert res.source_metadata["page_count"] == 2
    assert res.metadata.analysis_id == "analysis-1"


# 2, 3, 5, 6: Large PDF map-reduce chunked analysis respects token budget & synthesizes full schema
def test_large_pdf_map_reduce_respects_budget_and_preserves_provenance(tmp_path: Path):
    pages = [
        f"{i}. {'Methodology' if i == 2 else 'Results' if i == 4 else 'Introduction'}\n"
        + ("Experimental evidence describing dysarthric acoustic features and evaluation metrics. " * 25)
        for i in range(1, 6)
    ]
    pdf = _make_pdf(tmp_path / "large.pdf", pages)
    call_log: list[str] = []

    def handler(prompt: str, idx: int, _max: int | None):
        assert estimate_tokens(prompt) <= 2_400, f"Call {idx} exceeded expected budget: {estimate_tokens(prompt)}"
        if "SYNTHESIS INSTRUCTIONS" in prompt:
            call_log.append("synthesize")
            assert ("Finding from batch 0" in prompt) or ("Consolidated finding" in prompt)
            return LLMResponse(
                json.dumps(
                    _sample_analysis(
                        title="Long Survey Paper",
                        evidence=["Page 1, Section introduction: Finding from batch 0", "Page 4, Section results: subgroup variance noted"],
                    )
                ),
                "synth-model",
                "sambanova",
                {"input_tokens": 300, "output_tokens": 120, "total_tokens": 420},
            )
        if "CONSOLIDATION GROUP" in prompt:
            call_log.append("reduce")
            return LLMResponse(
                json.dumps(_sample_chunk_extraction(0, ["methodology", "results"], [1, 2, 3, 4], "Consolidated finding")),
                "reduce-model",
                "groq",
                {"input_tokens": 200, "output_tokens": 90, "total_tokens": 290},
            )
        call_log.append("map")
        b_idx = len([c for c in call_log if c == "map"]) - 1
        return LLMResponse(
            json.dumps(_sample_chunk_extraction(b_idx, ["results"], [min(5, b_idx + 1)], f"Finding from batch {b_idx}")),
            "map-model",
            "groq",
            {"input_tokens": 200, "output_tokens": 100, "total_tokens": 300},
        )

    provider = _RoutedLikeFakeProvider(handler, budget_tokens=1_200)
    repo = _MemRepo()
    res = PaperAnalysisService(provider, PDFAdapter(tmp_path / "up"), repo).analyze(str(pdf))

    assert call_log.count("map") >= 2
    assert call_log[-1] == "synthesize"
    assert res.source_metadata["processing_mode"] == "map_reduce"
    assert res.source_metadata["batch_count"] == call_log.count("map")
    assert set(res.analysis.model_dump().keys()) == EXPECTED_PAPER_KEYS
    assert res.metadata.provider.usage["total_tokens"] > 600


# 4: RoutedLLMProvider explicitly rejects raw binary bytes without calling str(bytes)
def test_routed_provider_rejects_raw_binary_bytes():
    rp = RoutedLLMProvider(role="paper_analyst", requires_structured_output=True)
    with pytest.raises(ClassifiedProviderError) as exc_info:
        rp.generate([PAPER_ANALYSIS_PROMPT, b"%PDF-1.7\x00\xff\xfe" * 100])
    assert exc_info.value.category == "unsupported_feature"
    assert exc_info.value.retryable is False

    with pytest.raises(ClassifiedProviderError):
        RoutedLLMProvider._estimate_input_tokens([b"%PDF-1.7 raw"])


# 7: Partial chunk failure raises AnalysisParsingError (never silently dropped)
def test_partial_chunk_failure_raises_instead_of_dropping(tmp_path: Path):
    pages = [("Methodological detail and quantitative analysis paragraph. " * 30) for _ in range(4)]
    pdf = _make_pdf(tmp_path / "partial_fail.pdf", pages)

    def handler(prompt: str, idx: int, _max: int | None):
        if idx == 1:
            return LLMResponse(json.dumps(_sample_chunk_extraction(0, ["introduction"], [1], "ok")), "m", "groq")
        return LLMResponse("NOT_VALID_JSON", "m", "groq")

    provider = _RoutedLikeFakeProvider(handler, budget_tokens=1_200)
    with pytest.raises(AnalysisParsingError, match="batch 2"):
        PaperAnalysisService(provider, PDFAdapter(tmp_path / "up")).analyze(str(pdf))


# 8: Synthesis failure raises AnalysisParsingError cleanly
def test_synthesis_failure_raises_parsing_error(tmp_path: Path):
    pages = [("Detailed section discussing algorithms, metrics, and experiments. " * 30) for _ in range(4)]
    pdf = _make_pdf(tmp_path / "synth_fail.pdf", pages)

    def handler(prompt: str, _idx: int, _max: int | None):
        if "SYNTHESIS INSTRUCTIONS" in prompt:
            return LLMResponse('{"paper_title": "missing required fields"}', "m", "groq")
        return LLMResponse(json.dumps(_sample_chunk_extraction(0, ["results"], [1], "ok")), "m", "groq")

    provider = _RoutedLikeFakeProvider(handler, budget_tokens=1_200)
    with pytest.raises(AnalysisParsingError, match="final synthesis"):
        PaperAnalysisService(provider, PDFAdapter(tmp_path / "up")).analyze(str(pdf))


# 9: Empty / scanned PDF raises DocumentValidationError (422) without calling LLM
def test_empty_scanned_pdf_raises_validation_error_without_llm_call(tmp_path: Path):
    pdf = _make_blank_pdf(tmp_path / "scanned.pdf")
    provider = _RoutedLikeFakeProvider(lambda *_a: pytest.fail("LLM must not be called for empty PDF"))
    with pytest.raises(DocumentValidationError, match="no extractable text"):
        PaperAnalysisService(provider, PDFAdapter(tmp_path / "up")).analyze(str(pdf))
    assert provider.calls == []


# 10: generation_lock fallback & exception propagation (executes ONCE, always releases)
def test_generation_lock_propagates_body_exception_once_and_falls_back_on_redis_failure():
    events: list[str] = []

    class TrackingRedisLock:
        def __init__(self, fail_acquire: Exception | None = None):
            self.fail_acquire = fail_acquire

        def acquire(self):
            events.append("redis_acquire")
            if self.fail_acquire is not None:
                raise self.fail_acquire
            return True

        def release(self):
            events.append("redis_release")

    class TrackingRedis:
        def __init__(self, fail_acquire: Exception | None = None):
            self.fail_acquire = fail_acquire

        def lock(self, *_args, **_kwargs):
            return TrackingRedisLock(self.fail_acquire)

    class TrackingPG:
        def generation_lock(self, _identity: str):
            class _PGLock:
                def __enter__(self):
                    events.append("pg_enter")
                    return self

                def __exit__(self, *_exc):
                    events.append("pg_exit")
                    return False

            return _PGLock()

    # Case A: Redis succeeds -> body raises provider exception -> executes ONCE, releases Redis, NO PG fallback
    repo_ok = CachedAnalysisRepository(TrackingPG(), RedisResearchCache(TrackingRedis()))
    runs = 0
    with pytest.raises(ProviderGenerationError, match="boom"):
        with repo_ok.generation_lock("id-a"):
            runs += 1
            raise ProviderGenerationError("boom")
    assert runs == 1
    assert events == ["redis_acquire", "redis_release"]

    # Case B: Redis lock acquisition fails -> falls back to PG lock -> executes ONCE -> exits PG lock
    events.clear()
    repo_fallback = CachedAnalysisRepository(TrackingPG(), RedisResearchCache(TrackingRedis(ConnectionError("down"))))
    runs = 0
    with repo_fallback.generation_lock("id-b"):
        runs += 1
    assert runs == 1
    assert events == ["redis_acquire", "pg_enter", "pg_exit"]

    # Case C: Redis lock TimeoutError propagates without running body
    events.clear()
    repo_timeout = CachedAnalysisRepository(TrackingPG(), RedisResearchCache(TrackingRedis(TimeoutError("timeout"))))
    with pytest.raises(TimeoutError):
        with repo_timeout.generation_lock("id-c"):
            pytest.fail("Body must not execute on lock timeout")
    assert events == ["redis_acquire"]


# 11: Both Stage 1 endpoints share consistent HTTP error mapping (422, 413, 503, 502, 500)
def test_quick_tools_and_project_analysis_error_mapping(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    client = TestClient(app)
    blank_pdf = _make_blank_pdf(tmp_path / "empty.pdf")

    # Quick Tools: blank PDF -> 422
    resp_422 = client.post(
        "/api/v1/quick-tools/paper-analysis",
        files={"file": ("empty.pdf", blank_pdf.read_bytes(), "application/pdf")},
    )
    assert resp_422.status_code == 422

    # Error helper contract directly verifies 413 / 503 / 502 / 500 without exposing stack traces
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as e413:
        quick_tools._raise_http(DocumentValidationError("PDF exceeds the configured 52428800 byte limit"))
    assert e413.value.status_code == 413

    with pytest.raises(HTTPException) as e503:
        quick_tools._raise_http(ProviderConfigurationError("No eligible LLM model"))
    assert e503.value.status_code == 503

    with pytest.raises(HTTPException) as e502:
        quick_tools._raise_http(ProviderGenerationError("Upstream failed", diagnostics={"provider_error_classification": "rate_limited"}))
    assert e502.value.status_code == 502
    assert e502.value.detail["category"] == "rate_limited"

    with pytest.raises(HTTPException) as e500:
        quick_tools._raise_http(RuntimeError("internal secret traceback detail"))
    assert e500.value.status_code == 500
    assert "internal secret traceback" not in str(e500.value.detail)
    assert "Reference:" in str(e500.value.detail)

    # Project endpoint uses the exact same error mapper
    monkeypatch.setattr(
        quick_tools,
        "_services",
        lambda **_kw: (_MemRepo(), type("_S", (), {"analyze": lambda *_a, **_k: (_ for _ in ()).throw(ProviderConfigurationError("no model"))})(), None, None, None),
    )
    from api.routes import research_workspace as rw

    class _FakeWSRepo:
        def get_project(self, *_a): return {"id": "p1", "external_id": "proj-1", "owner_id": "owner"}
        def get_paper(self, *_a): return {"id": "paper-1", "file_path": str(blank_pdf), "analysis_id": None}

    monkeypatch.setattr(rw, "_repository", lambda: _FakeWSRepo())
    resp_503 = client.post("/api/v1/research/projects/proj-1/papers/paper-1/analysis")
    assert resp_503.status_code == 503


# 12 & 13: Stage 2 GapAnalysisService consumes saved PaperAnalysisResult JSON without reprocessing PDFs
def test_stage2_consumes_saved_paper_analysis_json_without_pdf_reprocessing(tmp_path: Path):
    pdf = _make_pdf(tmp_path / "study.pdf", ["Title: Dysarthria ASR\n\nAbstract\nWe test ASR on TORGO."])
    repo = _MemRepo()
    paper_prov = _RoutedLikeFakeProvider(
        lambda *_a: LLMResponse(json.dumps(_sample_analysis()), "m1", "groq"),
        budget_tokens=20_000,
    )
    paper_svc = PaperAnalysisService(paper_prov, PDFAdapter(tmp_path / "up"), repo)
    saved = paper_svc.analyze(str(pdf))
    assert len(paper_prov.calls) == 1

    # Gap report output matching SinglePaperGapReport
    gap_json = {
        "research_domain": "speech",
        "analysis_scope": "single_paper",
        "configuration_applied": {},
        "dimension_wise_analysis": [],
        "potential_research_gaps": [
            {
                "gap_title": "Limited speaker pool",
                "primary_dimension": "dataset",
                "related_dimensions": [],
                "gap_description": "Only TORGO speakers evaluated.",
                "why_it_matters": "Limits generalization.",
                "gap_origin": "author_stated_limitation",
                "supporting_papers": ["Dysarthria Speech Study"],
                "evidence": [{"paper": "Dysarthria Speech Study", "observation": "Small speaker pool", "page_or_section": "Page 5"}],
                "confidence": "medium",
                "confidence_reason": "Author limitation stated explicitly.",
            }
        ],
        "contradictions_or_conflicts": [],
        "proposed_research_opportunities": [],
        "overall_conclusion": "Single-corpus evaluation limits generality.",
        "overall_synthesis": "Single-corpus evaluation limits generality.",
        "uncertainty_and_evidence_limits": ["Single paper analyzed."],
    }
    gap_prov = _RoutedLikeFakeProvider(
        lambda *_a: LLMResponse(json.dumps(gap_json), "m2", "sambanova"),
        budget_tokens=20_000,
    )
    gap_svc = GapAnalysisService(gap_prov, repo)
    workflow = ResearchWorkflowService(paper_svc, gap_svc)
    # Delete PDF on disk to prove Stage 2 does NOT touch the PDF!
    pdf.unlink()
    out = workflow.discover_gaps_for_saved_paper(saved.metadata.analysis_id, repo)
    assert out["paper_analysis_id"] == saved.metadata.analysis_id
    assert out["gap_report_id"] == "gap-2"
    assert len(paper_prov.calls) == 1  # zero PDF reprocessing
    assert len(gap_prov.calls) == 1
    assert isinstance(PaperAnalysisData.model_validate(saved.analysis.model_dump()), PaperAnalysisData)
