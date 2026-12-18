"""Unit tests for full-document query-aligned search-result summarization."""

import json
from unittest.mock import patch

import pytest
import search.search_summarizer as summarizer
from key_pool import KeyPool

from search.search_summarizer import (
    STATUS_EXTRACTIVE,
    STATUS_GENERATED,
    STATUS_NO_RESULTS,
    STATUS_UNAVAILABLE,
    build_summary,
    build_evidence_context,
    parse_json_response,
    _clean_quote_snippet,
    _trim_to_word_boundary,
    _score_chunk_relevance,
    _select_chunks_for_document,
    _query_terms,
)

COVID_QUERY = "Impact of covid 19 in India"


@pytest.fixture(autouse=True)
def _disable_live_provider_pacing(monkeypatch):
    """Unit tests mock provider calls and should not inherit production pacing."""
    monkeypatch.setattr(summarizer, "_wait_for_generation_slot", lambda: None)

# Full stored chunks simulating a rich COVID-19 India document (all sections,
# not just the top-2 diversified snippets returned by search).
FULL_CHUNKS_DOC1 = [
    {
        "chunk_id": "chunk-full-1-1",
        "chunk_index": 1,
        "section_chunk_index": 1,
        "section_title": "Abstract",
        "parent_section_title": None,
        "page_start": 1,
        "page_end": 1,
        "content": (
            "This study analyses the impact of COVID-19 in India using "
            "confirmed, recovered, and death case data from February 15 to "
            "May 16, 2020. The dataset includes 5,090,977 confirmed cases, "
            "2,025,878 recovered cases, and 329,757 deaths across Indian "
            "states. A ratio analysis was performed to assess state-level "
            "burden and weekly progression."
        ),
        "character_count": 430,
        "source_spans": [],
    },
    {
        "chunk_id": "chunk-full-1-2",
        "chunk_index": 2,
        "section_chunk_index": 1,
        "section_title": "Introduction",
        "parent_section_title": None,
        "page_start": 1,
        "page_end": 2,
        "content": (
            "India reported its first COVID-19 case on January 30, 2020 in "
            "Kerala. By February 15, 2020, cases remained in single digits, "
            "but the epidemic accelerated rapidly through March and April."
        ),
        "character_count": 300,
        "source_spans": [],
    },
    {
        "chunk_id": "chunk-full-1-3",
        "chunk_index": 3,
        "section_chunk_index": 1,
        "section_title": "Methods",
        "parent_section_title": None,
        "page_start": 2,
        "page_end": 3,
        "content": (
            "We conducted a ratio analysis of confirmed, recovered, and "
            "death cases using daily bulletins from the Ministry of Health "
            "and state health departments. The study period was February 15 "
            "to May 16, 2020. No multivariable, lagged, or causal modeling "
            "was applied."
        ),
        "character_count": 320,
        "source_spans": [],
    },
    {
        "chunk_id": "chunk-full-1-4",
        "chunk_index": 4,
        "section_chunk_index": 1,
        "section_title": "Results",
        "parent_section_title": None,
        "page_start": 3,
        "page_end": 5,
        "content": (
            "Maharashtra recorded the highest burden with 1,193,000 confirmed "
            "cases, followed by Mumbai with dense urban clustering. Weekly "
            "progression showed a sharp rise from April to mid-May 2020. "
            "The case-fatality ratio varied by state, with Delhi reporting "
            "elevated mortality in late April."
        ),
        "character_count": 360,
        "source_spans": [],
    },
    {
        "chunk_id": "chunk-full-1-5",
        "chunk_index": 5,
        "section_chunk_index": 1,
        "section_title": "Discussion",
        "parent_section_title": None,
        "page_start": 5,
        "page_end": 6,
        "content": (
            "The findings are limited to an early-pandemic snapshot ending "
            "May 16, 2020. The ratio analysis lacks multivariable adjustment "
            "and cannot establish causality. Reporting inconsistencies were "
            "observed between state bulletins and the central repository."
        ),
        "character_count": 300,
        "source_spans": [],
    },
    {
        "chunk_id": "chunk-full-1-6",
        "chunk_index": 6,
        "section_chunk_index": 1,
        "section_title": "Conclusion",
        "parent_section_title": None,
        "page_start": 6,
        "page_end": 6,
        "content": (
            "COVID-19 impact in India was highly uneven across states, with "
            "Maharashtra and Mumbai bearing the largest burden during the "
            "first wave. Targeted state-level interventions are warranted."
        ),
        "character_count": 250,
        "source_spans": [],
    },
]

