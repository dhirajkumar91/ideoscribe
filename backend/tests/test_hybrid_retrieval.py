
from unittest.mock import patch

import pytest

from langchain_core.documents import Document

from retrieval.candidates import search_document_content
from retrieval.fusion import diversify_chunks_by_document, reciprocal_rank_fusion
from retrieval.retrievers import HybridRetriever


def search_documents(query, limit=10):
    """Chunk-level hybrid search through the LangChain retriever."""
    return HybridRetriever(collection="chunks", k=limit).search(query)


@pytest.fixture(autouse=True)
def _disable_environment_configured_figure_search(monkeypatch):
    """These tests cover text/table retrieval and have no database fixture."""
    monkeypatch.setattr("retrieval.candidates.FIGURE_SEARCH_ENABLED", False)


def test_empty_query():
    with pytest.raises(ValueError, match="Search query cannot be empty"):
        search_documents("")


def test_whitespace_query():
    with pytest.raises(ValueError, match="Search query cannot be empty"):
        search_documents("   ")


@patch("retrieval.retrievers.lexical_search")
@patch("retrieval.retrievers.semantic_search")
@patch("retrieval.retrievers.embed_query")
def test_search_documents(
    mock_embedding,
    mock_semantic_search,
    mock_lexical_search,
):
    query = "deep learning for brain tumor detection"

    mock_embedding.return_value = [0.1] * 768

    mock_semantic_search.return_value = [
        {
            "chunk_id": "chunk-1",
            "document_id": "doc-1",
            "title": "Brain Tumor Detection Using Deep Learning",
            "similarity_score": 0.85,
        }
    ]

    mock_lexical_search.return_value = [
        {
            "chunk_id": "chunk-1",
            "document_id": "doc-1",
            "title": "Brain Tumor Detection Using Deep Learning",
            "lexical_score": 4.2,
        }
    ]

    results = search_documents(query, limit=5)

    mock_embedding.assert_called_once_with(query)

    mock_semantic_search.assert_called_once_with(
        query_embedding=[0.1] * 768,
        limit=50,
    )

    mock_lexical_search.assert_called_once_with(
        query=query,
        limit=50,
    )

    assert len(results) == 1
    assert results[0]["title"] == (
        "Brain Tumor Detection Using Deep Learning"
    )
    assert results[0]["similarity_score"] == 0.85
    assert results[0]["semantic_rank"] == 1
    assert results[0]["lexical_rank"] == 1
    assert results[0]["hybrid_rank"] == 1


@patch("retrieval.retrievers.lexical_search")
@patch("retrieval.retrievers.semantic_search")
@patch("retrieval.retrievers.embed_query")
def test_search_documents_no_results(
    mock_embedding,
    mock_semantic_search,
    mock_lexical_search,
):
    mock_embedding.return_value = [0.1] * 768
    mock_semantic_search.return_value = []
    mock_lexical_search.return_value = []

    results = search_documents(
        "quantum computing in medicine"
    )

    mock_semantic_search.assert_called_once_with(
        query_embedding=[0.1] * 768,
        limit=50,
    )

    mock_lexical_search.assert_called_once_with(
        query="quantum computing in medicine",
        limit=50,
    )

    assert results == []


@patch("retrieval.retrievers.lexical_table_search")
@patch("retrieval.retrievers.semantic_table_search")
@patch("retrieval.retrievers.lexical_search")
@patch("retrieval.retrievers.semantic_search")
@patch("retrieval.retrievers.embed_query")
def test_search_document_content_returns_full_chunk_candidates_and_tables(
    mock_embedding,
    mock_semantic_search,
    mock_lexical_search,
    mock_table_search,
    mock_lexical_table_search,
):
    mock_embedding.return_value = [0.1] * 768

    mock_semantic_search.return_value = [
        {
            "chunk_id": f"c{i}",
            "document_id": "doc-a",
            "section_title": "Results",
            "content": (
                f"Substantive experimental finding paragraph number {i} "
                "with sufficient length."
            ),
            "similarity_score": 0.9 - i * 0.01,
        }
        for i in range(5)
    ] + [
        {
            "chunk_id": "c-b1",
            "document_id": "doc-b",
            "section_title": "Introduction",
            "content": (
                "Substantive introduction content for document B "
                "with sufficient detail."
            ),
            "similarity_score": 0.8,
        }
    ]

    mock_lexical_search.return_value = []

    mock_table_search.return_value = [
        {
            "table_id": "t1",
            "document_id": "doc-a",
            "similarity_score": 0.78,
        }
    ]

    mock_lexical_table_search.return_value = []

    output = search_document_content(
        "machine learning",
        chunk_limit=4,
        table_limit=5,
        max_chunks_per_document=2,
    )

    # All six evidence-filtered candidates should be returned.
    # Diversification happens later, after cross-encoder reranking.
    assert len(output["chunks"]) == 6

    assert [
        chunk["chunk_id"]
        for chunk in output["chunks"]
    ] == [
        "c0",
        "c1",
        "c2",
        "c3",
        "c4",
        "c-b1",
    ]

    doc_a_chunks = [
        chunk
        for chunk in output["chunks"]
        if chunk["document_id"] == "doc-a"
    ]

    assert len(doc_a_chunks) == 5

    doc_b_chunks = [
        chunk
        for chunk in output["chunks"]
        if chunk["document_id"] == "doc-b"
    ]

    assert len(doc_b_chunks) == 1

    # Table candidates should still be returned.
    assert len(output["tables"]) == 1
    assert output["tables"][0]["table_id"] == "t1"


