"""Tests for safe search-performance optimizations.

Covers: TTL cache hit/miss/expiry/LRU and copy isolation, corpus-version
invalidation (including repository mutation hooks), query-embedding
caching, concurrent retrieval equivalence, endpoint response caching,
deferred summaries, evidence preload-once with unchanged summary/table
integrity, and cross-encoder warm-up.
"""

import json
import time
import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from api.routes import search as search_route
from api.schemas.search import DocumentSummaryRequest, SearchRequest
from search import cross_encoder_reranker
from search.search_cache import (
    TTLCache,
    bump_corpus_version,
    cache_search_result,
    clear_all_caches,
    get_cached_query_embedding,
    get_cached_search_result,
    get_corpus_version,
    normalize_cache_query,
)
from search.semantic_search_service import search_document_content


@pytest.fixture(autouse=True)
def _clean_caches():
    clear_all_caches()
    yield
    clear_all_caches()


# --------------------------------------------------
# TTL cache primitives
# --------------------------------------------------


def test_ttl_cache_hit_miss_and_copy_isolation():
    cache = TTLCache(max_entries=4, ttl_seconds=60)
    assert cache.get("missing") is None

    cache.set("k", {"items": [1, 2]})
    first = cache.get("k")
    assert first == {"items": [1, 2]}

    first["items"].append(3)
    assert cache.get("k") == {"items": [1, 2]}


def test_ttl_cache_expiry_and_lru_eviction():
    cache = TTLCache(max_entries=2, ttl_seconds=0.05)
    cache.set("a", 1)
    time.sleep(0.07)
    assert cache.get("a") is None

    long_cache = TTLCache(max_entries=2, ttl_seconds=60)
    long_cache.set("a", 1)
    long_cache.set("b", 2)
    assert long_cache.get("a") == 1  # touch: b becomes LRU
    long_cache.set("c", 3)
    assert long_cache.get("b") is None
    assert long_cache.get("a") == 1
    assert long_cache.get("c") == 3


def test_normalize_cache_query():
    assert normalize_cache_query("  Machine   Learning  ") == "machine learning"
    assert normalize_cache_query("") == ""


# --------------------------------------------------
# Corpus version invalidation
# --------------------------------------------------


def test_corpus_bump_invalidates_search_cache_but_not_embeddings():
    cache_search_result(
        "machine learning", {"results": [1]}, limit=10, include_summaries=True
    )
    assert get_cached_search_result(
        "Machine  Learning", limit=10, include_summaries=True
    ) == {"results": [1]}

    bump_corpus_version()

    assert (
        get_cached_search_result(
            "machine learning", limit=10, include_summaries=True
        )
        is None
    )

    producer_calls = []

    def producer(query):
        producer_calls.append(query)
        return [0.1, 0.2]

    assert get_cached_query_embedding("embed me", "model-x", producer) == [0.1, 0.2]
    bump_corpus_version()
    assert get_cached_query_embedding("embed me", "model-x", producer) == [0.1, 0.2]
    assert producer_calls == ["embed me"]


def test_query_embedding_cache_normalizes_and_misses_per_query():
    calls = []

    def producer(query):
        calls.append(query)
        return [float(len(calls))]

    assert get_cached_query_embedding("Deep Learning", "m", producer) == [1.0]
    # Normalized hit: producer not called again, original casing preserved on miss.
    assert get_cached_query_embedding("  deep   learning ", "m", producer) == [1.0]
    assert get_cached_query_embedding("other query", "m", producer) == [2.0]
    assert calls == ["Deep Learning", "other query"]


def test_document_status_update_bumps_corpus_version(monkeypatch):
    import database.document_repository as doc_repo

    class _FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, model, document_id):
            return SimpleNamespace(
                processing_status="pending",
                chunk_count=0,
                processed_at=None,
                processing_started_at=None,
                processing_error=None,
            )

        def commit(self):
            pass

    monkeypatch.setattr(doc_repo, "SessionLocal", lambda: _FakeSession())

    cache_search_result("q", {"results": []}, limit=5)
    version_before = get_corpus_version()

    assert (
        doc_repo.update_document_processing_status(
            "12345678-1234-5678-1234-567812345678", status="completed"
        )
        is True
    )

    assert get_corpus_version() == version_before + 1
    assert get_cached_search_result("q", limit=5) is None