FULL_TABLES_DOC1 = [
    {
        "table_id": "tbl-full-1-1",
        "document_id": "doc-india-1",
        "table_index": 1,
        "table_number": 1,
        "table_title": "COVID-19 Cases by State (Feb 15 - May 16, 2020)",
        "section_title": "Results",
        "parent_section_title": None,
        "page_start": 4,
        "page_end": 4,
        "column_headers": ["State", "Confirmed", "Recovered", "Deaths"],
        "table_data": [
            ["Maharashtra", "1193000", "750000", "25000"],
            ["Delhi", "850000", "600000", "12000"],
            ["Tamil Nadu", "620000", "480000", "9000"],
        ],
        "table_text": "COVID-19 Cases by State Feb 15 - May 16 2020 Maharashtra Delhi Tamil Nadu",
    },
    {
        "table_id": "tbl-full-1-2",
        "document_id": "doc-india-1",
        "table_index": 2,
        "table_number": 2,
        "table_title": "Weekly Case Progression India",
        "section_title": "Results",
        "parent_section_title": None,
        "page_start": 5,
        "page_end": 5,
        "column_headers": ["Week", "Confirmed", "Recovered", "Deaths"],
        "table_data": [
            ["Week 1 (Feb 15-21)", "150", "10", "2"],
            ["Week 8 (Apr 5-11)", "45000", "12000", "1500"],
            ["Week 12 (May 3-9)", "200000", "90000", "4500"],
        ],
        "table_text": "Weekly Case Progression India Week 1 Feb 15-21",
    },
]

COVID_RESULTS = [
    {
        "document_id": "doc-india-1",
        "title": "Impact of COVID-19 in India: A Nationwide Ratio Analysis",
        "document_relevance_score": 0.92,
        "relevance_score": 0.9,
        "similarity_score": 0.88,
        "authors": ["A. Researcher"],
        "published_date": "2020-05-20",
        "source_name": "Local PDF",
        "source_url": None,
        "pdf_url": "https://example.org/paper1.pdf",
        "relevant_passages": [],
        "relevant_tables": [],
    },
]

COVID_TABLES = [
    {
        "table_id": "tbl-full-1-1",
        "document_id": "doc-india-1",
        "table_title": "COVID-19 Cases by State (Feb 15 - May 16, 2020)",
        "page_start": 4,
        "page_end": 4,
        "column_headers": ["State", "Confirmed", "Recovered", "Deaths"],
        "table_data": [
            ["Maharashtra", "1193000", "750000", "25000"],
        ],
    },
]

MODEL_SUMMARY = {
    "executive_synthesis": (
        "The nationwide ratio analysis addresses the impact of COVID-19 in "
        "India [1], finding that Maharashtra and Mumbai bore the largest "
        "burden [2]."
    ),
    "key_findings_methods_quantitative_highlights": (
        "5,090,977 confirmed cases, 2,025,878 recovered, and 329,757 deaths "
        "from Feb 15 to May 16, 2020 [1]. Maharashtra recorded 1,193,000 "
        "confirmed cases [2]."
    ),
    "research_gaps_limitations": (
        "The evidence is an early-pandemic snapshot ending May 16, 2020 "
        "[1]; no multivariable or causal modeling was applied [1]."
    ),
    "actionable_research_directions": (
        "Extend the timeframe beyond May 2020 and add multivariable modeling "
        "[1]."
    ),
    "citations": [
        {
            "document_id": "doc-india-1",
            "chunk_id": "chunk-full-1-1",
            "table_id": None,
            "section_title": "Abstract",
            "page_number": 1,
            "quote_snippet": "5,090,977 confirmed cases, 2,025,878 recovered",
        },
        {
            "document_id": "doc-india-1",
            "chunk_id": "chunk-full-1-4",
            "table_id": None,
            "section_title": "Results",
            "page_number": 3,
            "quote_snippet": "Maharashtra recorded the highest burden",
        },
        {
            "document_id": "doc-india-1",
            "chunk_id": None,
            "table_id": "tbl-full-1-1",
            "section_title": "Results",
            "page_number": 4,
            "quote_snippet": "Maharashtra 1193000 confirmed",
        },
    ],
}


