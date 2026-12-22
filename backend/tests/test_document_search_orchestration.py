
from unittest.mock import Mock, call, patch

from retrieval.pipeline import search_research_papers
from retrieval.fusion import diversify_chunks_by_document


def test_cross_encoder_reranking_happens_before_diversification():
    """
    Verify that document diversification receives candidates in
    cross-encoder ranking order, not their original retrieval order.
    """

    retrieved_candidates = [
        {
            "chunk_id": "a1",
            "document_id": "doc-a",
            "chunk_index": 1,
            "title": "Document A",
            "content": "Evidence from document A, passage one.",
            "similarity_score": 0.95,
        },
        {
            "chunk_id": "a2",
            "document_id": "doc-a",
            "chunk_index": 2,
            "title": "Document A",
            "content": "Evidence from document A, passage two.",
            "similarity_score": 0.90,
        },
        {
            "chunk_id": "b1",
            "document_id": "doc-b",
            "chunk_index": 1,
            "title": "Document B",
            "content": "Evidence from document B, passage one.",
            "similarity_score": 0.80,
        },
        {
            "chunk_id": "b2",
            "document_id": "doc-b",
            "chunk_index": 2,
            "title": "Document B",
            "content": "Evidence from document B, passage two.",
            "similarity_score": 0.75,
        },
    ]

    # Simulate the cross-encoder changing the retrieval order.
    reranked_candidates = [
        {**retrieved_candidates[2], "reranker_score": 10.0, "reranker_rank": 1},
        {**retrieved_candidates[0], "reranker_score": 9.0, "reranker_rank": 2},
        {**retrieved_candidates[3], "reranker_score": 8.0, "reranker_rank": 3},
        {**retrieved_candidates[1], "reranker_score": 7.0, "reranker_rank": 4},
    ]

    event_order = Mock()

    def rerank_side_effect(query, candidates, top_k):
        assert candidates == retrieved_candidates
        return reranked_candidates

    with (
        patch(
            "retrieval.pipeline.search_document_content",
            return_value={
                "chunks": retrieved_candidates,
                "tables": [],
            },
        ),
        patch(
            "retrieval.pipeline.rerank_chunks",
        ) as mock_rerank,
        patch(
            "retrieval.pipeline.rerank_tables",
            return_value=[],
        ),
        patch(
            "retrieval.pipeline.rerank_documents",
            return_value=[
                {"document_id": "doc-b", "document_header_reranker_score": 5.0},
                {"document_id": "doc-a", "document_header_reranker_score": 4.0},
            ],
        ),
        patch(
            "retrieval.pipeline.get_document_summary_fallbacks",
            return_value={},
        ),
        patch(
            "retrieval.pipeline.diversify_chunks_by_document",
            wraps=diversify_chunks_by_document,
        ) as mock_diversify,
        patch(
            "retrieval.pipeline.get_original_pages_for_chunks",
            return_value={},
        ),
    ):
        mock_rerank.side_effect = rerank_side_effect

        # Track the order of the two important pipeline operations.
        event_order.attach_mock(mock_rerank, "rerank")
        event_order.attach_mock(mock_diversify, "diversify")

        result = search_research_papers(
            query="machine learning research",
            limit=10,
            chunk_pool_size=2,
            passages_per_document=2,
            table_pool_size=5,
            tables_per_document=2,
        )

    # 1. Cross-encoder must receive the original retrieval candidates.
    mock_rerank.assert_called_once_with(
        query="machine learning research",
        candidates=retrieved_candidates,
        top_k=50,
    )

    # 2. Diversification must receive the cross-encoder's reordered output.
    mock_diversify.assert_called_once_with(
        chunks=reranked_candidates,
        limit=2,
        max_per_document=3,
    )

    # 3. Verify execution order.
    assert [
        operation[0]
        for operation in event_order.mock_calls
    ] == [
        "rerank",
        "diversify",
    ]

    # 4. The diversified candidates should be B1 and A1.
    # B1 ranks first after cross-encoder scoring.
    assert [
        document["document_id"]
        for document in result["results"]
    ] == [
        "doc-b",
        "doc-a",
    ]

    assert [
        document["title"]
        for document in result["results"]
    ] == [
        "Document B",
        "Document A",
    ]

    # Each document should contribute one selected chunk.
    assert [
        document["retrieved_chunk_count"]
        for document in result["results"]
    ] == [
        1,
        1,
    ]

    assert result["relevant_tables"] == []
