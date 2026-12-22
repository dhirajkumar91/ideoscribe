"""
LangChain retrievers over the indexed paper library (PostgreSQL + pgvector).

Three content collections are searchable, each by meaning and by keywords:

=========  ===================  ==============================  ============
collection  semantic (pgvector)  lexical (PostgreSQL full-text)  id field
=========  ===================  ==============================  ============
chunks     semantic_search      lexical_search                  chunk_id
tables     semantic_table_...   lexical_table_search            table_id
figures    semantic_figure_...  lexical_figure_search           figure_id
=========  ===================  ==============================  ============

* :class:`PgVectorRetriever` - cosine-distance search on stored embeddings.
* :class:`FullTextRetriever` - term-coverage full-text search.
* :class:`HybridRetriever`  - both of the above in parallel, merged with
  Reciprocal Rank Fusion.

All three are standard LangChain ``BaseRetriever`` runnables
(``retriever.invoke("query")`` returns ``Document`` objects whose metadata is
the full result record), so they can be plugged into any LangChain chain or
agent. The search pipeline itself works on the plain records through
``search_by_vector`` / ``search`` to avoid needless conversions.

Query embeddings are generated with the shared LangChain embeddings model and
cached per normalized query (see ``retrieval.cache``).
"""

from __future__ import annotations

from typing import Any, Literal

from langchain_core.callbacks import CallbackManagerForRetrieverRun
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from langchain_core.runnables import RunnableLambda, RunnableParallel

from database.figure_repository import (
    lexical_figure_search,
    semantic_figure_search,
)
from database.search_repository import (
    lexical_search,
    lexical_table_search,
    semantic_search,
    semantic_table_search,
)
from embeddings.gemini import MODEL_NAME as EMBEDDING_MODEL_NAME
from embeddings.gemini import get_embeddings
from retrieval.cache import get_cached_query_embedding
from retrieval.fusion import reciprocal_rank_fusion


Collection = Literal["chunks", "tables", "figures"]

ID_FIELDS = {
    "chunks": "chunk_id",
    "tables": "table_id",
    "figures": "figure_id",
}

_TEXT_FIELDS = {
    "chunks": "content",
    "tables": "table_text",
    "figures": "search_text",
}


# --------------------------------------------------
# Query embedding
# --------------------------------------------------


def embed_query(query):
    """Embed a search query with the shared LangChain embeddings model."""
    return get_embeddings().embed_query(query)


def get_query_embedding(query):
    """Cached query embedding (same values as a fresh generation)."""
    return get_cached_query_embedding(
        query,
        EMBEDDING_MODEL_NAME,
        lambda text: embed_query(text),
    )


# --------------------------------------------------
# Repository search functions per collection
# (looked up at call time so tests can patch the module attributes)
# --------------------------------------------------


def _semantic_search_function(collection):
    return {
        "chunks": semantic_search,
        "tables": semantic_table_search,
        "figures": semantic_figure_search,
    }[collection]


def _lexical_search_function(collection):
    return {
        "chunks": lexical_search,
        "tables": lexical_table_search,
        "figures": lexical_figure_search,
    }[collection]


def records_to_documents(records, collection: Collection) -> list[Document]:
    """Wrap result records as LangChain Documents (metadata = full record)."""
    id_field = ID_FIELDS[collection]
    text_field = _TEXT_FIELDS[collection]
    return [
        Document(
            page_content=str(record.get(text_field) or ""),
            metadata=dict(record),
            id=str(record[id_field]) if record.get(id_field) is not None else None,
        )
        for record in records
    ]


# --------------------------------------------------
# Retrievers
# --------------------------------------------------


class PgVectorRetriever(BaseRetriever):
    """Nearest stored embeddings (cosine distance) for one collection."""

    collection: Collection = "chunks"
    k: int = 50

    def search_by_vector(self, query_embedding) -> list[dict[str, Any]]:
        """Result records for an already computed query embedding."""
        return _semantic_search_function(self.collection)(
            query_embedding=query_embedding,
            limit=self.k,
        )

    def _get_relevant_documents(
        self,
        query: str,
        *,
        run_manager: CallbackManagerForRetrieverRun,
    ) -> list[Document]:
        records = self.search_by_vector(get_query_embedding(query))
        return records_to_documents(records, self.collection)


class FullTextRetriever(BaseRetriever):
    """PostgreSQL full-text matches on the query's meaningful terms."""

    collection: Collection = "chunks"
    k: int = 50

    def search(self, query: str) -> list[dict[str, Any]]:
        """Result records for the query."""
        return _lexical_search_function(self.collection)(
            query=query,
            limit=self.k,
        )

    def _get_relevant_documents(
        self,
        query: str,
        *,
        run_manager: CallbackManagerForRetrieverRun,
    ) -> list[Document]:
        return records_to_documents(self.search(query), self.collection)


class HybridRetriever(BaseRetriever):
    """
    Semantic + lexical retrieval fused with Reciprocal Rank Fusion.

    Each method fetches ``candidate_k`` candidates (default
    ``max(k * 5, 50)``); the fused ranking is cut to ``k``. Fused records keep
    their original scores and gain ``hybrid_score``, ``semantic_rank``,
    ``lexical_rank``, ``hybrid_rank`` and a normalized ``relevance_score``.
    """

    collection: Collection = "chunks"
    k: int = 10
    candidate_k: int | None = None

    def search(self, query: str, *, config=None) -> list[dict[str, Any]]:
        """Fused result records for the query."""
        if not query or not query.strip():
            raise ValueError("Search query cannot be empty.")

        if self.k <= 0:
            raise ValueError("Search limit must be greater than 0.")

        candidate_k = (
            self.candidate_k
            if self.candidate_k is not None
            else max(self.k * 5, 50)
        )

        if candidate_k <= 0:
            raise ValueError("Candidate limit must be greater than 0.")

        query_embedding = get_query_embedding(query)

        semantic = PgVectorRetriever(collection=self.collection, k=candidate_k)
        lexical = FullTextRetriever(collection=self.collection, k=candidate_k)

        # Semantic and lexical retrieval are independent: run them
        # concurrently. Fusion depends only on each list's order.
        ranked = RunnableParallel(
            semantic=RunnableLambda(
                lambda _: semantic.search_by_vector(query_embedding)
            ),
            lexical=RunnableLambda(lambda _: lexical.search(query)),
        ).invoke(None, config=config)

        return reciprocal_rank_fusion(
            semantic_results=ranked["semantic"],
            lexical_results=ranked["lexical"],
            limit=self.k,
            id_field=ID_FIELDS[self.collection],
        )

    def _get_relevant_documents(
        self,
        query: str,
        *,
        run_manager: CallbackManagerForRetrieverRun,
    ) -> list[Document]:
        records = self.search(query, config={"callbacks": run_manager.get_child()})
        return records_to_documents(records, self.collection)