@pytest.fixture
def model_response():
    class _Response:
        text = json.dumps(MODEL_SUMMARY)

    return _Response(), "gemini-3.8-flash"


@pytest.fixture
def groq_response():
    return (dict(MODEL_SUMMARY), "openai/gpt-oss-120b")


@pytest.fixture
def full_doc_evidence():
    """Mock return values for full-document repository lookups."""
    return {
        "doc-india-1": {
            "chunks": list(FULL_CHUNKS_DOC1),
            "tables": list(FULL_TABLES_DOC1),
        }
    }


def test_parse_json_response_handles_code_fences():
    text = "```json\n{\"executive_synthesis\": \"hello\"}\n```"
    assert parse_json_response(text)["executive_synthesis"] == "hello"


def test_clean_quote_snippet_no_mid_word_cutoff():
    text = "The confirmed count was 5,090,977 cases across states."
    snippet = _clean_quote_snippet(text, max_chars=30)
    # Must end at a word boundary, never slice "5,090,977" mid-number.
    assert snippet == "The confirmed count was"
    assert not snippet.endswith("5,")
    assert not snippet.endswith("97")

    # Longer budget keeps whole words.
    snippet = _clean_quote_snippet(text, max_chars=45)
    assert snippet.endswith("cases") or snippet.endswith("states.")


def test_trim_to_word_boundary_preserves_words():
    text = "Maharashtra recorded 1,193,000 confirmed cases."
    trimmed = _trim_to_word_boundary(text, 35)
    assert trimmed == "Maharashtra recorded 1,193,000"


def test_query_terms_extracts_meaningful_terms():
    terms = _query_terms("Impact of covid 19 in India")
    assert "covid" in terms
    assert "india" in terms
    # "impact" is a generic framing term and is filtered when specific terms exist.
    assert "impact" not in terms
    # Stop words removed.
    assert "of" not in terms
    assert "in" not in terms


def test_score_chunk_relevance_prefers_query_matches():
    query_terms = _query_terms("covid india")
    high = _score_chunk_relevance(
        {"content": "covid india cases surged", "section_title": "Results", "chunk_index": 1},
        query_terms,
    )
    low = _score_chunk_relevance(
        {"content": "unrelated topic here", "section_title": "Methods", "chunk_index": 1},
        query_terms,
    )
    assert high > low


def test_summary_uses_full_document_content(monkeypatch, model_response, full_doc_evidence):
    """The summarizer should load and use full stored chunks, not just snippets."""
    monkeypatch.setattr(
        "search.search_summarizer.get_document_chunks",
        lambda document_ids, limit_per_document=None: {
            document_ids[0]: full_doc_evidence[document_ids[0]]["chunks"]
        } if document_ids and document_ids[0] in full_doc_evidence else {},
    )
    monkeypatch.setattr(
        "search.search_summarizer.get_document_tables",
        lambda document_ids: {
            document_ids[0]: full_doc_evidence[document_ids[0]]["tables"]
        } if document_ids and document_ids[0] in full_doc_evidence else {},
    )
    monkeypatch.setattr(
        "search.search_summarizer._generate_with_groq",
        lambda prompt, **_: (_ for _ in ()).throw(RuntimeError("groq unavailable")),
    )
    monkeypatch.setattr(
        "search.search_summarizer._run_with_timeout",
        lambda client, model, contents: model_response,
    )

    summary = build_summary(
        COVID_QUERY, COVID_RESULTS, COVID_TABLES, total_results=1
    )

    assert summary["status"] == STATUS_GENERATED
    assert summary["model_used"] == "gemini-3.8-flash"
    # Full numbers preserved, not fragmented digit tokens.
    assert "5,090,977" in summary["key_findings_methods_quantitative_highlights"]
    assert "2,025,878" in summary["key_findings_methods_quantitative_highlights"]
    assert "329,757" in summary["key_findings_methods_quantitative_highlights"]
    # State-level detail from full content.
    assert "Maharashtra" in summary["key_findings_methods_quantitative_highlights"]
    # Timeframe reflected.
    assert "May 16, 2020" in summary["key_findings_methods_quantitative_highlights"]


