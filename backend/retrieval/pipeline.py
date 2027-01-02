"""
Query pipeline: a research question -> ranked papers with their most
relevant passages, tables and figures.

A LangGraph ``StateGraph``; each stage is one node::

    START ─> retrieve ─> rerank ─> diversify ─> assemble_documents ─> finalize ─> END

1. ``retrieve``: hybrid candidate retrieval over chunks, tables and figures
   (the ``retrieval.candidates`` graph: pgvector + full-text, RRF, evidence
   filtering).
2. ``rerank``: local cross-encoder reranking of the top chunk, table and
   figure candidates, before diversification.
3. ``diversify``: at most 3 chunks / tables / figures per paper in the pools.
4. ``assemble_documents``: per paper, title/abstract reranking, multi-signal
   query alignment and relevance gating; canonical PDF passages (table text
   excluded, tangential passages pruned), relevant tables and figures.
5. ``finalize``: drop tangential papers when stronger matches exist, sort,
   keep the top ``limit`` papers and attach figures their passages cite
   ("as shown in Fig. 3").
"""

from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from database.figure_repository import get_figures_by_number
from database.search_repository import (
    get_document_summary_fallbacks,
    get_original_pages_for_chunks,
)
from ingestion.figures.captions import cited_figure_numbers
from ingestion.figures.config import FIGURES_PER_DOCUMENT
from retrieval.candidates import search_document_content
from retrieval.fusion import (
    diversify_chunks_by_document,
    diversify_figures_by_document,
    diversify_tables_by_document,
)
from retrieval.gating import (
    best_chunk_semantic_similarity,
    best_semantic_similarity,
    compute_document_alignment,
    compute_document_relevance_score as _document_reranker_score,
    drop_documents_missing_shared_terms,
    drop_weak_documents,
    filter_relevant_passages,
    has_visual_intent,
    is_relevant_document as _is_relevant_document,
    is_relevant_figure as _is_relevant_figure,
    is_relevant_table as _is_relevant_table,
)
from retrieval.passages import (
    _chunk_rank_score,
    get_original_passages,
)
from retrieval.reranker import (
    rerank_chunks,
    rerank_documents,
    rerank_figures,
    rerank_tables,
)


# --------------------------------------------------
# Helpers
# --------------------------------------------------


def get_fallback_title(paper):
    """Return the paper title or a readable filename fallback."""
    title = paper.get("title")
    if title and title.strip():
        return title.strip()

    filename = paper.get("original_filename")
    if filename:
        filename = Path(filename).stem
        filename = filename.replace("_", " ").replace("-", " ")
        return filename.strip()

    return "Untitled research paper"


def normalize_source_name(source_name):
    """Convert source labels into user-friendly names."""
    if not source_name:
        return "Unknown source"

    source_name = source_name.strip().lower()
    source_labels = {
        "local": "Local PDF",
        "arxiv": "arXiv",
        "crossref": "Crossref",
        "pubmed": "PubMed",
        "core": "CORE",
        "openalex": "OpenAlex",
        "semantic_scholar": "Semantic Scholar",
    }

    return source_labels.get(
        source_name,
        source_name.replace("_", " ").title(),
    )


def _is_bibliography_table(table):
    """Return True if the table belongs to a References / Bibliography section."""
    section = str(table.get("section_title") or "").strip().lower()
    return section in {"references", "bibliography"}


def _score_document_headers(query, grouped_documents):
    """Score title + abstract/summary fallback once per candidate document."""
    if not grouped_documents:
        return {}, {}

    missing_abstract_ids = [
        doc_id
        for doc_id, chunks in grouped_documents.items()
        if not (chunks[0].get("abstract") or "").strip()
    ]
    summary_fallbacks = (
        get_document_summary_fallbacks(missing_abstract_ids)
        if missing_abstract_ids
        else {}
    )

    doc_candidates = []
    for doc_id, chunks in grouped_documents.items():
        first_chunk = chunks[0]
        abstract = first_chunk.get("abstract")
        summary_fallback = summary_fallbacks.get(doc_id)
        title = get_fallback_title(first_chunk)
        if not title and not (abstract or summary_fallback):
            continue
        doc_candidates.append({
            "document_id": doc_id,
            "title": title,
            "abstract": abstract,
            "summary_fallback": summary_fallback,
        })

    if not doc_candidates:
        return {}, summary_fallbacks

    reranked = rerank_documents(
        query=query,
        candidates=doc_candidates,
        top_k=len(doc_candidates),
    )
    scores = {
        str(item["document_id"]): item.get("document_header_reranker_score")
        for item in reranked
    }
    return scores, summary_fallbacks


