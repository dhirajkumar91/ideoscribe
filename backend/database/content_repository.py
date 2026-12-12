
import uuid

from sqlalchemy import delete, select

from database.models import (
    Document,
    DocumentPage,
    DocumentChunk,
    DocumentFigure,
    DocumentTable,
)
from database.session import SessionLocal
from search.search_cache import bump_corpus_version


EMBEDDING_DIMENSION = 768


def _remove_null_bytes(value):
    """
    Remove null bytes recursively from strings stored in PostgreSQL.

    PostgreSQL text and JSONB values cannot contain null characters.
    All other values and data structures are preserved.
    """
    if isinstance(value, str):
        return value.replace("\x00", "")

    if isinstance(value, list):
        return [_remove_null_bytes(item) for item in value]

    if isinstance(value, tuple):
        return [_remove_null_bytes(item) for item in value]

    if isinstance(value, dict):
        return {
            _remove_null_bytes(key): _remove_null_bytes(item)
            for key, item in value.items()
        }

    return value


def _validate_embedding(embedding, record_type, record_index):
    if not isinstance(embedding, (list, tuple)):
        raise ValueError(
            f"Invalid embedding for {record_type} {record_index}."
        )

    if len(embedding) != EMBEDDING_DIMENSION:
        raise ValueError(
            f"{record_type.capitalize()} {record_index} must have "
            f"{EMBEDDING_DIMENSION} embedding values."
        )

    return list(embedding)


def _prepare_pages(
    document_id,
    pages,
    text_blocks,
    text_lines,
    formatted_spans,
    headings,
):
    """
    Prepare one DocumentPage record per extracted PDF page.

    Original page text is stored in original_text.

    Page-level extraction data is grouped using page_number
    and stored in the corresponding JSONB columns.
    """

    if not isinstance(pages, list) or not pages:
        raise ValueError("Pages list cannot be empty.")

    page_data = {}

    for page in pages:
        if not isinstance(page, dict):
            raise ValueError("Each extracted page must be a dictionary.")

        page_number = page.get("page_number")
        original_text = page.get("text")

        if (
            not isinstance(page_number, int)
            or isinstance(page_number, bool)
            or page_number <= 0
        ):
            raise ValueError(
                "Page number must be a positive integer."
            )

        if page_number in page_data:
            raise ValueError(
                f"Duplicate page number: {page_number}."
            )

        if not isinstance(original_text, str):
            raise ValueError(
                f"Original text for page {page_number} must be a string."
            )

        if "\\x00" in original_text:
            raise ValueError(
                f"Page {page_number} contains a null byte. "
                "Sanitize text during PDF extraction before calculating offsets."
            )

        page_data[page_number] = {
            "original_text": original_text,
            "text_blocks": [],
            "text_lines": [],
            "formatted_spans": [],
            "headings": [],
        }

    extraction_collections = {
        "text_blocks": text_blocks,
        "text_lines": text_lines,
        "formatted_spans": formatted_spans,
        "headings": headings,
    }

    for collection_name, collection in extraction_collections.items():
        if collection is None:
            collection = []

        if not isinstance(collection, list):
            raise ValueError(
                f"{collection_name} must be a list."
            )

        for item in collection:
            if not isinstance(item, dict):
                raise ValueError(
                    f"Each item in {collection_name} must be a dictionary."
                )

            page_number = item.get("page_number")

            if (
                not isinstance(page_number, int)
                or isinstance(page_number, bool)
                or page_number <= 0
            ):
                raise ValueError(
                    f"Invalid page number in {collection_name}."
                )

            if page_number not in page_data:
                raise ValueError(
                    f"{collection_name} contains data for page "
                    f"{page_number}, but that page was not extracted."
                )

            page_data[page_number][collection_name].append(
                _remove_null_bytes(item)
            )

    records = []

    for page_number in sorted(page_data):
        data = page_data[page_number]

        records.append(
            DocumentPage(
                document_id=document_id,
                page_number=page_number,
                original_text=data["original_text"],
                text_blocks=data["text_blocks"],
                text_lines=data["text_lines"],
                formatted_spans=data["formatted_spans"],
                headings=data["headings"],
            )
        )

    return records