def test_summary_strips_uncitable_hallucinations(monkeypatch, model_response, full_doc_evidence):
    lying_summary = dict(MODEL_SUMMARY)
    lying_summary["citations"] = list(MODEL_SUMMARY["citations"]) + [
        {
            "document_id": "doc-bogus",
            "chunk_id": "chunk-bogus",
            "table_id": None,
            "section_title": "Fabricated",
            "page_number": 99,
            "quote_snippet": "invented statistic",
        }
    ]

    class _Response:
        text = json.dumps(lying_summary)

    monkeypatch.setattr(
        "search.search_summarizer.get_document_chunks",
        lambda document_ids, limit_per_document=None: {
            document_ids[0]: full_doc_evidence[document_ids[0]]["chunks"]
        } if document_ids and document_ids[0] in full_doc_evidence else {},
    )
    monkeypatch.setattr(
        "search.search_summarizer.get_document_tables",
        lambda document_ids: {
            document_ids[0]: full_doc_evidence[document_ids[0]]["tables"]
        } if document_ids and document_ids[0] in full_doc_evidence else {},
    )
    monkeypatch.setattr(
        "search.search_summarizer._generate_with_groq",
        lambda prompt, **_: (_ for _ in ()).throw(RuntimeError("groq unavailable")),
    )
    monkeypatch.setattr(
        "search.search_summarizer._run_with_timeout",
        lambda client, model, contents: (_Response(), "gemini-3.8-flash"),
    )

    summary = build_summary(
        COVID_QUERY, COVID_RESULTS, COVID_TABLES, total_results=1
    )
    bogus = [
        c for c in summary["citations"] if c.get("document_id") == "doc-bogus"
    ]
    assert bogus == []


def test_citations_deduplicated_and_word_boundary(monkeypatch, full_doc_evidence):
    """Citations with duplicate (document_id, chunk_id/table_id) are deduped
    and quote snippets never cut mid-word."""
    dupe_summary = dict(MODEL_SUMMARY)
    dupe_summary["citations"] = list(MODEL_SUMMARY["citations"]) + [
        dict(MODEL_SUMMARY["citations"][0])  # exact duplicate
    ]

    class _Response:
        text = json.dumps(dupe_summary)

    monkeypatch.setattr(
        "search.search_summarizer.get_document_chunks",
        lambda document_ids, limit_per_document=None: {
            document_ids[0]: full_doc_evidence[document_ids[0]]["chunks"]
        } if document_ids and document_ids[0] in full_doc_evidence else {},
    )
    monkeypatch.setattr(
        "search.search_summarizer.get_document_tables",
        lambda document_ids: {
            document_ids[0]: full_doc_evidence[document_ids[0]]["tables"]
        } if document_ids and document_ids[0] in full_doc_evidence else {},
    )
    monkeypatch.setattr(
        "search.search_summarizer._generate_with_groq",
        lambda prompt, **_: (_ for _ in ()).throw(RuntimeError("groq unavailable")),
    )
    monkeypatch.setattr(
        "search.search_summarizer._run_with_timeout",
        lambda client, model, contents: (_Response(), "gemini-3.8-flash"),
    )

    summary = build_summary(
        COVID_QUERY, COVID_RESULTS, COVID_TABLES, total_results=1
    )
    ids = [
        (c.get("document_id"), c.get("chunk_id"), c.get("table_id"))
        for c in summary["citations"]
    ]
    assert len(ids) == len(set(ids)), "duplicate citations not removed"

    # No snippet ends mid-word.
    for c in summary["citations"]:
        snippet = c.get("quote_snippet") or ""
        if snippet:
            last_char = snippet[-1]
            assert last_char.isalnum() or last_char in ".,)%]\"'"


