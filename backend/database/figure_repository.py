"""Figure retrieval: hybrid search candidates, per-document lists, details."""

from __future__ import annotations

import math
from collections import defaultdict

from sqlalchemy import case, func, or_, select

from database.models import Document, DocumentFigure
from database.search_repository import (
    extract_lexical_terms,
    partition_lexical_terms,
    validate_query_embedding,
)
from database.session import SessionLocal


# Words that describe figures in general. Every figure's search text says
# "Figure N (<type>)", so these must not qualify a figure on their own.
FIGURE_GENERIC_TERMS = {
    "chart", "charts", "diagram", "diagrams", "fig", "figure", "figures",
    "graph", "graphs", "illustration", "illustrations", "image", "images",
    "picture", "pictures", "plot", "plots", "show", "showing", "shows",
    "visual", "visualisation", "visualization", "visualizations",
}

# Figures shown to users: images that were written successfully.
_DISPLAYABLE = (
    DocumentFigure.status != "failed",
    DocumentFigure.image_path.is_not(None),
)


def _figure_columns():
    return (
        DocumentFigure.id.label("figure_id"),
        DocumentFigure.document_id,
        DocumentFigure.figure_index,
        DocumentFigure.figure_number,
        DocumentFigure.page_number,
        DocumentFigure.bbox,
        DocumentFigure.image_width,
        DocumentFigure.image_height,
        DocumentFigure.figure_type,
        DocumentFigure.caption,
        DocumentFigure.referenced_by,
        DocumentFigure.description,
        DocumentFigure.data_json,
        DocumentFigure.latex,
        DocumentFigure.method,
        DocumentFigure.confidence,
        DocumentFigure.status,
        DocumentFigure.search_text,
        Document.title,
        Document.abstract,
        Document.source_name,
        Document.source_url,
        Document.pdf_url,
    )


def _figure_item(row, *, distance=None, lexical_score=None, lexical_match_count=None):
    item = {
        "content_type": "figure",
        "figure_id": str(row["figure_id"]),
        "document_id": str(row["document_id"]),
        "figure_index": row["figure_index"],
        "figure_number": row["figure_number"],
        "page_number": row["page_number"],
        "bbox": row["bbox"],
        "image_width": row["image_width"],
        "image_height": row["image_height"],
        "figure_type": row["figure_type"],
        "caption": row["caption"],
        "referenced_by": [
            line for line in (row["referenced_by"] or "").splitlines() if line.strip()
        ],
        "description": row["description"],
        "data_json": row["data_json"],
        "latex": row["latex"],
        "method": row["method"],
        "confidence": row["confidence"],
        "status": row["status"],
        "search_text": row["search_text"],
        "title": row["title"],
        "abstract": row["abstract"],
        "source_name": row["source_name"],
        "source_url": row["source_url"],
        "pdf_url": row["pdf_url"],
    }
    if distance is not None:
        item["cosine_distance"] = float(distance)
        item["similarity_score"] = 1.0 - float(distance)
    if lexical_score is not None:
        item["lexical_score"] = float(lexical_score)
    if lexical_match_count is not None:
        item["lexical_match_count"] = int(lexical_match_count)
    return item


def semantic_figure_search(query_embedding, limit=20):
    """Figures whose search-text embedding is closest to the query."""
    query_embedding = validate_query_embedding(query_embedding)
    if limit <= 0:
        raise ValueError("Search limit must be greater than 0.")

    distance = DocumentFigure.embedding.cosine_distance(query_embedding).label("distance")
    statement = (
        select(*_figure_columns(), distance)
        .join(Document, Document.id == DocumentFigure.document_id)
        .where(
            Document.processing_status == "completed",
            DocumentFigure.embedding.is_not(None),
            *_DISPLAYABLE,
        )
        .order_by(distance.asc())
        .limit(limit)
    )
    with SessionLocal() as session:
        rows = session.execute(statement).all()

    return [
        _figure_item(row._mapping, distance=row._mapping["distance"])
        for row in rows
    ]


