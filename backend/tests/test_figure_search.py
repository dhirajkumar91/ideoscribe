"""Figures in search results: gating, cited figures, serialization."""

from unittest.mock import patch

from api.routes.figures import serialize_figure
from database.figure_repository import lexical_figure_search
from search.document_search_service import search_research_papers
from search.relevance_gating import has_visual_intent, is_relevant_figure


def _figure(figure_id, document_id="doc-a", number=1, **extra):
    return {
        "content_type": "figure",
        "figure_id": figure_id,
        "document_id": document_id,
        "figure_index": number,
        "figure_number": number,
        "page_number": 3,
        "figure_type": "line_chart",
        "caption": f"Figure {number}: Accuracy over epochs",
        "referenced_by": [],
        "search_text": "Figure 1 (line chart) ...",
        "image_width": 800,
        "image_height": 500,
        **extra,
    }


# ------------------------------------------------------------------ gating


def test_figure_from_unqualified_document_is_rejected():
    figure = _figure("f1", figure_reranker_score=3.0, similarity_score=0.9)
    assert not is_relevant_figure(figure, {"doc-b"})


def test_figure_gate_mirrors_table_gate():
    strong = _figure("f1", figure_reranker_score=-2.0, similarity_score=0.6)
    lexical = _figure("f2", figure_reranker_score=-5.0, similarity_score=0.3, lexical_rank=1)
    weak = _figure("f3", figure_reranker_score=-8.0, similarity_score=0.5)
    unscored = _figure("f4", similarity_score=0.9)
    assert is_relevant_figure(strong, {"doc-a"})
    assert is_relevant_figure(lexical, {"doc-a"})
    assert not is_relevant_figure(weak, {"doc-a"})
    assert not is_relevant_figure(unscored, {"doc-a"})


def test_visual_intent_relaxes_the_gate():
    borderline = _figure("f1", figure_reranker_score=-6.2, similarity_score=0.58)
    assert not is_relevant_figure(borderline, {"doc-a"}, visual_intent=False)
    assert is_relevant_figure(borderline, {"doc-a"}, visual_intent=True)


def test_visual_intent_detection():
    assert has_visual_intent("architecture of fake news detection models")
    assert has_visual_intent("accuracy curves for BERT")
    assert not has_visual_intent("mercury pollution in gold mining")


def test_generic_figure_words_alone_do_not_query_the_database():
    # Only generic words: returns before any SQL is issued.
    assert lexical_figure_search("show figure chart") == []


# ----------------------------------------------------------- orchestration


CHUNKS = [
    {
        "chunk_id": "c1",
        "document_id": "doc-a",
        "chunk_index": 1,
        "title": "Learning curves",
        "content": "Accuracy rises with training data as shown in Fig. 4.",
        "similarity_score": 0.9,
    },
]


def _search(figures, passages, cited=None):
    reranked_figures = [
        {**figure, "figure_reranker_score": score}
        for figure, score in figures
    ]
    with (
        patch(
            "search.document_search_service.search_document_content",
            return_value={
                "chunks": CHUNKS,
                "tables": [],
                "figures": [figure for figure, _ in figures],
            },
        ),
        patch(
            "search.document_search_service.rerank_chunks",
            return_value=[{**CHUNKS[0], "reranker_score": 6.0, "reranker_rank": 1}],
        ),
        patch("search.document_search_service.rerank_tables", return_value=[]),
        patch("search.document_search_service.rerank_figures", return_value=reranked_figures),
        patch(
            "search.document_search_service.rerank_documents",
            return_value=[{"document_id": "doc-a", "document_header_reranker_score": 5.0}],
        ),
        patch("search.document_search_service.get_document_summary_fallbacks", return_value={}),
        patch("search.document_search_service.get_original_pages_for_chunks", return_value={}),
        patch("search.document_search_service.get_original_passages", return_value=passages),
        patch("search.document_search_service.filter_relevant_passages", side_effect=lambda p, limit: p[:limit]),
        patch("search.document_search_service.get_figures_by_number", return_value=cited or {}) as lookup,
    ):
        result = search_research_papers(
            query="learning curve accuracy",
            limit=5,
            figures_per_document=2,
        )
    return result, lookup


def test_relevant_figures_are_attached_to_their_paper():
    good = _figure("f1", similarity_score=0.7, lexical_rank=1)
    poor = _figure("f2", number=2, similarity_score=0.2)
    result, lookup = _search([(good, -1.0), (poor, -11.0)], passages=[])

    paper = result["results"][0]
    assert [figure["figure_id"] for figure in paper["relevant_figures"]] == ["f1"]
    assert paper["relevant_figures"][0]["matched_by"] == "retrieval"
    assert [figure["figure_id"] for figure in result["relevant_figures"]] == ["f1"]
    lookup.assert_not_called()


def test_figures_cited_by_displayed_passages_are_added():
    passage = {"blocks": [{"type": "paragraph", "text": "Accuracy rises as shown in Fig. 4."}]}
    cited = {("doc-a", 4): _figure("f4", number=4)}
    result, lookup = _search([], passages=[passage], cited=cited)

    lookup.assert_called_once_with([("doc-a", 4)])
    figures = result["results"][0]["relevant_figures"]
    assert [figure["figure_id"] for figure in figures] == ["f4"]
    assert figures[0]["matched_by"] == "cited_in_passage"


def test_cited_figures_respect_the_per_paper_limit_and_do_not_duplicate():
    retrieved = [
        (_figure("f1", number=1, similarity_score=0.7, lexical_rank=1), -1.0),
        (_figure("f4", number=4, similarity_score=0.7, lexical_rank=2), -1.5),
    ]
    passage = {"content": "See Fig. 4 and Fig. 5."}
    cited = {
        ("doc-a", 4): _figure("f4", number=4),
        ("doc-a", 5): _figure("f5", number=5),
    }
    result, _ = _search(retrieved, passages=[passage], cited=cited)
    ids = [figure["figure_id"] for figure in result["results"][0]["relevant_figures"]]
    assert ids == ["f1", "f4"]


def test_search_without_figures_key_still_works():
    with (
        patch(
            "search.document_search_service.search_document_content",
            return_value={"chunks": [], "tables": []},
        ),
        patch("search.document_search_service.rerank_chunks", return_value=[]),
        patch("search.document_search_service.rerank_tables", return_value=[]),
        patch("search.document_search_service.get_original_pages_for_chunks", return_value={}),
    ):
        result = search_research_papers(query="anything at all", limit=3)
    assert result["relevant_figures"] == []


# ---------------------------------------------------------- serialization


def test_serialize_figure_hides_internal_fields():
    data = serialize_figure({
        **_figure("f1"),
        "image_path": "secret_p1_fig1.png",
        "title": "Paper",
        "abstract": "Long abstract",
        "data_json": {"columns": ["x", "y"], "rows": [[1, 2]]},
    })
    assert "image_path" not in data
    assert "search_text" not in data
    assert "abstract" not in data
    assert data["image_url"] == "/api/figures/f1/image"
    assert data["values_are_estimates"] is True