def test_summary_empty_results_returns_no_results_status():
    summary = build_summary(COVID_QUERY, [], [], total_results=0)
    assert summary["status"] == STATUS_NO_RESULTS
    assert summary["model_used"] is None
    assert "No documents were retrieved" in summary["executive_synthesis"]
    assert summary["citations"] == []
    assert isinstance(summary, dict)


def test_summary_model_failure_falls_back_to_smart_extractive(
    monkeypatch, full_doc_evidence
):
    monkeypatch.setattr(
        "search.search_summarizer.get_document_chunks",
        lambda document_ids, limit_per_document=None: {
            document_ids[0]: full_doc_evidence[document_ids[0]]["chunks"]
        } if document_ids and document_ids[0] in full_doc_evidence else {},
    )
    monkeypatch.setattr(
        "search.search_summarizer.get_document_tables",
        lambda document_ids: {
            document_ids[0]: full_doc_evidence[document_ids[0]]["tables"]
        } if document_ids and document_ids[0] in full_doc_evidence else {},
    )
    monkeypatch.setattr(
        "search.search_summarizer._generate_with_groq",
        lambda prompt, **_: (_ for _ in ()).throw(RuntimeError("groq unavailable")),
    )
    monkeypatch.setattr(
        "search.search_summarizer._run_with_timeout",
        lambda client, model, contents: (_ for _ in ()).throw(
            RuntimeError("model exploded")
        ),
    )

    summary = build_summary(
        COVID_QUERY, COVID_RESULTS, COVID_TABLES, total_results=1
    )

    assert summary["status"] == STATUS_EXTRACTIVE
    assert summary["model_used"] is None
    # Smart extractive uses full numbers from full-document content.
    assert "5,090,977" in summary["key_findings_methods_quantitative_highlights"]
    assert "2,025,878" in summary["key_findings_methods_quantitative_highlights"]
    assert "329,757" in summary["key_findings_methods_quantitative_highlights"]
    # Limitations grounded in document text, not generic boilerplate.
    assert "2020" in summary["research_gaps_limitations"]
    assert "early-pandemic" in summary["research_gaps_limitations"]
    assert "No retrieved passage reports a control" in summary["research_gaps_limitations"]
    assert "Gaps below are structural observations" not in summary["research_gaps_limitations"]
    # Concrete directions.
    assert "multivariable" in summary["actionable_research_directions"].lower() or "Extend" in summary["actionable_research_directions"]

    for citation in summary["citations"]:
        assert citation["document_id"] in {"doc-india-1"}
        snippet = citation.get("quote_snippet") or ""
        if snippet:
            assert not snippet.endswith(("1,", "00", "97"))


def test_summary_unconfigured_model_falls_back_to_extractive(monkeypatch, full_doc_evidence):
    import search.search_summarizer as summarizer

    original_key = summarizer.API_KEY
    original_groq_key = summarizer.GROQ_API_KEY
    summarizer.API_KEY = None
    summarizer.GROQ_API_KEY = None
    try:
        monkeypatch.setattr(
            "search.search_summarizer.get_document_chunks",
            lambda document_ids, limit_per_document=None: {
                document_ids[0]: full_doc_evidence[document_ids[0]]["chunks"]
            } if document_ids and document_ids[0] in full_doc_evidence else {},
        )
        monkeypatch.setattr(
            "search.search_summarizer.get_document_tables",
            lambda document_ids: {
                document_ids[0]: full_doc_evidence[document_ids[0]]["tables"]
            } if document_ids and document_ids[0] in full_doc_evidence else {},
        )
        summary = build_summary(
            COVID_QUERY, COVID_RESULTS, COVID_TABLES, total_results=1
        )
        assert summary["status"] == STATUS_EXTRACTIVE
        assert summary["model_used"] is None
        assert len(summary["executive_synthesis"]) > 0
        assert len(summary["citations"]) > 0
    finally:
        summarizer.API_KEY = original_key
        summarizer.GROQ_API_KEY = original_groq_key