def _passage_text(passage):
    blocks = passage.get("blocks")
    if isinstance(blocks, list) and blocks:
        return " ".join(
            str(block.get("text") or "")
            for block in blocks
            if isinstance(block, dict)
        )
    return str(passage.get("content") or "")


def _figure_sort_key(figure):
    score = figure.get("figure_reranker_score")
    return score if isinstance(score, (int, float)) else float("-inf")


# At most a few figures are shown per paper, so only the strongest fused
# candidates are worth a cross-encoder pass (keeps search latency down).
FIGURE_RERANK_CANDIDATES = 24


def _rerank_figure_candidates(query, figures):
    """Figure reranking must never fail the search."""
    if not figures:
        return []
    try:
        return rerank_figures(
            query=query,
            candidates=figures,
            top_k=FIGURE_RERANK_CANDIDATES,
        )
    except Exception as error:
        print(f"[FIGURES] Figure reranking skipped: {type(error).__name__}: {error}")
        return []


def _attach_cited_figures(document_results, cited_by_document, limit):
    """
    Add figures that a displayed passage cites ("as shown in Fig. 3") to
    papers that still have room, after the retrieved figures. Precise by
    construction: the user is reading the sentence that points to it.
    """
    wanted = [
        (doc_id, number)
        for doc_id, numbers in cited_by_document.items()
        for number in numbers
    ]
    if not wanted:
        return
    try:
        found = get_figures_by_number(wanted)
    except Exception as error:
        print(f"[FIGURES] Cited figure lookup skipped: {type(error).__name__}: {error}")
        return

    for document in document_results:
        doc_id = document["document_id"]
        figures = document["relevant_figures"]
        present = {figure["figure_id"] for figure in figures}
        for number in cited_by_document.get(doc_id, []):
            if len(figures) >= limit:
                break
            figure = found.get((doc_id, number))
            if figure and figure["figure_id"] not in present:
                figures.append({**figure, "matched_by": "cited_in_passage"})
                present.add(figure["figure_id"])


# --------------------------------------------------
# State
# --------------------------------------------------


class SearchState(TypedDict, total=False):
    # Input
    query: str
    limit: int
    chunk_pool_size: int
    passages_per_document: int
    table_pool_size: int
    tables_per_document: int
    figures_per_document: int
    visual_intent: bool

    # retrieve -> rerank -> diversify (each replaces the pools)
    chunks: list[dict[str, Any]]
    tables: list[dict[str, Any]]
    figures: list[dict[str, Any]]

    # assemble_documents
    documents: list[dict[str, Any]]
    cited_figures_by_document: dict[str, list]

    # finalize
    results: list[dict[str, Any]]
    relevant_tables: list[dict[str, Any]]
    relevant_figures: list[dict[str, Any]]


# --------------------------------------------------
# Nodes
# --------------------------------------------------


def retrieve(state: SearchState) -> dict:
    """Hybrid chunk, table and figure candidates (evidence-filtered)."""
    search_results = search_document_content(
        query=state["query"],
        chunk_limit=state["chunk_pool_size"],
        table_limit=state["table_pool_size"],
    )

    return {
        "chunks": search_results.get("chunks", []),
        "tables": search_results.get("tables", []),
        "figures": search_results.get("figures", []),
    }


def rerank(state: SearchState) -> dict:
    """Cross-encoder reranking of the top candidates, before diversification."""
    query = state["query"]

    return {
        "chunks": rerank_chunks(
            query=query,
            candidates=state["chunks"],
            top_k=50,
        ),
        "tables": rerank_tables(
            query=query,
            candidates=state["tables"],
            top_k=50,
        ),
        "figures": _rerank_figure_candidates(query, state["figures"]),
    }


def diversify(state: SearchState) -> dict:
    """At most 3 chunks, tables and figures per paper in each pool."""
    return {
        "chunks": diversify_chunks_by_document(
            chunks=state["chunks"],
            limit=state["chunk_pool_size"],
            max_per_document=3,
        ),
        "tables": diversify_tables_by_document(
            tables=state["tables"],
            limit=state["table_pool_size"],
            max_per_document=3,
        ),
        "figures": diversify_figures_by_document(
            figures=state["figures"],
            limit=state["table_pool_size"],
            max_per_document=3,
        ),
    }