def _prepare_chunks(document_id, chunks, page_text_by_number):
    """
    Prepare DocumentChunk records and validate their source provenance.

    Every source span must point to an exact substring in the corresponding
    stored page text. Section offsets are also checked against chunk content.
    """

    if not isinstance(chunks, list) or not chunks:
        raise ValueError("Chunks list cannot be empty.")

    records = []

    for chunk in chunks:
        chunk_index = chunk.get("chunk_index")

        embedding = _validate_embedding(
            chunk.get("embedding"),
            "chunk",
            chunk_index,
        )

        content = chunk.get("content")

        if not isinstance(content, str) or not content.strip():
            raise ValueError(
                f"Chunk {chunk_index} has empty content."
            )

        # Do not remove null bytes here: doing so could shift the text relative
        # to source offsets. The extractor must sanitize before offsets exist.
        if "\\x00" in content:
            raise ValueError(
                f"Chunk {chunk_index} contains a null byte. "
                "Sanitize text during PDF extraction before chunking."
            )

        character_count = chunk.get("character_count")

        if (
            not isinstance(character_count, int)
            or isinstance(character_count, bool)
            or len(content) != character_count
        ):
            raise ValueError(
                f"Character count mismatch for chunk {chunk_index}."
            )

        chunk_start = chunk.get("content_start")
        chunk_end = chunk.get("content_end")

        if (
            not isinstance(chunk_start, int)
            or isinstance(chunk_start, bool)
            or not isinstance(chunk_end, int)
            or isinstance(chunk_end, bool)
            or chunk_start < 0
            or chunk_end <= chunk_start
            or chunk_end - chunk_start != len(content)
        ):
            raise ValueError(
                f"Invalid section content offsets for chunk {chunk_index}."
            )

        source_spans = chunk.get("source_spans")

        if not isinstance(source_spans, list) or not source_spans:
            raise ValueError(
                f"Chunk {chunk_index} is missing source_spans."
            )

        validated_spans = []
        source_pages = set()

        for span_index, span in enumerate(source_spans, start=1):
            if not isinstance(span, dict):
                raise ValueError(
                    f"Source span {span_index} in chunk {chunk_index} "
                    "must be a dictionary."
                )

            page_number = span.get("page_number")
            section_start = span.get("section_text_start")
            section_end = span.get("section_text_end")
            page_start = span.get("page_text_start")
            page_end = span.get("page_text_end")

            integer_values = (
                page_number,
                section_start,
                section_end,
                page_start,
                page_end,
            )

            if any(
                not isinstance(value, int) or isinstance(value, bool)
                for value in integer_values
            ):
                raise ValueError(
                    f"Source span {span_index} in chunk {chunk_index} "
                    "has missing or invalid offsets."
                )

            if (
                page_number not in page_text_by_number
                or section_start < chunk_start
                or section_end > chunk_end
                or section_end <= section_start
                or page_start < 0
                or page_end <= page_start
                or page_end > len(page_text_by_number[page_number])
            ):
                raise ValueError(
                    f"Source span {span_index} in chunk {chunk_index} "
                    "has out-of-range provenance."
                )

            # Confirm the source substring is exactly the matching portion
            # of this chunk. This catches offset drift and incorrect mappings.
            chunk_fragment = content[
                section_start - chunk_start:section_end - chunk_start
            ]
            page_fragment = page_text_by_number[page_number][page_start:page_end]

            if page_fragment != chunk_fragment:
                raise ValueError(
                    f"Source span {span_index} in chunk {chunk_index} "
                    "does not match the original page text."
                )

            source_pages.add(page_number)
            validated_spans.append(_remove_null_bytes(span))

        if not source_pages:
            raise ValueError(
                f"Chunk {chunk_index} has no valid source pages."
            )

        if (
            min(source_pages) != chunk.get("page_start")
            or max(source_pages) != chunk.get("page_end")
        ):
            raise ValueError(
                f"Page range does not match source_spans for chunk "
                f"{chunk_index}."
            )

        records.append(
            DocumentChunk(
                document_id=document_id,
                chunk_index=chunk_index,
                section_chunk_index=chunk["section_chunk_index"],
                section_title=chunk["section_title"],
                parent_section_title=chunk.get("parent_section_title"),
                page_start=chunk["page_start"],
                page_end=chunk["page_end"],
                content=content,
                character_count=character_count,
                source_spans=validated_spans,
                embedding=embedding,
            )
        )

    return records