def test_build_evidence_context_includes_full_chunks(full_doc_evidence):
    """build_evidence_context should surface full-document chunks and tables."""
    # Simulate document_evidence already loaded; build_evidence_context reads it.
    context, sources = build_evidence_context(
        COVID_RESULTS, COVID_TABLES, full_doc_evidence
    )
    assert "5,090,977" in context
    assert "Maharashtra" in context
    assert "chunk-full-1-5" in context  # Discussion/limitations chunk
    assert "tbl-full-1-1" in context
    assert sources["documents"]["doc-india-1"]["title"].startswith("Impact")


def test_summary_response_shape_matches_schema():
    summary = build_summary(COVID_QUERY, [], [], total_results=0)
    expected_keys = {
        "status",
        "model_used",
        "executive_synthesis",
        "key_findings_methods_quantitative_highlights",
        "research_gaps_limitations",
        "actionable_research_directions",
        "citations",
    }
    assert expected_keys.issubset(summary.keys())
    for citation in summary["citations"]:
        assert {"document_id", "chunk_id", "table_id", "quote_snippet"} & set(
            citation.keys()
        )


# ---------------------------------------------------------------------------
# Groq provider tests
# ---------------------------------------------------------------------------


def test_groq_primary_path_when_key_set(monkeypatch, full_doc_evidence, groq_response):
    """When GROQ_API_KEY is present, Groq is the primary provider and its
    result is used without calling Gemini."""
    # This unit test mocks the HTTP call, so use a placeholder configuration
    # key and never make an external request.
    monkeypatch.setattr(summarizer, "GROQ_API_KEY", "test-groq-key")
    monkeypatch.setattr(summarizer, "GROQ_KEY_POOL", KeyPool(["test-groq-key"]))
    monkeypatch.setattr(
        "search.search_summarizer.get_document_chunks",
        lambda document_ids, limit_per_document=None: {
            document_ids[0]: full_doc_evidence[document_ids[0]]["chunks"]
        } if document_ids and document_ids[0] in full_doc_evidence else {},
    )
    monkeypatch.setattr(
        "search.search_summarizer.get_document_tables",
        lambda document_ids: {
            document_ids[0]: full_doc_evidence[document_ids[0]]["tables"]
        } if document_ids and document_ids[0] in full_doc_evidence else {},
    )
    monkeypatch.setattr(
        "search.search_summarizer._generate_with_groq",
        lambda prompt, **_: groq_response,
    )
    # Gemini should NOT be called.
    monkeypatch.setattr(
        "search.search_summarizer._run_with_timeout",
        lambda client, model, contents: (_ for _ in ()).throw(
            RuntimeError("gemini should not be called")
        ),
    )

    summary = build_summary(
        COVID_QUERY, COVID_RESULTS, COVID_TABLES, total_results=1
    )
    assert summary["status"] == STATUS_GENERATED
    assert summary["model_used"] == "openai/gpt-oss-120b"
    assert "5,090,977" in summary["key_findings_methods_quantitative_highlights"]


def test_groq_to_gemini_fallback_on_429(monkeypatch, full_doc_evidence, model_response):
    """When Groq fails (e.g. 429), fall back to Gemini secondary."""
    monkeypatch.setattr(
        "search.search_summarizer.get_document_chunks",
        lambda document_ids, limit_per_document=None: {
            document_ids[0]: full_doc_evidence[document_ids[0]]["chunks"]
        } if document_ids and document_ids[0] in full_doc_evidence else {},
    )
    monkeypatch.setattr(
        "search.search_summarizer.get_document_tables",
        lambda document_ids: {
            document_ids[0]: full_doc_evidence[document_ids[0]]["tables"]
        } if document_ids and document_ids[0] in full_doc_evidence else {},
    )
    monkeypatch.setattr(
        "search.search_summarizer._generate_with_groq",
        lambda prompt, **_: (_ for _ in ()).throw(RuntimeError("429 rate limited")),
    )
    monkeypatch.setattr(
        "search.search_summarizer._run_with_timeout",
        lambda client, model, contents: model_response,
    )

    summary = build_summary(
        COVID_QUERY, COVID_RESULTS, COVID_TABLES, total_results=1
    )
    assert summary["status"] == STATUS_GENERATED
    assert summary["model_used"] == "gemini-3.8-flash"


