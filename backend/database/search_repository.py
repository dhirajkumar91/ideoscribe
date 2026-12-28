import math
import re
from collections import defaultdict
from uuid import UUID

from sqlalchemy import Float, and_, case, func, or_, select

from database.models import Document, DocumentPage, DocumentChunk, DocumentTable
from database.session import SessionLocal

EMBEDDING_DIMENSION = 768

LEXICAL_STOP_WORDS = {
    "a", "across", "among", "an", "and", "are", "as", "at", "be", "been",
    "being", "between", "but", "by", "during", "for", "from", "had", "has",
    "have", "he", "her", "hers", "him", "his", "how", "i", "if", "in",
    "into", "is", "it", "its", "me", "my", "of", "on", "or", "our", "ours",
    "per", "she", "so", "than", "that", "the", "their", "theirs", "them",
    "then", "there", "these", "they", "this", "those", "to", "too",
    "toward", "towards", "us", "via", "was", "we", "were", "what", "when",
    "where", "which", "who", "why", "will", "with", "within", "without",
    "you", "your",
}

# Domain-neutral research framing words that should not by themselves qualify
# unrelated papers in lexical retrieval when specific topic terms exist.
GENERIC_LEXICAL_TERMS = {
    "analysis", "application", "applications", "approach", "approaches",
    "based", "data", "effect", "effects", "evaluation", "factor", "factors",
    "finding", "findings", "impact", "impacts", "influence", "influencing",
    "method", "methodology", "methods", "model", "models", "overview",
    "paper", "papers", "research", "result", "results", "review", "role",
    "study", "studies", "survey", "system", "systems", "using",
}


def validate_query_embedding(query_embedding):
    """Validate and normalize a query embedding."""
    if not isinstance(query_embedding, (list, tuple)):
        raise TypeError("Query embedding must be a list or tuple.")
    if len(query_embedding) != EMBEDDING_DIMENSION:
        raise ValueError(
            f"Query embedding must contain {EMBEDDING_DIMENSION} dimensions."
        )
    if not all(
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        for value in query_embedding
    ):
        raise ValueError("Query embedding must contain only finite numbers.")
    return [float(value) for value in query_embedding]