def test_save_document_metadata_saved_bumps_corpus_version(monkeypatch, tmp_path):
    import database.document_repository as doc_repo

    pdf_path = tmp_path / "paper.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 fake")

    added = []

    class _FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def scalar(self, statement):
            return None

        def add(self, document):
            added.append(document)

        def commit(self):
            added[0].id = uuid.uuid4()

        def rollback(self):
            pass

    monkeypatch.setattr(doc_repo, "SessionLocal", lambda: _FakeSession())

    version_before = get_corpus_version()
    result = doc_repo.save_document_metadata(
        file_path=str(pdf_path),
        pdf_url=None,
        source_name="test",
        title="A paper",
    )

    assert result["status"] == "saved"
    assert get_corpus_version() == version_before + 1


# --------------------------------------------------
# Retrieval: embedding cache + concurrent equivalence
# --------------------------------------------------


def test_search_document_content_caches_embedding_and_preserves_results(monkeypatch):
    embedding_calls = []
    # This unit test covers chunk/table retrieval and cache behavior; figure
    # search is environment-configured and would otherwise require PostgreSQL.
    monkeypatch.setattr("search.semantic_search_service.FIGURE_SEARCH_ENABLED", False)

    def fake_embedding(query):
        embedding_calls.append(query)
        return [0.1] * 768

    monkeypatch.setattr(
        "search.semantic_search_service.generate_query_embedding", fake_embedding
    )
    monkeypatch.setattr(
        "search.semantic_search_service.semantic_search",
        lambda query_embedding, limit: [
            {"chunk_id": "c1", "document_id": "d1", "section_title": "Results",
             "content": "Substantive finding about learning systems today.",
             "similarity_score": 0.9}
        ],
    )
    monkeypatch.setattr(
        "search.semantic_search_service.lexical_search",
        lambda query, limit: [],
    )
    monkeypatch.setattr(
        "search.semantic_search_service.semantic_table_search",
        lambda query_embedding, limit: [],
    )
    monkeypatch.setattr(
        "search.semantic_search_service.lexical_table_search",
        lambda query, limit: [],
    )

    first = search_document_content("cache equivalence query", chunk_limit=4, table_limit=5)
    second = search_document_content("Cache   Equivalence Query", chunk_limit=4, table_limit=5)

    assert embedding_calls == ["cache equivalence query"]
    assert first == second
    assert [c["chunk_id"] for c in first["chunks"]] == ["c1"]


def test_parallel_retrieval_returns_same_fused_candidates_faster(monkeypatch):
    monkeypatch.setattr("search.semantic_search_service.FIGURE_SEARCH_ENABLED", False)

    def slow_semantic(query_embedding, limit):
        time.sleep(0.3)
        return [
            {"chunk_id": "c1", "document_id": "d1", "section_title": "Results",
             "content": "Substantive finding about learning systems today.",
             "similarity_score": 0.9}
        ]

    def slow_lexical(query, limit):
        time.sleep(0.3)
        return [
            {"chunk_id": "c2", "document_id": "d2", "section_title": "Methods",
             "content": "Substantive method for learning systems described.",
             "lexical_score": 2.0}
        ]

    monkeypatch.setattr(
        "search.semantic_search_service.generate_query_embedding",
        lambda query: [0.1] * 768,
    )
    monkeypatch.setattr("search.semantic_search_service.semantic_search", slow_semantic)
    monkeypatch.setattr("search.semantic_search_service.lexical_search", slow_lexical)
    monkeypatch.setattr(
        "search.semantic_search_service.semantic_table_search",
        lambda query_embedding, limit: [],
    )
    monkeypatch.setattr(
        "search.semantic_search_service.lexical_table_search",
        lambda query, limit: [],
    )

    started = time.perf_counter()
    output = search_document_content("parallel equivalence", chunk_limit=4, table_limit=5)
    elapsed = time.perf_counter() - started

    assert {c["chunk_id"] for c in output["chunks"]} == {"c1", "c2"}
    # Sequential execution would take >= 0.6s for the two slow calls alone.
    assert elapsed < 0.55