def test_both_providers_fail_falls_to_extractive(
    monkeypatch, full_doc_evidence
):
    """When both Groq and Gemini fail, fall back to extractive."""
    monkeypatch.setattr(
        "search.search_summarizer.get_document_chunks",
        lambda document_ids, limit_per_document=None: {
            document_ids[0]: full_doc_evidence[document_ids[0]]["chunks"]
        } if document_ids and document_ids[0] in full_doc_evidence else {},
    )
    monkeypatch.setattr(
        "search.search_summarizer.get_document_tables",
        lambda document_ids: {
            document_ids[0]: full_doc_evidence[document_ids[0]]["tables"]
        } if document_ids and document_ids[0] in full_doc_evidence else {},
    )
    monkeypatch.setattr(
        "search.search_summarizer._generate_with_groq",
        lambda prompt, **_: (_ for _ in ()).throw(RuntimeError("groq down")),
    )
    monkeypatch.setattr(
        "search.search_summarizer._run_with_timeout",
        lambda client, model, contents: (_ for _ in ()).throw(
            RuntimeError("gemini down")
        ),
    )

    summary = build_summary(
        COVID_QUERY, COVID_RESULTS, COVID_TABLES, total_results=1
    )
    assert summary["status"] == STATUS_EXTRACTIVE
    assert summary["model_used"] is None
    assert "5,090,977" in summary["key_findings_methods_quantitative_highlights"]


# ---------------------------------------------------------------------------
# New tests for upgraded architecture
# ---------------------------------------------------------------------------

REFERENCE_CHUNKS_DOC1 = [
    {
        "chunk_id": "chunk-ref-1-1",
        "chunk_index": 1,
        "section_chunk_index": 1,
        "section_title": "Abstract",
        "parent_section_title": None,
        "page_start": 1,
        "page_end": 1,
        "content": (
            "This study analyses the impact of COVID-19 in India using "
            "confirmed, recovered, and death case data."
        ),
        "character_count": 120,
        "source_spans": [],
    },
    {
        "chunk_id": "chunk-ref-1-2",
        "chunk_index": 2,
        "section_chunk_index": 1,
        "section_title": "References",
        "parent_section_title": None,
        "page_start": 20,
        "page_end": 25,
        "content": (
            "1. Smith et al. (2020). COVID-19 epidemiology. Journal of "
            "Medicine, 45(2), 100-110. 2. Jones et al. (2021). "
            "Pandemic response. Lancet, 397(10280), 200-210."
        ),
        "character_count": 200,
        "source_spans": [],
    },
]

REFERENCE_EVIDENCE = {
    "doc-india-1": {
        "chunks": list(REFERENCE_CHUNKS_DOC1),
        "tables": [],
    },
}


def test_always_includes_early_core_chunks():
    """Abstract/introduction chunks must always be retained, even when
    query-relevant chunks would otherwise fill the budget."""
    selected = _select_chunks_for_document(
        FULL_CHUNKS_DOC1, _query_terms("Maharashtra burden"),
        max_chars=800, max_chunks=10,
    )
    section_titles = [c.get("section_title") for c in selected]
    assert "Abstract" in section_titles
    assert "Introduction" in section_titles


