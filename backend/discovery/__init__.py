"""Discovery: find papers on scholarly APIs and download their PDFs.

Modules:
    sources/        arXiv, CORE, Crossref, OpenAlex, PubMed, Semantic Scholar
    normalizer      Normalize source metadata to one paper shape
    orchestrator    Query every source and merge the results
    deduplication   Merge duplicates found by several sources
    relevance       Rank and filter discovered papers for a topic
    downloader      Download open-access PDFs and register them for ingestion
"""
