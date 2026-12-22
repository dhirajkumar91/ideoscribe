"""
Candidate retrieval: hybrid search over text chunks, tables and figures.

A LangGraph ``StateGraph`` that embeds the query once, runs every search in
parallel, then fuses each collection's semantic and lexical rankings::

                       ┌─> semantic_chunks ──┐
                       ├─> lexical_chunks  ──┤
    START ─> embed_query ─> semantic_tables ──┼─> fuse ─> END
                       ├─> lexical_tables  ──┤
                       ├─> semantic_figures ─┤   (figure searches only when
                       └─> lexical_figures  ─┘    FIGURE_SEARCH_ENABLED)

* Text chunks: semantic + lexical, RRF, then evidence filtering (drops
  non-evidentiary sections and boilerplate).
* Tables: semantic + lexical, RRF.
* Figures: semantic + lexical over caption, citing sentences and
  description, RRF. Figure retrieval never fails the search.

The candidate pools are returned without per-document diversification:
cross-encoder reranking and diversification happen downstream
(``retrieval.pipeline``), in that order.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from ingestion.figures.config import FIGURE_SEARCH_ENABLED
from retrieval.evidence_filtering import filter_evidence_chunks
from retrieval.fusion import reciprocal_rank_fusion
from retrieval.retrievers import (
    FullTextRetriever,
    PgVectorRetriever,
    get_query_embedding,
)


# --------------------------------------------------
# State
# --------------------------------------------------


class CandidateState(TypedDict, total=False):
    # Input
    query: str
    chunk_candidate_limit: int
    table_candidate_limit: int
    figure_candidate_limit: int
    search_figures: bool

    # embed_query
    query_embedding: list[float]

    # Parallel searches (one key per branch, so no merge conflicts)
    semantic_chunks: list[dict[str, Any]]
    lexical_chunks: list[dict[str, Any]]
    semantic_tables: list[dict[str, Any]]
    lexical_tables: list[dict[str, Any]]
    semantic_figures: list[dict[str, Any]]
    lexical_figures: list[dict[str, Any]]

    # fuse
    chunks: list[dict[str, Any]]
    tables: list[dict[str, Any]]
    figures: list[dict[str, Any]]


# --------------------------------------------------
# Nodes
# --------------------------------------------------


def embed_query_node(state: CandidateState) -> dict:
    """One query embedding, reused by every semantic search."""
    return {"query_embedding": get_query_embedding(state["query"])}


def semantic_chunks_node(state: CandidateState) -> dict:
    retriever = PgVectorRetriever(
        collection="chunks",
        k=state["chunk_candidate_limit"],
    )
    return {"semantic_chunks": retriever.search_by_vector(state["query_embedding"])}


def lexical_chunks_node(state: CandidateState) -> dict:
    retriever = FullTextRetriever(
        collection="chunks",
        k=state["chunk_candidate_limit"],
    )
    return {"lexical_chunks": retriever.search(state["query"])}


def semantic_tables_node(state: CandidateState) -> dict:
    retriever = PgVectorRetriever(
        collection="tables",
        k=state["table_candidate_limit"],
    )
    return {"semantic_tables": retriever.search_by_vector(state["query_embedding"])}


def lexical_tables_node(state: CandidateState) -> dict:
    retriever = FullTextRetriever(
        collection="tables",
        k=state["table_candidate_limit"],
    )
    return {"lexical_tables": retriever.search(state["query"])}


def _figure_candidates(search):
    """
    Figure retrieval must never break text/table search (e.g. before the
    figures migration has been applied): errors yield no figures.
    """
    try:
        return search()
    except Exception as error:
        print(f"[FIGURES] Figure retrieval skipped: {type(error).__name__}: {error}")
        return []


def semantic_figures_node(state: CandidateState) -> dict:
    retriever = PgVectorRetriever(
        collection="figures",
        k=state["figure_candidate_limit"],
    )
    return {
        "semantic_figures": _figure_candidates(
            lambda: retriever.search_by_vector(state["query_embedding"])
        )
    }


def lexical_figures_node(state: CandidateState) -> dict:
    retriever = FullTextRetriever(
        collection="figures",
        k=state["figure_candidate_limit"],
    )
    return {
        "lexical_figures": _figure_candidates(
            lambda: retriever.search(state["query"])
        )
    }


def fuse_node(state: CandidateState) -> dict:
    """RRF per collection; evidence filtering for text chunks."""
    chunk_candidate_limit = state["chunk_candidate_limit"]
    table_candidate_limit = state["table_candidate_limit"]
    figure_candidate_limit = state["figure_candidate_limit"]

    # Fuse the full candidate pool. Do not truncate to the final result
    # size here, because that would prevent lower-ranked documents from
    # entering the diversified pool.
    fused_chunk_results = reciprocal_rank_fusion(
        semantic_results=state.get("semantic_chunks", []),
        lexical_results=state.get("lexical_chunks", []),
        limit=chunk_candidate_limit,
    )

    # Filter out non-evidentiary sections and low-quality boilerplate before
    # document diversification so they never consume a paper's chunk quota.
    # The pool is not diversified yet: the cross-encoder must first reorder
    # candidates by query relevance.
    chunk_results = filter_evidence_chunks(fused_chunk_results)

    table_results = reciprocal_rank_fusion(
        semantic_results=state.get("semantic_tables", []),
        lexical_results=state.get("lexical_tables", []),
        limit=table_candidate_limit,
        id_field="table_id",
    )

    semantic_figure_results = state.get("semantic_figures", [])
    lexical_figure_results = state.get("lexical_figures", [])
    figure_results = (
        reciprocal_rank_fusion(
            semantic_results=semantic_figure_results,
            lexical_results=lexical_figure_results,
            limit=figure_candidate_limit,
            id_field="figure_id",
        )
        if (semantic_figure_results or lexical_figure_results)
        else []
    )

    return {
        "chunks": chunk_results,
        "tables": table_results,
        "figures": figure_results,
    }


# --------------------------------------------------
# Graph
# --------------------------------------------------

_TEXT_AND_TABLE_SEARCHES = [
    "semantic_chunks",
    "lexical_chunks",
    "semantic_tables",
    "lexical_tables",
]
_FIGURE_SEARCHES = ["semantic_figures", "lexical_figures"]


def _route_searches(state: CandidateState) -> list[str]:
    """Fan out to every search that applies; they run in parallel."""
    if state.get("search_figures"):
        return _TEXT_AND_TABLE_SEARCHES + _FIGURE_SEARCHES
    return list(_TEXT_AND_TABLE_SEARCHES)


def build_candidate_graph():
    """Build and compile the candidate-retrieval StateGraph."""
    graph = StateGraph(CandidateState)

    graph.add_node("embed_query", embed_query_node)
    graph.add_node("semantic_chunks", semantic_chunks_node)
    graph.add_node("lexical_chunks", lexical_chunks_node)
    graph.add_node("semantic_tables", semantic_tables_node)
    graph.add_node("lexical_tables", lexical_tables_node)
    graph.add_node("semantic_figures", semantic_figures_node)
    graph.add_node("lexical_figures", lexical_figures_node)
    graph.add_node("fuse", fuse_node)

    graph.add_edge(START, "embed_query")
    graph.add_conditional_edges(
        "embed_query",
        _route_searches,
        _TEXT_AND_TABLE_SEARCHES + _FIGURE_SEARCHES,
    )
    # Every search that ran finishes in the same step, so "fuse" runs once.
    for search in _TEXT_AND_TABLE_SEARCHES + _FIGURE_SEARCHES:
        graph.add_edge(search, "fuse")
    graph.add_edge("fuse", END)

    return graph.compile(name="candidate_retrieval")


@lru_cache(maxsize=1)
def get_candidate_graph():
    """The compiled candidate-retrieval graph (built once per process)."""
    return build_candidate_graph()


# --------------------------------------------------
# Entry point
# --------------------------------------------------


def search_document_content(
    query,
    chunk_limit=50,
    table_limit=50,
    candidate_limit=None,
    max_chunks_per_document=3,
    max_tables_per_document=3,
    figure_limit=20,
):
    """
    Hybrid retrieval across text chunks, structured tables and figures.

    Args:
        query: User's search query.
        chunk_limit: Sizes the chunk candidate pool (``candidate_limit``
            defaults to ``max(chunk_limit * 5, 50)``).
        table_limit: Sizes the table candidate pool
            (``max(table_limit * 3, 40)``).
        candidate_limit: Number of candidates requested from each passage
            retrieval method and maximum number of fused passage candidates.
        max_chunks_per_document: Validated for API compatibility;
            diversification happens after reranking downstream.
        max_tables_per_document: Retained for API compatibility.
        figure_limit: Sizes the figure candidate pool
            (``max(figure_limit * 2, 30)``); 0 disables figure search.

    Returns:
        {"chunks": [...], "tables": [...], "figures": [...]}
    """

    if not query or not query.strip():
        raise ValueError("Search query cannot be empty.")

    if chunk_limit <= 0:
        raise ValueError("Chunk limit must be greater than 0.")

    if table_limit <= 0:
        raise ValueError("Table limit must be greater than 0.")

    if max_chunks_per_document <= 0:
        raise ValueError(
            "Maximum chunks per document must be greater than 0."
        )

    if candidate_limit is None:
        candidate_limit = max(chunk_limit * 5, 50)

    if candidate_limit <= 0:
        raise ValueError("Candidate limit must be greater than 0.")

    final_state = get_candidate_graph().invoke({
        "query": query,
        "chunk_candidate_limit": candidate_limit,
        "table_candidate_limit": max(table_limit * 3, 40),
        "figure_candidate_limit": max(figure_limit * 2, 30),
        "search_figures": FIGURE_SEARCH_ENABLED and figure_limit > 0,
    })

    return {
        "chunks": final_state["chunks"],
        "tables": final_state["tables"],
        "figures": final_state["figures"],
    }
