"""Retrieval (read path): a research question becomes ranked papers with
their supporting passages, tables and figures.

Modules:
    pipeline            LangGraph query pipeline (search_research_papers)
    candidates          LangGraph hybrid candidate retrieval (search_document_content)
    retrievers          LangChain retrievers: pgvector, full-text, hybrid (RRF)
    fusion              Reciprocal Rank Fusion and per-paper diversification
    reranker            Local cross-encoder reranking
    gating              Relevance gating and query/document alignment
    passages            Canonical PDF passage extraction for result display
    evidence_filtering  Drop non-evidentiary sections and boilerplate
    cache               Query-embedding and search-result caches
    table_display       Clean table rendering for search results
"""