def assemble_documents(state: SearchState) -> dict:
    """
    Group candidates by paper, gate each paper on relevance, and build its
    passages, tables and figures.
    """
    cleaned_query = state["query"]
    chunk_results = state["chunks"]
    table_results = state["tables"]
    figure_results = state["figures"]
    passages_per_document = state["passages_per_document"]
    tables_per_document = state["tables_per_document"]
    figures_per_document = state["figures_per_document"]
    visual_intent = state["visual_intent"]

    original_pages = get_original_pages_for_chunks(chunk_results)

    grouped_documents = defaultdict(list)
    for chunk in chunk_results:
        grouped_documents[chunk["document_id"]].append(chunk)

    grouped_tables = defaultdict(list)
    for table in table_results:
        grouped_tables[table["document_id"]].append(table)

    grouped_figures = defaultdict(list)
    for figure in figure_results:
        grouped_figures[str(figure["document_id"])].append(figure)
    cited_figures_by_document = {}

    header_scores = {}
    summary_fallbacks = {}
    if grouped_documents:
        header_scores, summary_fallbacks = _score_document_headers(
            cleaned_query,
            grouped_documents,
        )

    document_results = []
    qualified_doc_ids = set()

    for document_id, chunks in grouped_documents.items():
        chunks.sort(key=_chunk_rank_score, reverse=True)
        best_chunk = chunks[0]
        doc_id_str = str(document_id)

        header_score = header_scores.get(doc_id_str)
        best_sem_sim = best_semantic_similarity(chunks)
        best_chunk_sem_sim = best_chunk_semantic_similarity(chunks)
        alignment = compute_document_alignment(
            query=cleaned_query,
            title=get_fallback_title(best_chunk),
            abstract=best_chunk.get("abstract"),
            summary_fallback=summary_fallbacks.get(document_id),
            chunks=chunks,
        )
        document_relevance_score = _document_reranker_score(
            chunks,
            header_score=header_score,
            best_semantic_similarity=best_sem_sim,
            alignment=alignment,
        )

        if not _is_relevant_document(
            document_score=document_relevance_score,
            passage_score=best_chunk.get("reranker_score"),
            header_score=header_score,
            best_sem_sim=best_sem_sim,
            best_chunk_sem_sim=best_chunk_sem_sim,
            alignment=alignment,
        ):
            continue

        qualified_doc_ids.add(doc_id_str)

        document_tables = sorted(
            (
                table
                for table in grouped_tables.get(document_id, [])
                if not _is_bibliography_table(table)
            ),
            key=lambda table: table.get("table_reranker_score", float("-inf")),
            reverse=True,
        )

        original_passages = get_original_passages(
            chunks,
            original_pages,
            document_tables=document_tables,
        )
        filtered_passages = filter_relevant_passages(
            original_passages,
            limit=passages_per_document,
        )

        document_figures = [
            {**figure, "matched_by": "retrieval"}
            for figure in sorted(
                grouped_figures.get(doc_id_str, []),
                key=_figure_sort_key,
                reverse=True,
            )
            if _is_relevant_figure(figure, {doc_id_str}, visual_intent)
        ][:figures_per_document]

        cited_numbers = []
        for passage in filtered_passages:
            for number in cited_figure_numbers(_passage_text(passage)):
                if number not in cited_numbers:
                    cited_numbers.append(number)
        if cited_numbers:
            cited_figures_by_document[doc_id_str] = cited_numbers

        document_results.append({
            "document_id": doc_id_str,
            "document_relevance_score": document_relevance_score,
            "document_header_reranker_score": header_score,
            "title": get_fallback_title(best_chunk),
            "abstract": best_chunk.get("abstract"),
            "authors": best_chunk.get("authors") or [],
            "published_date": best_chunk.get("published_date"),
            "source_name": normalize_source_name(best_chunk.get("source_name")),
            "source_url": best_chunk.get("source_url"),
            "pdf_url": best_chunk.get("pdf_url"),
            "file_path": best_chunk.get("file_path"),
            "similarity_score": best_chunk.get(
                "similarity_score",
                best_chunk.get("relevance_score", 0.0),
            ),
            "hybrid_score": best_chunk.get("hybrid_score", 0.0),
            "reranker_score": best_chunk.get("reranker_score"),
            "reranker_rank": best_chunk.get("reranker_rank"),
            "ranking_stage": best_chunk.get("ranking_stage"),
            "relevance_score": best_chunk.get("relevance_score"),
            "hybrid_rank": best_chunk.get("hybrid_rank"),
            "semantic_rank": best_chunk.get("semantic_rank"),
            "lexical_rank": best_chunk.get("lexical_rank"),
            "retrieved_chunk_count": len(chunks),
            "relevant_passages": filtered_passages,
            # qualified_doc_ids grows as papers qualify, exactly as the
            # per-paper table filter has always seen it.
            "relevant_tables": [
                table
                for table in document_tables
                if _is_relevant_table(table, qualified_doc_ids)
            ][:tables_per_document],
            "relevant_figures": document_figures,
        })

    return {
        "documents": document_results,
        "cited_figures_by_document": cited_figures_by_document,
    }