def test_skips_reference_sections_when_tight(monkeypatch):
    """Reference/bibliography sections should be deprioritized and skipped
    when the context budget is tight."""
    selected = _select_chunks_for_document(
        REFERENCE_CHUNKS_DOC1, _query_terms("covid"),
        max_chars=150, max_chunks=10,
    )
    section_titles = [c.get("section_title") for c in selected]
    assert "Abstract" in section_titles
    # References section should not be included when budget is tight.
    assert "References" not in section_titles


def test_no_unavailable_when_llm_fails_and_results_exist(
    monkeypatch, full_doc_evidence
):
    """When total_results > 0 and the LLM fails, status must be 'extractive',
    never 'unavailable'."""
    monkeypatch.setattr(
        "search.search_summarizer.get_document_chunks",
        lambda document_ids, limit_per_document=None: {
            document_ids[0]: full_doc_evidence[document_ids[0]]["chunks"]
        } if document_ids and document_ids[0] in full_doc_evidence else {},
    )
    monkeypatch.setattr(
        "search.search_summarizer.get_document_tables",
        lambda document_ids: {
            document_ids[0]: full_doc_evidence[document_ids[0]]["tables"]
        } if document_ids and document_ids[0] in full_doc_evidence else {},
    )
    monkeypatch.setattr(
        "search.search_summarizer._generate_with_groq",
        lambda prompt, **_: (_ for _ in ()).throw(RuntimeError("groq unavailable")),
    )
    monkeypatch.setattr(
        "search.search_summarizer._run_with_timeout",
        lambda client, model, contents: (_ for _ in ()).throw(
            RuntimeError("model exploded")
        ),
    )

    summary = build_summary(
        COVID_QUERY, COVID_RESULTS, COVID_TABLES, total_results=1
    )
    assert summary["status"] == STATUS_EXTRACTIVE
    assert summary["status"] != STATUS_UNAVAILABLE


def test_unavailable_only_when_summarization_disabled(monkeypatch):
    """status 'unavailable' should only appear when SUMMARIZATION_ENABLED=false."""
    import search.search_summarizer as summarizer

    original_enabled = summarizer.SUMMARIZATION_ENABLED
    summarizer.SUMMARIZATION_ENABLED = False
    try:
        summary = build_summary(
            COVID_QUERY, COVID_RESULTS, COVID_TABLES, total_results=1
        )
        assert summary["status"] == STATUS_UNAVAILABLE
    finally:
        summarizer.SUMMARIZATION_ENABLED = original_enabled


def test_two_stage_extractive_produces_all_sections(
    monkeypatch, full_doc_evidence
):
    """Extractive fallback must produce all four substantive sections with
    real content (no boilerplate filler)."""
    monkeypatch.setattr(
        "search.search_summarizer.get_document_chunks",
        lambda document_ids, limit_per_document=None: {
            document_ids[0]: full_doc_evidence[document_ids[0]]["chunks"]
        } if document_ids and document_ids[0] in full_doc_evidence else {},
    )
    monkeypatch.setattr(
        "search.search_summarizer.get_document_tables",
        lambda document_ids: {
            document_ids[0]: full_doc_evidence[document_ids[0]]["tables"]
        } if document_ids and document_ids[0] in full_doc_evidence else {},
    )
    monkeypatch.setattr(
        "search.search_summarizer._generate_with_groq",
        lambda prompt, **_: (_ for _ in ()).throw(RuntimeError("groq unavailable")),
    )
    monkeypatch.setattr(
        "search.search_summarizer._run_with_timeout",
        lambda client, model, contents: (_ for _ in ()).throw(
            RuntimeError("model down")
        ),
    )

    summary = build_summary(
        COVID_QUERY, COVID_RESULTS, COVID_TABLES, total_results=1
    )

    assert summary["status"] == STATUS_EXTRACTIVE
    assert len(summary["executive_synthesis"]) > 0
    assert len(summary["key_findings_methods_quantitative_highlights"]) > 0
    assert len(summary["research_gaps_limitations"]) > 0
    assert len(summary["actionable_research_directions"]) > 0
    assert "Gaps below are structural observations" not in (
        summary["research_gaps_limitations"]
    )
    assert "Not supported by the retrieved evidence" not in (
        summary["research_gaps_limitations"]
    )