def _prepare_tables(document_id, tables):
    records = []
    seen_indexes = set()

    for table in tables:
        table_index = table.get("table_index")

        if (
            not isinstance(table_index, int)
            or isinstance(table_index, bool)
            or table_index <= 0
        ):
            raise ValueError(
                "Table index must be a positive integer."
            )

        if table_index in seen_indexes:
            raise ValueError(
                f"Duplicate table index: {table_index}."
            )

        seen_indexes.add(table_index)

        # Normalized structured data is preferred.
        # Fall back to table_data for compatibility.
        table_data = table.get("normalized_table_data")

        if table_data is None:
            table_data = table.get("table_data")

        if not isinstance(table_data, list) or not table_data:
            raise ValueError(
                f"Table {table_index} must contain structured row data."
            )

        # Preserve actual original extraction separately.
        raw_table_data = table.get("raw_table_data")

        if raw_table_data is None:
            raw_table_data = table.get("original_data")

        if raw_table_data is None:
            raw_table_data = table.get("data")

        if raw_table_data is not None and not isinstance(
            raw_table_data, list
        ):
            raise ValueError(
                f"Raw table data for table {table_index} must be a list."
            )

        table_text = table.get("table_text")

        if not isinstance(table_text, str) or not table_text.strip():
            raise ValueError(
                f"Table {table_index} has empty searchable text."
            )

        embedding = _validate_embedding(
            table.get("embedding"),
            "table",
            table_index,
        )

        page_start = table.get("page_start")
        page_end = table.get("page_end")

        if (
            not isinstance(page_start, int)
            or isinstance(page_start, bool)
            or not isinstance(page_end, int)
            or isinstance(page_end, bool)
            or page_start <= 0
            or page_end < page_start
        ):
            raise ValueError(
                f"Invalid page range for table {table_index}."
            )

        records.append(
            DocumentTable(
                document_id=document_id,
                table_index=table_index,
                table_number=table.get("table_number"),
                table_title=table.get("table_title"),
                section_title=table.get("section_title"),
                parent_section_title=table.get("parent_section_title"),
                page_start=page_start,
                page_end=page_end,
                column_headers=_remove_null_bytes(
                    table.get("column_headers")
                ),
                raw_table_data=_remove_null_bytes(raw_table_data),
                table_data=_remove_null_bytes(table_data),
                table_text=_remove_null_bytes(table_text),
                footnotes=_remove_null_bytes(table.get("footnotes")),
                page_fragments=_remove_null_bytes(
                    table.get("page_fragments")
                ),
                coordinates=_remove_null_bytes(
                    table.get("coordinates")
                ),
                embedding=embedding,
            )
        )

    return records


def _prepare_figures(document_id, figures):
    """
    Figure rows for insertion. Unlike tables, a figure without search text or
    embedding is still stored (it is listed for its document and shown with
    its image); it is simply not retrieved semantically.
    """
    records = []
    seen_indexes = set()

    for figure in figures:
        figure_index = figure.get("figure_index")

        if (
            not isinstance(figure_index, int)
            or isinstance(figure_index, bool)
            or figure_index <= 0
        ):
            raise ValueError("Figure index must be a positive integer.")

        if figure_index in seen_indexes:
            raise ValueError(f"Duplicate figure index: {figure_index}.")

        seen_indexes.add(figure_index)

        page_number = figure.get("page_number")

        if (
            not isinstance(page_number, int)
            or isinstance(page_number, bool)
            or page_number <= 0
        ):
            raise ValueError(f"Invalid page number for figure {figure_index}.")

        embedding = figure.get("embedding")

        if embedding is not None:
            embedding = _validate_embedding(embedding, "figure", figure_index)

        records.append(
            DocumentFigure(
                document_id=document_id,
                figure_index=figure_index,
                figure_number=figure.get("figure_number"),
                page_number=page_number,
                bbox=_remove_null_bytes(figure.get("bbox")),
                image_path=figure.get("image_path"),
                image_width=figure.get("image_width"),
                image_height=figure.get("image_height"),
                image_hash=figure.get("image_hash"),
                figure_type=figure.get("figure_type") or "other",
                caption=_remove_null_bytes(figure.get("caption")),
                referenced_by=_remove_null_bytes(figure.get("referenced_by")),
                description=_remove_null_bytes(figure.get("description")),
                data_json=_remove_null_bytes(figure.get("data_json")),
                latex=_remove_null_bytes(figure.get("latex")),
                method=figure.get("method"),
                confidence=figure.get("confidence"),
                status=figure.get("status") or "extracted",
                error=_remove_null_bytes(figure.get("error")),
                search_text=_remove_null_bytes(figure.get("search_text")),
                embedding=embedding,
            )
        )

    return records


