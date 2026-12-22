
from retrieval.reranker import (
    _build_document_text,
    _build_passage_text,
    _build_table_text,
    rerank_chunks,
)
from retrieval.pipeline import get_original_passages


def test_build_passage_text_dehyphenates_and_bounds_length():
    candidate = {
        "title": "Cross-Lingual Dysarthria Study",
        "parent_section_title": "Methods",
        "section_title": "Methods",
        "content": "We evaluate multi-\nlingual speech representations. "
        + ("word " * 500),
    }

    text = _build_passage_text(candidate)

    assert "multilingual speech" in text
    assert text.count("Methods") == 1
    assert len(text) < 1900


def test_build_table_text_strips_duplicate_metadata_and_handles_list_footnotes():
    candidate = {
        "title": "Parkinson Biomarkers",
        "section_title": "Results",
        "table_title": "Classification Accuracy",
        "column_headers": ["Model", "ACC (%)"],
        "table_text": (
            "Table title: Classification Accuracy\n"
            "Section: Results\n"
            "Extraction method: pymupdf_find_tables\n"
            "Column headers: Model | ACC (%)\n"
            "Table data:\n"
            "XGBoost | [empty] | 88.5%\n"
        ),
        "footnotes": [
            "MCC denotes Matthews correlation coefficient."
        ],
    }

    text = _build_table_text(candidate)

    assert text.count("Table title: Classification Accuracy") == 1
    assert "Extraction method" not in text
    assert "[empty]" not in text
    assert "XGBoost | 88.5%" in text
    assert "Matthews correlation coefficient" in text


def test_build_document_text_uses_abstract_or_fallback():
    with_abs = _build_document_text({
        "title": "Healthcare ML",
        "abstract": "We apply deep learning to clinical triage.",
    })

    assert "Paper title: Healthcare ML" in with_abs
    assert (
        "Abstract: We apply deep learning to clinical triage."
        in with_abs
    )

    with_fallback = _build_document_text({
        "title": "Speech Biomarkers",
        "abstract": "",
        "summary_fallback": "Motor speech disorders are early markers.",
    })

    assert (
        "Abstract: Motor speech disorders are early markers."
        in with_fallback
    )


def test_reranker_skips_invalid_candidates_before_applying_top_k(monkeypatch):
    """Invalid candidates must not consume the cross-encoder candidate limit."""

    scored_pairs = []

    class FakeModel:
        def predict(
            self,
            pairs,
            batch_size,
            show_progress_bar,
            convert_to_numpy,
        ):
            scored_pairs.extend(pairs)

            # Give the second valid candidate a higher score.
            return [1.5, 3.5]

    monkeypatch.setattr(
        "retrieval.reranker._get_model",
        lambda: FakeModel(),
    )

    candidates = [
        {
            "chunk_id": "invalid-1",
            "content": "",
        },
        {
            "chunk_id": "valid-1",
            "document_id": "doc-1",
            "title": "Speech Recognition",
            "section_title": "Results",
            "content": "The proposed model improves speech recognition.",
        },
        None,
        {
            "chunk_id": "invalid-2",
            "content": None,
        },
        {
            "chunk_id": "valid-2",
            "document_id": "doc-2",
            "title": "Speech Classification",
            "section_title": "Experiments",
            "content": "The classifier achieves higher accuracy.",
        },
        {
            "chunk_id": "valid-3",
            "document_id": "doc-3",
            "title": "Speech Detection",
            "section_title": "Results",
            "content": "This candidate must not be scored because top_k is 2.",
        },
    ]

    ranked = rerank_chunks(
        query="speech recognition accuracy",
        candidates=candidates,
        top_k=2,
    )

    # Both valid candidates must be scored despite invalid candidates
    # appearing before and between them.
    assert len(scored_pairs) == 2
    assert len(ranked) == 2

    # The third valid candidate must not be scored.
    assert [candidate["chunk_id"] for candidate in ranked] == [
        "valid-2",
        "valid-1",
    ]

    assert "valid-3" not in [
        candidate["chunk_id"] for candidate in ranked
    ]