def lexical_figure_search(query, limit=20):
    """
    Figures whose caption / citing sentences / description match the query's
    specific terms (same coverage rules as table search). Generic figure
    words ("chart", "figure") never qualify a figure by themselves.
    """
    if limit <= 0:
        raise ValueError("Search limit must be greater than 0.")

    try:
        _, terms = extract_lexical_terms(query)
    except ValueError:
        return []

    figure_terms = [term for term in terms if term not in FIGURE_GENERIC_TERMS]
    if not figure_terms:
        return []
    specific_terms, generic_terms = partition_lexical_terms(figure_terms)

    vector = DocumentFigure.search_vector
    specific_queries = [func.plainto_tsquery("english", term) for term in specific_terms]
    generic_queries = [func.plainto_tsquery("english", term) for term in generic_terms]

    specific_matches = [vector.op("@@")(q) for q in specific_queries]
    generic_matches = [vector.op("@@")(q) for q in generic_queries]
    document_matches = [Document.search_vector.op("@@")(q) for q in specific_queries]

    specific_count = sum(case((match, 1), else_=0) for match in specific_matches)
    generic_count = (
        sum(case((match, 1), else_=0) for match in generic_matches)
        if generic_matches else 0
    )
    document_count = sum(case((match, 1), else_=0) for match in document_matches)
    combined_coverage = sum(
        case((or_(fm, dm), 1), else_=0)
        for fm, dm in zip(specific_matches, document_matches)
    )
    minimum_combined = max(1, math.ceil(len(specific_terms) / 2))
    rank = sum(func.ts_rank_cd(vector, q) for q in specific_queries)

    lexical_score = (
        specific_count * 2.5
        + generic_count * 0.5
        + document_count * 1.0
        + rank * 2.0
    ).label("lexical_score")
    match_count = (specific_count + generic_count).label("lexical_match_count")

    statement = (
        select(*_figure_columns(), lexical_score, match_count)
        .join(Document, Document.id == DocumentFigure.document_id)
        .where(
            Document.processing_status == "completed",
            DocumentFigure.search_text.is_not(None),
            *_DISPLAYABLE,
            specific_count >= 1,
            combined_coverage >= minimum_combined,
        )
        .order_by(lexical_score.desc(), DocumentFigure.id)
        .limit(limit)
    )
    with SessionLocal() as session:
        rows = session.execute(statement).all()

    return [
        _figure_item(
            row._mapping,
            lexical_score=row._mapping["lexical_score"],
            lexical_match_count=row._mapping["lexical_match_count"],
        )
        for row in rows
    ]


def get_figures_by_number(document_numbers):
    """
    {(document_id, figure_number): figure} for the given pairs, used to
    attach figures that retrieved passages cite ("as shown in Fig. 3").
    """
    pairs = {(str(doc_id), int(number)) for doc_id, number in document_numbers if number}
    if not pairs:
        return {}

    document_ids = sorted({doc_id for doc_id, _ in pairs})
    statement = (
        select(*_figure_columns())
        .join(Document, Document.id == DocumentFigure.document_id)
        .where(
            DocumentFigure.document_id.in_(document_ids),
            DocumentFigure.figure_number.in_(sorted({n for _, n in pairs})),
            *_DISPLAYABLE,
        )
        .order_by(DocumentFigure.document_id, DocumentFigure.figure_index)
    )
    with SessionLocal() as session:
        rows = session.execute(statement).all()

    found = {}
    for row in rows:
        item = _figure_item(row._mapping)
        key = (item["document_id"], item["figure_number"])
        if key in pairs and key not in found:
            found[key] = item
    return found


def list_document_figures(document_id):
    """All displayable figures of one completed document, in reading order."""
    statement = (
        select(*_figure_columns())
        .join(Document, Document.id == DocumentFigure.document_id)
        .where(
            DocumentFigure.document_id == document_id,
            Document.processing_status == "completed",
            *_DISPLAYABLE,
        )
        .order_by(DocumentFigure.figure_index)
    )
    with SessionLocal() as session:
        rows = session.execute(statement).all()
    return [_figure_item(row._mapping) for row in rows]


def get_figure(figure_id):
    """One figure with its stored image file name, or None."""
    statement = (
        select(*_figure_columns(), DocumentFigure.image_path)
        .join(Document, Document.id == DocumentFigure.document_id)
        .where(
            DocumentFigure.id == figure_id,
            Document.processing_status == "completed",
        )
    )
    with SessionLocal() as session:
        row = session.execute(statement).first()
    if row is None:
        return None
    item = _figure_item(row._mapping)
    item["image_path"] = row._mapping["image_path"]
    return item


def count_figures_by_document(document_ids):
    """{document_id: displayable figure count}."""
    if not document_ids:
        return {}
    statement = (
        select(DocumentFigure.document_id, func.count(DocumentFigure.id))
        .where(DocumentFigure.document_id.in_(list(document_ids)), *_DISPLAYABLE)
        .group_by(DocumentFigure.document_id)
    )
    with SessionLocal() as session:
        rows = session.execute(statement).all()
    counts = defaultdict(int)
    for document_id, count in rows:
        counts[str(document_id)] = int(count)
    return dict(counts)