# --------------------------------------------------
# Endpoint: response cache, deferred summaries, preload-once
# --------------------------------------------------


def _fake_search_data():
    return {
        "results": [
            {
                "document_id": f"doc-{index}",
                "title": f"Paper {index}",
                "authors": ["Alice Smith"],
                "relevant_passages": [],
                "relevant_tables": [],
            }
            for index in range(3)
        ],
        "relevant_tables": [],
    }


def _fake_summary(query, results, tables, total_results=0, **kwargs):
    label = "overall" if total_results != 1 else results[0]["title"]
    return {
        "status": "extractive",
        "model_used": None,
        "executive_synthesis": label,
        "key_findings_methods_quantitative_highlights": "findings",
        "research_gaps_limitations": "gaps",
        "actionable_research_directions": "directions",
        "citations": [],
    }


def _patch_endpoint(monkeypatch):
    calls = {"search": 0, "build": 0, "evidence": 0, "evidence_keys": []}

    def fake_search(query, **kwargs):
        calls["search"] += 1
        return _fake_search_data()

    def fake_build(query, results, tables, total_results=0, **kwargs):
        calls["build"] += 1
        evidence = kwargs.get("document_evidence") or {}
        calls["evidence_keys"].append(sorted(evidence.keys()))
        return _fake_summary(query, results, tables, total_results=total_results)

    def fake_evidence(document_ids, query):
        calls["evidence"] += 1
        return {
            str(doc_id): {"chunks": [], "tables": [], "total_chars": 0}
            for doc_id in document_ids
        }

    monkeypatch.setattr(search_route, "search_research_papers", fake_search)
    monkeypatch.setattr(search_route, "build_summary", fake_build)
    monkeypatch.setattr(search_route, "load_full_document_evidence", fake_evidence)
    return calls


def test_endpoint_caches_identical_search_and_invalidates_on_corpus_change(monkeypatch):
    calls = _patch_endpoint(monkeypatch)
    request = SearchRequest(query="machine learning healthcare", limit=10)

    first = search_route.search_endpoint(request)
    second = search_route.search_endpoint(request)

    assert first == second
    assert calls["search"] == 1

    bump_corpus_version()
    third = search_route.search_endpoint(request)
    assert third == first
    assert calls["search"] == 2


def test_endpoint_summaries_order_and_evidence_loaded_once(monkeypatch):
    calls = _patch_endpoint(monkeypatch)

    payload = search_route.search_endpoint(
        SearchRequest(query="machine learning healthcare", limit=10)
    )

    assert payload["summary"]["executive_synthesis"] == "overall"
    assert [
        result["summary"]["executive_synthesis"] for result in payload["results"]
    ] == ["Paper 0", "Paper 1", "Paper 2"]
    # Full evidence loaded exactly once for all documents (not per summary call).
    assert calls["evidence"] == 1
    assert calls["build"] == 4  # 1 overall + 3 per-document
    assert sorted(calls["evidence_keys"][0]) == ["doc-0", "doc-1", "doc-2"]


def test_endpoint_deferred_summaries_skip_generation(monkeypatch):
    calls = _patch_endpoint(monkeypatch)

    payload = search_route.search_endpoint(
        SearchRequest(
            query="machine learning healthcare",
            limit=10,
            include_summaries=False,
        )
    )

    assert calls["build"] == 0
    assert calls["evidence"] == 0
    assert [r["title"] for r in payload["results"]] == ["Paper 0", "Paper 1", "Paper 2"]
    assert all(r["summary"] is None for r in payload["results"])
    assert payload["summary"]["status"] == "unavailable"