def test_reranker_preserves_metadata_and_does_not_mutate_candidates(
    monkeypatch,
):
    """Reranking must preserve retrieval provenance and original dictionaries."""

    class FakeModel:
        def predict(
            self,
            pairs,
            batch_size,
            show_progress_bar,
            convert_to_numpy,
        ):
            return [2.75]

    monkeypatch.setattr(
        "retrieval.reranker._get_model",
        lambda: FakeModel(),
    )

    original_candidate = {
        "chunk_id": "chunk-123",
        "document_id": "document-456",
        "title": "Clinical Speech Analysis",
        "section_title": "Results",
        "content": "The model improves clinical speech classification.",
        "semantic_rank": 2,
        "lexical_rank": 4,
        "hybrid_rank": 1,
        "hybrid_score": 0.032,
        "similarity_score": 0.81,
        "relevance_score": 0.92,
        "lexical_match_count": 3,
        "lexical_coverage": 0.75,
        "source_spans": [
            {
                "page_number": 3,
                "page_text_start": 100,
                "page_text_end": 180,
            }
        ],
    }

    original_snapshot = {
        **original_candidate,
        "source_spans": [
            dict(span) for span in original_candidate["source_spans"]
        ],
    }

    ranked = rerank_chunks(
        query="clinical speech classification",
        candidates=[original_candidate],
        top_k=5,
    )

    assert len(ranked) == 1

    result = ranked[0]

    # Cross-encoder fields are added.
    assert result["reranker_score"] == 2.75
    assert result["reranker_rank"] == 1
    assert result["ranking_stage"] == "cross_encoder"

    # Retrieval metadata is preserved.
    assert result["chunk_id"] == "chunk-123"
    assert result["document_id"] == "document-456"
    assert result["semantic_rank"] == 2
    assert result["lexical_rank"] == 4
    assert result["hybrid_rank"] == 1
    assert result["hybrid_score"] == 0.032
    assert result["similarity_score"] == 0.81
    assert result["relevance_score"] == 0.92
    assert result["lexical_match_count"] == 3
    assert result["lexical_coverage"] == 0.75
    assert result["source_spans"] == original_snapshot["source_spans"]

    # Original candidate must not be modified.
    assert original_candidate == original_snapshot
    assert "reranker_score" not in original_candidate
    assert "reranker_rank" not in original_candidate


def test_get_original_passages_deduplicates_overlaps_and_drops_tiny_fragments():
    page_text = (
        "Tiny\n"
        + ("A" * 100)
        + " first substantive scientific finding in paragraph one.\n"
        + ("B" * 100)
        + " second distinct scientific finding in paragraph two.\n"
    )

    original_pages = {
        ("doc-1", 1): {
            "page_number": 1,
            "content": page_text,
        }
    }

    # Simulate two adjacent overlapping chunks and a tiny table-split fragment.
    chunks = [
        {
            "chunk_id": "c1",
            "document_id": "doc-1",
            "chunk_index": 1,
            "page_start": 1,
            "page_end": 1,
            "reranker_score": 4.0,
            "source_spans": [
                {
                    "page_number": 1,
                    "page_text_start": 0,
                    "page_text_end": 4,
                },
                {
                    "page_number": 1,
                    "page_text_start": 10,
                    "page_text_end": 160,
                },
            ],
        },
        {
            "chunk_id": "c2",
            "document_id": "doc-1",
            "chunk_index": 2,
            "page_start": 1,
            "page_end": 1,
            "reranker_score": 2.0,
            "source_spans": [
                {
                    "page_number": 1,
                    "page_text_start": 20,
                    "page_text_end": 170,
                },
            ],
        },
        {
            "chunk_id": "c3",
            "document_id": "doc-1",
            "chunk_index": 3,
            "page_start": 1,
            "page_end": 1,
            "reranker_score": 1.0,
            "source_spans": [
                {
                    "page_number": 1,
                    "page_text_start": 170,
                    "page_text_end": len(page_text),
                },
            ],
        },
    ]

    passages = get_original_passages(chunks, original_pages)

    # c1 keeps only the long substantive range (not "Tiny").
    # c2 is deduplicated because it heavily overlaps c1.
    # c3 is kept as a distinct passage.
    chunk_ids = [passage["chunk_id"] for passage in passages]

    assert chunk_ids == ["c1", "c3"]
    assert passages[0]["content"] == page_text[10:160]
