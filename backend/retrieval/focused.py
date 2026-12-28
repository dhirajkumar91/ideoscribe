"""Passages answering a new question inside papers that were already shown.

A follow-up such as "which of these use CNNs?" or "compare #1 and #3" is
about specific papers, so instead of searching the whole library again the
question is matched against those papers only: nearest chunks by meaning,
reranked by the same local cross-encoder as the main search, then turned into
the same display passages (original PDF text) the result cards use.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from database.search_repository import get_original_pages_for_chunks, semantic_search_in_documents
from retrieval.passages import _chunk_rank_score, get_original_passages
from retrieval.reranker import rerank_chunks
from retrieval.retrievers import get_query_embedding

CHUNKS_PER_DOCUMENT = 6


def passages_within_documents(
    question: str,
    document_ids: list[str],
    *,
    passages_per_document: int = 2,
) -> dict[str, list[dict[str, Any]]]:
    """{document_id: passages}, best first; papers with no text are left out."""
    ids = [str(d) for d in document_ids if d]
    if not ids or not str(question or "").strip():
        return {}
    chunks = semantic_search_in_documents(
        get_query_embedding(question), ids, per_document=CHUNKS_PER_DOCUMENT
    )
    if not chunks:
        return {}
    chunks = rerank_chunks(question, chunks, top_k=len(chunks))

    by_document: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for chunk in chunks:
        by_document[str(chunk["document_id"])].append(chunk)

    original_pages = get_original_pages_for_chunks(chunks)
    out: dict[str, list[dict[str, Any]]] = {}
    for doc_id, doc_chunks in by_document.items():
        doc_chunks.sort(key=_chunk_rank_score, reverse=True)
        passages = get_original_passages(doc_chunks, original_pages)
        if passages:
            out[doc_id] = passages[:passages_per_document]
    return out