def test_reciprocal_rank_fusion_combines_ranks():
    sem = [
        {"chunk_id": "c1", "similarity_score": 0.9},
        {"chunk_id": "c2", "similarity_score": 0.8},
    ]

    lex = [
        {"chunk_id": "c2", "lexical_score": 5.0},
        {"chunk_id": "c3", "lexical_score": 4.0},
    ]

    fused = reciprocal_rank_fusion(
        sem,
        lex,
        limit=10,
    )

    assert fused[0]["chunk_id"] == "c2"
    assert fused[0]["semantic_rank"] == 2
    assert fused[0]["lexical_rank"] == 1
    assert fused[0]["hybrid_rank"] == 1


def test_diversify_chunks_by_document_round_robin():
    chunks = [
        {"chunk_id": "a1", "document_id": "a"},
        {"chunk_id": "a2", "document_id": "a"},
        {"chunk_id": "a3", "document_id": "a"},
        {"chunk_id": "b1", "document_id": "b"},
    ]

    diversified = diversify_chunks_by_document(
        chunks,
        limit=3,
        max_per_document=2,
    )

    assert [
        chunk["chunk_id"]
        for chunk in diversified
    ] == [
        "a1",
        "b1",
        "a2",
    ]


@patch("retrieval.retrievers.lexical_table_search")
@patch("retrieval.retrievers.semantic_table_search")
@patch("retrieval.retrievers.lexical_search")
@patch("retrieval.retrievers.semantic_search")
@patch("retrieval.retrievers.embed_query")
def test_non_evidentiary_chunks_filtered_before_diversification(
    mock_embedding,
    mock_semantic_search,
    mock_lexical_search,
    mock_table_search,
    mock_lexical_table_search,
):
    mock_embedding.return_value = [0.1] * 768

    mock_semantic_search.return_value = [
        {
            "chunk_id": "admin-1",
            "document_id": "doc-a",
            "section_title": "Authorship contribution",
            "content": (
                "Alice: methodology, software, writing - review & editing, "
                "supervision."
            ),
            "similarity_score": 0.95,
        },
        {
            "chunk_id": "ev-1",
            "document_id": "doc-a",
            "section_title": "Results",
            "content": (
                "Machine learning classifier achieved 92% accuracy "
                "on patient speech recordings."
            ),
            "similarity_score": 0.88,
        },
        {
            "chunk_id": "ev-2",
            "document_id": "doc-a",
            "section_title": "Discussion",
            "content": (
                "Cross-lingual acoustic features generalized reliably "
                "across all clinical cohorts."
            ),
            "similarity_score": 0.85,
        },
    ]

    mock_lexical_search.return_value = []
    mock_table_search.return_value = []
    mock_lexical_table_search.return_value = []

    output = search_document_content(
        "machine learning patient speech",
        chunk_limit=10,
        table_limit=5,
        max_chunks_per_document=2,
    )

    # Non-evidentiary content must be removed before candidates
    # reach the reranking stage.
    assert [
        chunk["chunk_id"]
        for chunk in output["chunks"]
    ] == [
        "ev-1",
        "ev-2",
    ]


@patch("retrieval.retrievers.lexical_search")
@patch("retrieval.retrievers.semantic_search")
@patch("retrieval.retrievers.embed_query")
def test_hybrid_retriever_langchain_invoke_returns_documents(
    mock_embedding,
    mock_semantic_search,
    mock_lexical_search,
):
    mock_embedding.return_value = [0.2] * 768
    mock_semantic_search.return_value = [
        {"chunk_id": "c1", "document_id": "d1", "content": "Alpha passage.",
         "similarity_score": 0.9},
        {"chunk_id": "c2", "document_id": "d2", "content": "Beta passage.",
         "similarity_score": 0.8},
    ]
    mock_lexical_search.return_value = [
        {"chunk_id": "c2", "document_id": "d2", "content": "Beta passage.",
         "lexical_score": 3.0},
    ]

    documents = HybridRetriever(k=5).invoke("langchain hybrid query")

    assert all(isinstance(document, Document) for document in documents)
    # c2 is found by both methods, so RRF ranks it first.
    assert [document.id for document in documents] == ["c2", "c1"]
    assert documents[0].page_content == "Beta passage."
    assert documents[0].metadata["semantic_rank"] == 2
    assert documents[0].metadata["lexical_rank"] == 1
    assert documents[0].metadata["hybrid_rank"] == 1