def test_document_summary_endpoint_caches_and_404s(monkeypatch):
    build_calls = []

    def fake_build(query, results, tables, total_results=0, **kwargs):
        build_calls.append(results[0]["document_id"])
        return _fake_summary(query, results, tables, total_results=total_results)

    monkeypatch.setattr(
        search_route,
        "get_document_metadata",
        lambda document_id: {
            "document_id": str(document_id),
            "title": "Paper 0",
            "abstract": "Abstract text",
            "authors": ["Alice Smith"],
            "published_date": None,
            "source_name": "test",
            "external_id": None,
            "doi": None,
            "source_url": None,
            "pdf_url": None,
        },
    )
    monkeypatch.setattr(search_route, "get_document_tables", lambda ids: {ids[0]: []})
    monkeypatch.setattr(
        search_route,
        "load_full_document_evidence",
        lambda ids, q: {str(ids[0]): {"chunks": [], "tables": []}},
    )
    monkeypatch.setattr(search_route, "build_summary", fake_build)

    request = DocumentSummaryRequest(query="machine learning", document_id="doc-0")
    first = search_route.document_summary_endpoint(request)
    second = search_route.document_summary_endpoint(request)

    assert first == second
    assert first["executive_synthesis"] == "Paper 0"
    assert build_calls == ["doc-0"]

    bump_corpus_version()
    search_route.document_summary_endpoint(request)
    assert build_calls == ["doc-0", "doc-0"]

    monkeypatch.setattr(search_route, "get_document_metadata", lambda document_id: None)
    with pytest.raises(HTTPException) as excinfo:
        search_route.document_summary_endpoint(
            DocumentSummaryRequest(query="machine learning", document_id="missing")
        )
    assert excinfo.value.status_code == 404


# --------------------------------------------------
# Summary integrity with preloaded evidence
# --------------------------------------------------


def test_build_summary_with_preloaded_evidence_preserves_numbers(monkeypatch):
    from search.search_summarizer import build_summary

    chunk = {
        "chunk_id": "chunk-ev-1",
        "chunk_index": 1,
        "section_chunk_index": 1,
        "section_title": "Results",
        "content": (
            "The model achieved 92.5% accuracy with 5,090,977 confirmed "
            "cases across Indian states during the study period."
        ),
        "page_start": 1,
        "page_end": 1,
        "source_spans": [],
    }
    evidence = {"doc-1": {"chunks": [chunk], "tables": [], "total_chars": len(chunk["content"])}}

    def _must_not_load(document_ids, query):
        raise AssertionError("evidence must come from the preloaded argument")

    monkeypatch.setattr("search.search_summarizer.load_full_document_evidence", _must_not_load)
    monkeypatch.setattr(
        "search.search_summarizer._generate_with_groq",
        lambda prompt: (_ for _ in ()).throw(RuntimeError("groq unavailable")),
    )

    model_payload = {
        "executive_synthesis": "Overview based on the retrieved evidence.",
        "key_findings_methods_quantitative_highlights": (
            "Accuracy reached 92.5% across 5,090,977 confirmed cases."
        ),
        "research_gaps_limitations": "Limited to the study period.",
        "actionable_research_directions": "Extend the analysis to later periods.",
        "citations": [],
    }

    class _Response:
        text = json.dumps(model_payload)

    monkeypatch.setattr(
        "search.search_summarizer._run_with_timeout",
        lambda client, model, contents: (_Response(), "gemini-3.8-flash"),
    )

    summary = build_summary(
        "machine learning accuracy",
        [
            {
                "document_id": "doc-1",
                "title": "Learning study",
                "authors": [],
                "published_date": None,
                "source_name": "test",
                "pdf_url": None,
                "source_url": None,
            }
        ],
        [],
        total_results=1,
        document_evidence=evidence,
    )

    assert summary["status"] == "generated"
    assert "92.5%" in summary["key_findings_methods_quantitative_highlights"]
    assert "5,090,977" in summary["key_findings_methods_quantitative_highlights"]


# --------------------------------------------------
# Warm-up
# --------------------------------------------------


def test_reranker_warm_up_loads_model_and_swallows_failures(monkeypatch):
    loads = []
    monkeypatch.setattr(
        cross_encoder_reranker, "_get_model", lambda: loads.append(1) or object()
    )
    assert cross_encoder_reranker.warm_up() is True
    assert loads == [1]

    def _raise():
        raise RuntimeError("model unavailable")

    monkeypatch.setattr(cross_encoder_reranker, "_get_model", _raise)
    assert cross_encoder_reranker.warm_up() is False