def finalize(state: SearchState) -> dict:
    """Drop tangential papers, sort, cut to the limit, attach cited figures."""
    document_results = state["documents"]
    table_results = state["tables"]
    cited_figures_by_document = state["cited_figures_by_document"]

    # Drop tangentially matching documents (negative header reranker score)
    # when stronger topical matches exist, so off-topic papers do not pollute
    # broad queries.
    header_scored = [
        d for d in document_results
        if d.get("document_header_reranker_score") is not None
    ]
    if header_scored and any(
        d.get("document_header_reranker_score", 0) >= 0 for d in header_scored
    ):
        document_results = [
            d for d in document_results
            if d.get("document_header_reranker_score") is None
            or d.get("document_header_reranker_score", 0) >= 0
        ]

    document_results.sort(
        key=lambda document: (
            document.get("document_relevance_score")
            if document.get("document_relevance_score") is not None
            else document.get("reranker_score")
            if document.get("reranker_score") is not None
            else document.get("hybrid_score")
            if document.get("hybrid_score") is not None
            else document.get("relevance_score")
            if document.get("relevance_score") is not None
            else document.get("similarity_score") or 0.0
        ),
        reverse=True,
    )

    document_results = drop_documents_missing_shared_terms(state["query"], drop_weak_documents(document_results))

    final_results = document_results[:state["limit"]]
    final_doc_ids = {doc["document_id"] for doc in final_results}

    _attach_cited_figures(
        final_results,
        {
            doc_id: numbers
            for doc_id, numbers in cited_figures_by_document.items()
            if doc_id in final_doc_ids
        },
        state["figures_per_document"],
    )
    relevant_figures = [
        figure
        for document in final_results
        for figure in document["relevant_figures"]
    ]

    relevant_tables = sorted(
        (
            table
            for table in table_results
            if _is_relevant_table(table, final_doc_ids)
            and not _is_bibliography_table(table)
        ),
        key=lambda table: table.get("table_reranker_score", float("-inf")),
        reverse=True,
    )

    return {
        "results": final_results,
        "relevant_tables": relevant_tables,
        "relevant_figures": relevant_figures,
    }


# --------------------------------------------------
# Graph
# --------------------------------------------------


def build_search_graph():
    """Build and compile the query-pipeline StateGraph."""
    graph = StateGraph(SearchState)

    graph.add_node("retrieve", retrieve)
    graph.add_node("rerank", rerank)
    graph.add_node("diversify", diversify)
    graph.add_node("assemble_documents", assemble_documents)
    graph.add_node("finalize", finalize)

    graph.add_edge(START, "retrieve")
    graph.add_edge("retrieve", "rerank")
    graph.add_edge("rerank", "diversify")
    graph.add_edge("diversify", "assemble_documents")
    graph.add_edge("assemble_documents", "finalize")
    graph.add_edge("finalize", END)

    return graph.compile(name="research_paper_search")


@lru_cache(maxsize=1)
def get_search_graph():
    """The compiled query-pipeline graph (built once per process)."""
    return build_search_graph()


# --------------------------------------------------
# Entry point
# --------------------------------------------------


def search_research_papers(
    query,
    limit=10,
    chunk_pool_size=50,
    passages_per_document=2,
    table_pool_size=50,
    tables_per_document=2,
    figures_per_document=None,
):
    """Search the library for papers answering ``query``.

    Returns:
        {
            "results": [...],           # ranked papers with passages,
                                        # tables and figures
            "relevant_tables": [...],
            "relevant_figures": [...]
        }
    """
    if not query or not query.strip():
        raise ValueError("Search query cannot be empty.")
    if limit <= 0:
        raise ValueError("Document limit must be greater than 0.")
    if chunk_pool_size <= 0:
        raise ValueError("Chunk pool size must be greater than 0.")
    if passages_per_document <= 0:
        raise ValueError("Passages per document must be greater than 0.")
    if table_pool_size <= 0:
        raise ValueError("Table pool size must be greater than 0.")
    if tables_per_document <= 0:
        raise ValueError("Tables per document must be greater than 0.")

    cleaned_query = query.strip()
    if figures_per_document is None:
        figures_per_document = FIGURES_PER_DOCUMENT

    final_state = get_search_graph().invoke({
        "query": cleaned_query,
        "limit": limit,
        "chunk_pool_size": chunk_pool_size,
        "passages_per_document": passages_per_document,
        "table_pool_size": table_pool_size,
        "tables_per_document": tables_per_document,
        "figures_per_document": figures_per_document,
        "visual_intent": has_visual_intent(cleaned_query),
    })

    return {
        "results": final_state["results"],
        "relevant_tables": final_state["relevant_tables"],
        "relevant_figures": final_state["relevant_figures"],
    }
