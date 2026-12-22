"""Ingestion (write path): a PDF becomes searchable pages, chunks, tables
and figures with embeddings in PostgreSQL/pgvector.

Modules:
    pipeline        LangGraph workflow for one document (process_document)
    batch           Process every pending document (python -m ingestion.batch)
    extraction/     PDF text, layout, heading and table extraction (PyMuPDF)
    figures/        Figure detection, captions, storage and search text
    chunking        Lines -> sections -> overlapping, provenance-aware chunks
    embedding       Batch embedding of chunks/tables/figures (LangChain model)
"""