def normalize_lexical_query(query):
    """Normalize separators; e.g. COVID-19 becomes COVID 19."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Search query cannot be empty.")
    normalized = re.sub(r"[-_/]+", " ", query.strip())
    return re.sub(r"\s+", " ", normalized)


def extract_lexical_terms(query):
    """Return unique meaningful query terms in their original order."""
    normalized = normalize_lexical_query(query)
    raw_terms = re.findall(r"[A-Za-z0-9]+", normalized.lower())
    candidate_terms = []
    seen = set()
    for term in raw_terms:
        if term not in LEXICAL_STOP_WORDS and term not in seen:
            seen.add(term)
            candidate_terms.append(term)

    # Prefer letter-bearing multi-character terms so split numeric fragments
    # (e.g. '19' from 'COVID-19') do not match arbitrary numbers across papers.
    alphabetic_terms = [
        term
        for term in candidate_terms
        if len(term) >= 2 and any(ch.isalpha() for ch in term)
    ]
    terms = alphabetic_terms if alphabetic_terms else candidate_terms

    if not terms:
        raise ValueError(
            "Search query must contain at least one meaningful search term."
        )
    return normalized, terms


def partition_lexical_terms(terms):
    """Split lexical terms into specific domain terms and generic framing terms."""
    specific_terms = [
        term for term in terms if term not in GENERIC_LEXICAL_TERMS
    ]
    generic_terms = [
        term for term in terms if term in GENERIC_LEXICAL_TERMS
    ]
    if not specific_terms:
        return list(terms), []
    return specific_terms, generic_terms


def _chunk_result_mapping(
    result_data,
    *,
    distance=None,
    lexical_score=None,
    lexical_match_count=None,
    lexical_coverage=None,
    lexical_phrase_match=None,
):
    """Convert a selected chunk row into the common repository result shape."""
    item = {
        "chunk_id": result_data["chunk_id"],
        "document_id": result_data["document_id"],
        "chunk_index": result_data["chunk_index"],
        "section_chunk_index": result_data["section_chunk_index"],
        "section_title": result_data["section_title"],
        "parent_section_title": result_data["parent_section_title"],
        "page_start": result_data["page_start"],
        "page_end": result_data["page_end"],
        "content": result_data["content"],
        "character_count": result_data["character_count"],
        "source_spans": result_data["source_spans"],
        "title": result_data["title"],
        "abstract": result_data["abstract"],
        "authors": result_data["authors"],
        "published_date": result_data["published_date"],
        "source_name": result_data["source_name"],
        "source_url": result_data["source_url"],
        "pdf_url": result_data["pdf_url"],
        "file_path": result_data["file_path"],
        "original_filename": result_data["original_filename"],
    }
    if distance is not None:
        cosine_distance = float(distance)
        item["cosine_distance"] = cosine_distance
        item["similarity_score"] = 1.0 - cosine_distance
    if lexical_score is not None:
        item["lexical_score"] = float(lexical_score)
    if lexical_match_count is not None:
        item["lexical_match_count"] = int(lexical_match_count)
    if lexical_coverage is not None:
        item["lexical_coverage"] = float(lexical_coverage)
    if lexical_phrase_match is not None:
        item["lexical_phrase_match"] = bool(lexical_phrase_match)
    return item


def _chunk_document_columns():
    """Columns shared by semantic and lexical chunk retrieval."""
    return (
        DocumentChunk.id.label("chunk_id"),
        DocumentChunk.document_id,
        DocumentChunk.chunk_index,
        DocumentChunk.section_chunk_index,
        DocumentChunk.section_title,
        DocumentChunk.parent_section_title,
        DocumentChunk.page_start,
        DocumentChunk.page_end,
        DocumentChunk.content,
        DocumentChunk.character_count,
        DocumentChunk.source_spans,
        Document.title,
        Document.abstract,
        Document.authors,
        Document.published_date,
        Document.source_name,
        Document.source_url,
        Document.pdf_url,
        Document.file_path,
        Document.original_filename,
    )


def semantic_search(query_embedding, limit=10):
    """Retrieve the most semantically relevant document chunks."""
    query_embedding = validate_query_embedding(query_embedding)
    if limit <= 0:
        raise ValueError("Search limit must be greater than 0.")

    distance = DocumentChunk.embedding.cosine_distance(
        query_embedding
    ).label("distance")
    statement = (
        select(*_chunk_document_columns(), distance)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(Document.processing_status == "completed")
        .order_by(distance.asc())
        .limit(limit)
    )
    with SessionLocal() as session:
        results = session.execute(statement).all()

    return [
        _chunk_result_mapping(
            result._mapping,
            distance=result._mapping["distance"],
        )
        for result in results
    ]


def _as_uuid_or_none(value):
    try:
        return value if isinstance(value, UUID) else UUID(str(value))
    except (TypeError, ValueError):
        return None


def semantic_search_in_documents(query_embedding, document_ids, per_document=6):
    """The chunks of the given papers closest in meaning to a question.

    Used for follow-up questions about papers already shown: at most
    ``per_document`` chunks from each paper, nearest first within each paper.
    """
    query_embedding = validate_query_embedding(query_embedding)
    ids = [_as_uuid_or_none(value) for value in document_ids or []]
    ids = [value for value in ids if value is not None]
    if not ids or per_document <= 0:
        return []

    distance = DocumentChunk.embedding.cosine_distance(query_embedding).label("distance")
    position = (
        func.row_number()
        .over(partition_by=DocumentChunk.document_id, order_by=distance.asc())
        .label("position")
    )
    ranked = (
        select(*_chunk_document_columns(), distance, position)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(
            Document.processing_status == "completed",
            DocumentChunk.document_id.in_(ids),
        )
        .subquery()
    )
    statement = (
        select(ranked)
        .where(ranked.c.position <= per_document)
        .order_by(ranked.c.distance.asc())
    )
    with SessionLocal() as session:
        results = session.execute(statement).all()

    return [
        _chunk_result_mapping(result._mapping, distance=result._mapping["distance"])
        for result in results
    ]


def lexical_search(query, limit=50):
    """
    Retrieve lexical passage candidates using flexible term matching.

    Each meaningful term is evaluated independently against chunk and
    document tsvectors. A passage must match at least half the meaningful
    terms (rounded up, minimum one). Passage matches are weighted more
    heavily than title/abstract matches. Ordered phrase matches receive
    an additional ranking bonus. Results remain compatible with RRF.
    """
    if limit <= 0:
        raise ValueError("Search limit must be greater than 0.")

    normalized_query, terms = extract_lexical_terms(query)
    specific_terms, generic_terms = partition_lexical_terms(terms)

    specific_term_queries = [
        func.plainto_tsquery("english", term)
        for term in specific_terms
    ]
    generic_term_queries = [
        func.plainto_tsquery("english", term)
        for term in generic_terms
    ]

    specific_chunk_matches = [
        DocumentChunk.search_vector.op("@@")(term_query)
        for term_query in specific_term_queries
    ]
    generic_chunk_matches = [
        DocumentChunk.search_vector.op("@@")(term_query)
        for term_query in generic_term_queries
    ]
    specific_document_matches = [
        Document.search_vector.op("@@")(term_query)
        for term_query in specific_term_queries
    ]
    generic_document_matches = [
        Document.search_vector.op("@@")(term_query)
        for term_query in generic_term_queries
    ]

    specific_chunk_match_count = sum(
        case((match, 1), else_=0) for match in specific_chunk_matches
    )
    generic_chunk_match_count = (
        sum(case((match, 1), else_=0) for match in generic_chunk_matches)
        if generic_chunk_matches
        else 0
    )
    chunk_match_count = (
        specific_chunk_match_count + generic_chunk_match_count
    ).label("lexical_match_count")

    specific_document_match_count = sum(
        case((match, 1), else_=0) for match in specific_document_matches
    )
    generic_document_match_count = (
        sum(case((match, 1), else_=0) for match in generic_document_matches)
        if generic_document_matches
        else 0
    )

    minimum_specific_matches = max(1, math.ceil(len(specific_terms) / 2))

    specific_chunk_rank = sum(
        func.ts_rank_cd(DocumentChunk.search_vector, term_query)
        for term_query in specific_term_queries
    )
    generic_chunk_rank = (
        sum(
            func.ts_rank_cd(DocumentChunk.search_vector, term_query)
            for term_query in generic_term_queries
        )
        if generic_term_queries
        else 0.0
    )
    specific_document_rank = sum(
        func.ts_rank_cd(Document.search_vector, term_query)
        for term_query in specific_term_queries
    )
    generic_document_rank = (
        sum(
            func.ts_rank_cd(Document.search_vector, term_query)
            for term_query in generic_term_queries
        )
        if generic_term_queries
        else 0.0
    )

    phrase_query = func.phraseto_tsquery("english", " ".join(terms))
    phrase_match = DocumentChunk.search_vector.op("@@")(phrase_query)
    phrase_rank = func.ts_rank_cd(
        DocumentChunk.search_vector, phrase_query
    )

    lexical_score = (
        (specific_chunk_match_count * 2.5)
        + (generic_chunk_match_count * 0.5)
        + (specific_document_match_count * 1.0)
        + (generic_document_match_count * 0.25)
        + (specific_chunk_rank * 2.0)
        + (generic_chunk_rank * 0.5)
        + (specific_document_rank * 0.75)
        + (generic_document_rank * 0.2)
        + (case((phrase_match, 1.0), else_=0.0) * 2.0)
        + (phrase_rank * 2.0)
    ).label("lexical_score")

    lexical_coverage = (
        specific_chunk_match_count.cast(Float) / float(len(specific_terms))
    ).label("lexical_coverage")

    statement = (
        select(
            *_chunk_document_columns(),
            lexical_score,
            chunk_match_count,
            lexical_coverage,
            phrase_match.label("lexical_phrase_match"),
        )
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(
            Document.processing_status == "completed",
            specific_chunk_match_count >= minimum_specific_matches,
        )
        .order_by(
            lexical_score.desc(),
            specific_chunk_match_count.desc(),
            chunk_match_count.desc(),
            DocumentChunk.id,
        )
        .limit(limit)
    )

    with SessionLocal() as session:
        results = session.execute(statement).all()

    search_results = []
    for result in results:
        row = result._mapping
        search_results.append(
            _chunk_result_mapping(
                row,
                lexical_score=row["lexical_score"],
                lexical_match_count=row["lexical_match_count"],
                lexical_coverage=row["lexical_coverage"],
                lexical_phrase_match=row["lexical_phrase_match"],
            )
        )
    return search_results


def _table_columns():
    """Columns shared by semantic and lexical table retrieval."""
    return (
        DocumentTable.id.label("table_id"),
        DocumentTable.document_id,
        DocumentTable.table_index,
        DocumentTable.table_number,
        DocumentTable.table_title,
        DocumentTable.section_title,
        DocumentTable.parent_section_title,
        DocumentTable.page_start,
        DocumentTable.page_end,
        DocumentTable.column_headers,
        DocumentTable.table_data,
        DocumentTable.raw_table_data,
        DocumentTable.table_text,
        DocumentTable.footnotes,
        DocumentTable.page_fragments,
        DocumentTable.coordinates,
        Document.title,
        Document.abstract,
        Document.authors,
        Document.published_date,
        Document.source_name,
        Document.source_url,
        Document.pdf_url,
        Document.file_path,
        Document.original_filename,
    )


def _table_result_mapping(
    row,
    *,
    distance=None,
    lexical_score=None,
    lexical_match_count=None,
):
    """Convert a selected table row into the common repository result shape."""
    item = {
        "table_id": row["table_id"],
        "document_id": row["document_id"],
        "table_index": row["table_index"],
        "table_number": row["table_number"],
        "table_title": row["table_title"],
        "section_title": row["section_title"],
        "parent_section_title": row["parent_section_title"],
        "page_start": row["page_start"],
        "page_end": row["page_end"],
        "column_headers": row["column_headers"],
        "table_data": row["table_data"],
        "raw_table_data": row["raw_table_data"],
        "table_text": row["table_text"],
        "footnotes": row["footnotes"],
        "page_fragments": row["page_fragments"],
        "coordinates": row["coordinates"],
        "title": row["title"],
        "abstract": row["abstract"],
        "authors": row["authors"],
        "published_date": row["published_date"],
        "source_name": row["source_name"],
        "source_url": row["source_url"],
        "pdf_url": row["pdf_url"],
        "file_path": row["file_path"],
        "original_filename": row["original_filename"],
    }
    if distance is not None:
        cosine_distance = float(distance)
        item["cosine_distance"] = cosine_distance
        item["similarity_score"] = 1.0 - cosine_distance
    if lexical_score is not None:
        item["lexical_score"] = float(lexical_score)
    if lexical_match_count is not None:
        item["lexical_match_count"] = int(lexical_match_count)
    return item


def semantic_table_search(query_embedding, limit=10):
    """Retrieve semantically relevant structured tables."""
    query_embedding = validate_query_embedding(query_embedding)
    if limit <= 0:
        raise ValueError("Search limit must be greater than 0.")

    distance = DocumentTable.embedding.cosine_distance(
        query_embedding
    ).label("distance")
    statement = (
        select(*_table_columns(), distance)
        .join(Document, Document.id == DocumentTable.document_id)
        .where(Document.processing_status == "completed")
        .order_by(distance.asc())
        .limit(limit)
    )
    with SessionLocal() as session:
        results = session.execute(statement).all()

    return [
        _table_result_mapping(
            result._mapping,
            distance=result._mapping["distance"],
        )
        for result in results
    ]


def lexical_table_search(query, limit=40):
    """Retrieve structured tables matching specific query terms."""
    if limit <= 0:
        raise ValueError("Search limit must be greater than 0.")

    _, terms = extract_lexical_terms(query)
    specific_terms, generic_terms = partition_lexical_terms(terms)

    table_search_vector = func.to_tsvector(
        "english",
        func.coalesce(DocumentTable.table_title, "")
        + " "
        + func.coalesce(DocumentTable.section_title, "")
        + " "
        + func.coalesce(DocumentTable.parent_section_title, "")
        + " "
        + func.coalesce(DocumentTable.table_text, ""),
    )

    specific_term_queries = [
        func.plainto_tsquery("english", term)
        for term in specific_terms
    ]
    generic_term_queries = [
        func.plainto_tsquery("english", term)
        for term in generic_terms
    ]

    specific_table_matches = [
        table_search_vector.op("@@")(term_query)
        for term_query in specific_term_queries
    ]
    generic_table_matches = [
        table_search_vector.op("@@")(term_query)
        for term_query in generic_term_queries
    ]
    specific_doc_matches = [
        Document.search_vector.op("@@")(term_query)
        for term_query in specific_term_queries
    ]

    specific_table_match_count = sum(
        case((match, 1), else_=0) for match in specific_table_matches
    )
    generic_table_match_count = (
        sum(case((match, 1), else_=0) for match in generic_table_matches)
        if generic_table_matches
        else 0
    )
    specific_doc_match_count = sum(
        case((match, 1), else_=0) for match in specific_doc_matches
    )

    # Require table text/title itself to match at least one specific term,
    # and combined table+document matches to cover at least half of specific terms.
    combined_specific_coverage = sum(
        case((or_(tm, dm), 1), else_=0)
        for tm, dm in zip(specific_table_matches, specific_doc_matches)
    )
    minimum_combined = max(1, math.ceil(len(specific_terms) / 2))

    table_rank = sum(
        func.ts_rank_cd(table_search_vector, term_query)
        for term_query in specific_term_queries
    )

    lexical_score = (
        (specific_table_match_count * 2.5)
        + (generic_table_match_count * 0.5)
        + (specific_doc_match_count * 1.0)
        + (table_rank * 2.0)
    ).label("lexical_score")

    total_matches = (
        specific_table_match_count + generic_table_match_count
    ).label("lexical_match_count")

    statement = (
        select(*_table_columns(), lexical_score, total_matches)
        .join(Document, Document.id == DocumentTable.document_id)
        .where(
            Document.processing_status == "completed",
            specific_table_match_count >= 1,
            combined_specific_coverage >= minimum_combined,
        )
        .order_by(
            lexical_score.desc(),
            specific_table_match_count.desc(),
            DocumentTable.id,
        )
        .limit(limit)
    )

    with SessionLocal() as session:
        results = session.execute(statement).all()

    return [
        _table_result_mapping(
            result._mapping,
            lexical_score=result._mapping["lexical_score"],
            lexical_match_count=result._mapping["lexical_match_count"],
        )
        for result in results
    ]


def get_original_pages_for_chunks(chunks):
    """Retrieve canonical original PDF page text for matched chunks."""
    if not chunks:
        return {}

    conditions = []
    for chunk in chunks:
        conditions.append(
            and_(
                DocumentPage.document_id == chunk["document_id"],
                DocumentPage.page_number >= chunk["page_start"],
                DocumentPage.page_number <= chunk["page_end"],
            )
        )

    statement = (
        select(
            DocumentPage.document_id,
            DocumentPage.page_number,
            DocumentPage.original_text,
        )
        .where(or_(*conditions))
        .order_by(DocumentPage.document_id, DocumentPage.page_number)
    )
    with SessionLocal() as session:
        results = session.execute(statement).all()

    original_pages = {}
    for result in results:
        original_pages[(result.document_id, result.page_number)] = {
            "page_number": result.page_number,
            "content": result.original_text,
        }
    return original_pages


def get_document_summary_fallbacks(document_ids):
    """Fetch opening/abstract chunk text for candidate documents lacking abstracts."""
    if not document_ids:
        return {}

    statement = (
        select(
            DocumentChunk.document_id,
            DocumentChunk.chunk_index,
            DocumentChunk.section_title,
            DocumentChunk.content,
        )
        .where(
            DocumentChunk.document_id.in_(list(document_ids)),
            DocumentChunk.chunk_index <= 2,
        )
        .order_by(DocumentChunk.document_id, DocumentChunk.chunk_index.asc())
    )
    with SessionLocal() as session:
        rows = session.execute(statement).all()

    summaries = {}
    for row in rows:
        doc_id = row.document_id
        section = (row.section_title or "").strip().lower()
        # Prefer explicit Abstract chunks over arbitrary chunk 1.
        if doc_id not in summaries or section.startswith("abstract"):
            summaries[doc_id] = row.content
    return summaries


# --------------------------------------------------
# Full-document evidence loading for summarization
# --------------------------------------------------


def get_document_metadata(document_id):
    """Return the header metadata for one document, or None if absent.

    Used to build a single-document summary on demand (progressive
    search UI) without re-running retrieval.
    """
    from uuid import UUID

    try:
        document_uuid = UUID(str(document_id))
    except (ValueError, TypeError, AttributeError):
        return None

    with SessionLocal() as session:
        document = session.get(Document, document_uuid)

        if document is None:
            return None

        return {
            "document_id": str(document.id),
            "title": document.title,
            "abstract": document.abstract,
            "authors": document.authors,
            "published_date": document.published_date,
            "source_name": document.source_name,
            "external_id": document.external_id,
            "doi": document.doi,
            "source_url": document.source_url,
            "pdf_url": document.pdf_url,
        }


def get_document_chunks(document_ids, limit_per_document=None):
    """Fetch all stored chunks for the given documents, grouped by document_id.

    Chunks are ordered by chunk_index so section flow (introduction, methods,
    results, discussion) is preserved. ``limit_per_document`` caps the number
    returned per document before query-aligned re-ranking happens downstream.
    """
    if not document_ids:
        return {}

    statement = (
        select(
            DocumentChunk.id.label("chunk_id"),
            DocumentChunk.document_id,
            DocumentChunk.chunk_index,
            DocumentChunk.section_chunk_index,
            DocumentChunk.section_title,
            DocumentChunk.parent_section_title,
            DocumentChunk.page_start,
            DocumentChunk.page_end,
            DocumentChunk.content,
            DocumentChunk.character_count,
            DocumentChunk.source_spans,
        )
        .where(DocumentChunk.document_id.in_(list(document_ids)))
        .order_by(DocumentChunk.document_id, DocumentChunk.chunk_index.asc())
    )
    with SessionLocal() as session:
        rows = session.execute(statement).all()

    chunks_by_doc = defaultdict(list)
    for row in rows:
        doc_id = str(row.document_id)
        chunks_by_doc[doc_id].append({
            "chunk_id": str(row.chunk_id),
            "chunk_index": row.chunk_index,
            "section_chunk_index": row.section_chunk_index,
            "section_title": row.section_title,
            "parent_section_title": row.parent_section_title,
            "page_start": row.page_start,
            "page_end": row.page_end,
            "content": row.content,
            "character_count": row.character_count,
            "source_spans": row.source_spans,
        })

    if limit_per_document is not None and limit_per_document > 0:
        for doc_id in chunks_by_doc:
            chunks_by_doc[doc_id] = chunks_by_doc[doc_id][:limit_per_document]

    return dict(chunks_by_doc)


def _table_result_item(row):
    return {
        "table_id": str(row.table_id),
        "document_id": str(row.document_id),
        "table_index": row.table_index,
        "table_number": row.table_number,
        "table_title": row.table_title,
        "section_title": row.section_title,
        "parent_section_title": row.parent_section_title,
        "page_start": row.page_start,
        "page_end": row.page_end,
        "column_headers": row.column_headers,
        "table_data": row.table_data,
        "raw_table_data": row.raw_table_data,
        "table_text": row.table_text,
        "footnotes": row.footnotes,
        "page_fragments": row.page_fragments,
        "coordinates": row.coordinates,
        "title": row.title,
        "abstract": row.abstract,
        "authors": row.authors,
        "published_date": row.published_date,
        "source_name": row.source_name,
        "source_url": row.source_url,
        "pdf_url": row.pdf_url,
        "file_path": row.file_path,
        "original_filename": row.original_filename,
    }


def get_document_tables(document_ids):
    """Fetch all stored tables for the given documents, grouped by document_id."""
    if not document_ids:
        return {}

    statement = (
        select(*_table_columns())
        .join(Document, DocumentTable.document_id == Document.id)
        .where(DocumentTable.document_id.in_(list(document_ids)))
        .order_by(DocumentTable.document_id, DocumentTable.table_index.asc())
    )
    with SessionLocal() as session:
        rows = session.execute(statement).all()

    tables_by_doc = defaultdict(list)
    for row in rows:
        doc_id = str(row.document_id)
        tables_by_doc[doc_id].append(_table_result_item(row))

    return dict(tables_by_doc)