def replace_document_figures(document_id, figures):
    """
    Replace only the figures of a document (used to backfill figures for
    documents processed before figure extraction existed).
    """
    document_id = uuid.UUID(str(document_id))
    figure_records = _prepare_figures(document_id, figures)

    with SessionLocal.begin() as session:
        session.execute(
            delete(DocumentFigure).where(
                DocumentFigure.document_id == document_id
            )
        )
        session.add_all(figure_records)

    bump_corpus_version()

    return len(figure_records)


def save_document_content(
    document_id,
    pages,
    chunks,
    tables,
    text_blocks=None,
    text_lines=None,
    formatted_spans=None,
    headings=None,
    figures=None,
):
    """
    Replace all stored pages, chunks and tables for a document.

    Figures are replaced in the same transaction when `figures` is a list.
    When it is None (figure extraction disabled or failed) stored figures
    are left as they are.

    All three record types are replaced in one transaction.

    If any database operation fails, previous records remain unchanged.

    Pages:
        Original PDF page text and associated extraction metadata.

    Chunks:
        Text chunks and embeddings used for semantic retrieval.

    Tables:
        Structured table data and embeddings used for table retrieval.

    Returns:
        {
            "page_count": int,
            "chunk_count": int,
            "table_count": int
        }
    """

    document_id = uuid.UUID(str(document_id))

    # Prepare and validate everything before opening the transaction.
    page_records = _prepare_pages(
        document_id=document_id,
        pages=pages,
        text_blocks=text_blocks,
        text_lines=text_lines,
        formatted_spans=formatted_spans,
        headings=headings,
    )

    # Validate chunk provenance against the exact page text that will be
    # persisted in DocumentPage.original_text.
    page_text_by_number = {
        record.page_number: record.original_text
        for record in page_records
    }

    chunk_records = _prepare_chunks(
        document_id=document_id,
        chunks=chunks,
        page_text_by_number=page_text_by_number,
    )

    table_records = _prepare_tables(document_id, tables)

    figure_records = (
        _prepare_figures(document_id, figures)
        if figures is not None
        else None
    )

    with SessionLocal.begin() as session:

        document = session.scalar(
            select(Document).where(Document.id == document_id)
        )

        if document is None:
            raise ValueError(
                f"Document not found in database: {document_id}"
            )

        # Delete previous extracted content.
        session.execute(
            delete(DocumentPage).where(
                DocumentPage.document_id == document_id
            )
        )

        session.execute(
            delete(DocumentChunk).where(
                DocumentChunk.document_id == document_id
            )
        )

        session.execute(
            delete(DocumentTable).where(
                DocumentTable.document_id == document_id
            )
        )

        if figure_records is not None:
            session.execute(
                delete(DocumentFigure).where(
                    DocumentFigure.document_id == document_id
                )
            )

        # Insert replacement content.
        session.add_all(page_records)
        session.add_all(chunk_records)
        session.add_all(table_records)

        if figure_records is not None:
            session.add_all(figure_records)

    # Searchable corpus content changed (old content replaced above):
    # previously cached search/summary results must not be served.
    bump_corpus_version()

    return {
        "page_count": len(page_records),
        "chunk_count": len(chunk_records),
        "table_count": len(table_records),
        "figure_count": (
            len(figure_records) if figure_records is not None else None
        ),
    }
