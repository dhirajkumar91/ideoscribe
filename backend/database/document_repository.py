from datetime import datetime, timedelta, timezone
from pathlib import Path

import file_storage
from sqlalchemy import select, update, or_, and_, func
from sqlalchemy.exc import IntegrityError

from database.models import Document
from database.session import SessionLocal
from retrieval.cache import bump_corpus_version

# Library PDFs of STORAGE_MODE=local, and unfinished downloads in both modes.
DOWNLOADS_DIR = file_storage.PAPERS_DIR


def resolve_document_path(stored_path):
    """
    Where the document's PDF is: a path on this machine, or its short name
    (papers/x.pdf) when it is kept in R2. See file_storage.resolve.
    """

    return file_storage.resolve(stored_path, file_storage.PAPERS)


def calculate_file_hash(file_path):
    """
    Calculate SHA-256 hash without loading the entire file into memory.
    """

    return file_storage.file_sha256(file_path)


def save_document_metadata(
    file_path,
    pdf_url,
    source_name,
    title=None,
    abstract=None,
    authors=None,
    published_date=None,
    external_id=None,
    source_url=None,
    matched_keywords=None,
    doi=None,
    file_hash=None,
):
    """
    Save downloaded PDF metadata in PostgreSQL.

    file_path is the short name returned by file_storage.save_new_file, or
    the path of a PDF on this machine.

    file_hash may be passed when the caller already computed the file's
    SHA-256 (for example while downloading it); otherwise it is computed here.

    Returns:
        Dictionary containing status and document ID.
    """

    original_filename = file_storage.file_name(file_path)

    if not original_filename.lower().endswith(".pdf"):
        raise ValueError("Only PDF files can be registered.")

    if file_storage.is_stored_name(file_path):
        stored_path = str(file_path)

        if not file_hash:
            with file_storage.LocalFiles() as files:
                file_hash = calculate_file_hash(files.path(stored_path))

        file_size = file_storage.size(stored_path)

    else:
        local_path = Path(file_path).resolve()

        if not local_path.exists():
            raise FileNotFoundError(
                f"Downloaded file not found: {local_path}"
            )

        if not file_hash:
            file_hash = calculate_file_hash(local_path)

        file_size = local_path.stat().st_size
        stored_path = str(local_path)

        # A PDF already in the local library folder gets its short name.
        if (
            not file_storage.is_remote()
            and local_path.parent == DOWNLOADS_DIR.resolve()
        ):
            stored_path = file_storage.stored_name(
                file_storage.PAPERS, local_path.name
            )

    with SessionLocal() as session:

        # Check whether this exact PDF already exists.
        existing_document = session.scalar(
            select(Document).where(
                Document.file_hash == file_hash
            )
        )

        if existing_document:
            return {
                "status": "duplicate",
                "document_id": str(existing_document.id),
            }

        document = Document(
            title=title,
            abstract=abstract,
            authors=authors,
            published_date=published_date,
            source_name=source_name,
            external_id=external_id,
            source_url=source_url,
            pdf_url=pdf_url,
            original_filename=original_filename,
            file_path=stored_path,
            file_hash=file_hash,
            file_size=file_size,
            content_type="application/pdf",
            matched_keywords=matched_keywords,
            doi=doi,

            # Processing tracking initialization
            processing_status="pending",
            chunk_count=0,
            processed_at=None,
            processing_started_at=None,
            processing_error=None,
        )

        try:
            session.add(document)
            session.commit()

            bump_corpus_version()

            return {
                "status": "saved",
                "document_id": str(document.id),
            }

        except IntegrityError:
            session.rollback()

            # Handles a duplicate inserted concurrently.
            existing_document = session.scalar(
                select(Document).where(
                    Document.file_hash == file_hash
                )
            )

            if existing_document:
                return {
                    "status": "duplicate",
                    "document_id": str(existing_document.id),
                }

            raise


def find_existing_document(pdf_url=None, external_id=None, title=None):
    """
    Find a registered document for paper metadata, before downloading it.

    Matches the exact PDF URL, or the same external ID together with the
    same title (case-insensitive). The title is required with the ID since
    plain numeric IDs from different sources could collide. DOI alone is
    not used: arXiv versions (v1, v2) share a DOI but are separate PDFs.

    Returns {"document_id", "original_filename", "source_name"} or None.
    """

    conditions = []

    if pdf_url and str(pdf_url).strip():
        conditions.append(Document.pdf_url == str(pdf_url).strip())

    if (
        external_id and str(external_id).strip()
        and title and str(title).strip()
    ):
        conditions.append(
            and_(
                Document.external_id == str(external_id).strip(),
                func.lower(Document.title) == str(title).strip().lower(),
            )
        )

    if not conditions:
        return None

    with SessionLocal() as session:
        document = session.scalars(
            select(Document)
            .where(or_(*conditions))
            .order_by(Document.created_at.asc())
            .limit(1)
        ).first()

        if document is None:
            return None

        return {
            "document_id": str(document.id),
            "original_filename": document.original_filename,
            "source_name": document.source_name,
        }


def get_pending_documents(limit=10):
    """
    Retrieve documents awaiting processing.

    Args:
        limit: Maximum number of documents to retrieve.

    Returns:
        List of dictionaries containing document information.
    """

    with SessionLocal() as session:
        documents = session.scalars(
            select(Document)
            .where(Document.processing_status == "pending")
            .order_by(Document.created_at.asc())
            .limit(limit)
        ).all()

        return [
            {
                "document_id": str(document.id),
                "file_path": resolve_document_path(document.file_path),
                "title": document.title,
                "original_filename": document.original_filename,
            }
            for document in documents
        ]


def get_pending_documents_by_ids(document_ids):
    """
    Retrieve the given documents that are still pending, in the given order.

    IDs that do not exist or have another status are left out.
    """

    with SessionLocal() as session:
        documents = session.scalars(
            select(Document).where(
                Document.id.in_(document_ids),
                Document.processing_status == "pending",
            )
        ).all()

        by_id = {document.id: document for document in documents}

        return [
            {
                "document_id": str(document.id),
                "file_path": resolve_document_path(document.file_path),
                "title": document.title,
                "original_filename": document.original_filename,
            }
            for document in (by_id.get(item) for item in document_ids)
            if document is not None
        ]


def update_document_processing_status(
    document_id,
    status,
    chunk_count=None,
    processed_at=None,
    processing_error=None,
):
    """
    Update document processing status and related fields.

    Args:
        document_id: UUID of the document.
        status: pending, processing, completed, or failed.
        chunk_count: Number of stored chunks.
        processed_at: Processing completion timestamp.
        processing_error: Error details if processing fails.

    Returns:
        True if the document was updated, otherwise False.
    """

    from uuid import UUID

    allowed_statuses = {
        "pending",
        "processing",
        "completed",
        "failed",
    }

    if status not in allowed_statuses:
        raise ValueError(f"Invalid processing status: {status}")

    document_id = UUID(str(document_id))

    # Track when processing begins.
    if status == "processing":
        processing_started_at = datetime.now(timezone.utc)
    else:
        processing_started_at = None

    with SessionLocal() as session:

        document = session.get(Document, document_id)

        if document is None:
            return False

        document.processing_status = status

        if chunk_count is not None:
            document.chunk_count = chunk_count

        document.processed_at = processed_at
        document.processing_started_at = processing_started_at
        document.processing_error = processing_error

        session.commit()

        # Status transitions (completed/failed/pending) change which
        # documents are searchable; invalidate cached search results.
        bump_corpus_version()

        return True


def claim_document_for_processing(document_id):
    """
    Atomically claim a pending document for processing.

    Returns:
        True if the document was successfully claimed.
        False if the document is not pending or doesn't exist.
    """

    from uuid import UUID

    document_id = UUID(str(document_id))

    with SessionLocal.begin() as session:

        result = session.execute(
            update(Document)
            .where(
                Document.id == document_id,
                Document.processing_status == "pending",
            )
            .values(
                processing_status="processing",
                processing_started_at=datetime.now(timezone.utc),
                processed_at=None,
                processing_error=None,
            )
        )

        return result.rowcount == 1



def recover_stale_documents(stale_after_minutes=30):
    """
    Reset documents stuck in processing beyond the specified timeout.

    Uses processing_started_at as the primary timestamp.
    Falls back to created_at for older records where
    processing_started_at is NULL.
    """

    if stale_after_minutes <= 0:
        raise ValueError(
            "stale_after_minutes must be greater than 0."
        )

    cutoff_time = datetime.now(timezone.utc) - timedelta(
        minutes=stale_after_minutes
    )

    with SessionLocal.begin() as session:

        result = session.execute(
            update(Document)
            .where(
                Document.processing_status == "processing",
                or_(
                    Document.processing_started_at < cutoff_time,
                    and_(
                        Document.processing_started_at.is_(None),
                        Document.created_at < cutoff_time,
                    ),
                ),
            )
            .values(
                processing_status="pending",
                processing_started_at=None,
                processed_at=None,
                processing_error=(
                    f"Recovered after being stuck in processing "
                    f"for more than {stale_after_minutes} minutes."
                ),
            )
        )

        recovered_count = result.rowcount or 0

    if recovered_count:
        print(
            f"Stale documents recovered: {recovered_count}"
        )

    return recovered_count



DOCUMENT_STATUSES = ("pending", "processing", "completed", "failed")


def _escape_like(value):
    """Escape LIKE wildcards so user input matches literally."""

    return (
        value.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )


def _document_search_condition(search):
    """
    Build a filter matching documents whose title, filename, source, DOI,
    external ID or authors contain every word of the search text
    (case-insensitive). Returns None for empty search text.

    Each word may match a different field, so "shu fake news" finds a
    paper titled "Fake News ..." by author "Kai Shu".
    """

    terms = [term for term in (search or "").split() if term]

    if not terms:
        return None

    conditions = []

    for term in terms[:10]:
        pattern = f"%{_escape_like(term)}%"
        conditions.append(
            or_(
                Document.title.ilike(pattern, escape="\\"),
                Document.original_filename.ilike(pattern, escape="\\"),
                Document.source_name.ilike(pattern, escape="\\"),
                # "semantic scholar" should match the key "semantic_scholar".
                func.replace(Document.source_name, "_", " ").ilike(
                    pattern, escape="\\"
                ),
                Document.doi.ilike(pattern, escape="\\"),
                Document.external_id.ilike(pattern, escape="\\"),
                func.array_to_string(Document.authors, " ").ilike(
                    pattern, escape="\\"
                ),
            )
        )

    return and_(*conditions)


def list_documents_page(limit=25, offset=0, search=None, status=None):
    """
    One page of the document library, newest first, plus the counts the
    admin Documents page needs.

    Args:
        limit: Page size.
        offset: Number of matching documents to skip.
        search: Optional text matched against title, filename, source,
            DOI, external ID and authors (every word must match).
        status: Optional processing status to filter by.

    Returns:
        {
            "documents": [...],            # this page
            "total": int,                  # documents matching search + status
            "status_counts": {...},        # matches per status for the search
                                           # (ignores the status filter)
            "library": {...},              # whole-library totals
        }
    """

    search_condition = _document_search_condition(search)

    with SessionLocal() as session:

        # Documents matching the search, per status (for the filter tabs).
        status_query = select(
            Document.processing_status,
            func.count(),
        ).group_by(Document.processing_status)

        if search_condition is not None:
            status_query = status_query.where(search_condition)

        status_counts = {status_name: 0 for status_name in DOCUMENT_STATUSES}

        for status_name, count in session.execute(status_query):
            status_counts[status_name] = count

        status_counts["all"] = sum(
            status_counts[status_name] for status_name in DOCUMENT_STATUSES
        )

        total = (
            status_counts.get(status, 0)
            if status in DOCUMENT_STATUSES
            else status_counts["all"]
        )

        # Whole-library totals (for the stat cards). Without a search these
        # are the status counts above, so only size and chunks are queried.
        if search_condition is None:
            library_counts = dict(status_counts)
        else:
            library_counts = {status_name: 0 for status_name in DOCUMENT_STATUSES}

            for status_name, count in session.execute(
                select(Document.processing_status, func.count())
                .group_by(Document.processing_status)
            ):
                library_counts[status_name] = count

            library_counts["all"] = sum(
                library_counts[status_name] for status_name in DOCUMENT_STATUSES
            )

        total_size, total_chunks = session.execute(
            select(
                func.coalesce(func.sum(Document.file_size), 0),
                func.coalesce(func.sum(Document.chunk_count), 0),
            )
        ).one()

        # The page itself.
        page_query = select(Document)

        if search_condition is not None:
            page_query = page_query.where(search_condition)

        if status in DOCUMENT_STATUSES:
            page_query = page_query.where(Document.processing_status == status)

        documents = session.scalars(
            page_query
            # id breaks ties so pages never overlap or skip rows.
            .order_by(Document.created_at.desc(), Document.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()

        return {
            "documents": [serialize_document(document) for document in documents],
            "total": total,
            "status_counts": status_counts,
            "library": {
                "total": library_counts["all"],
                "pending": library_counts["pending"],
                "processing": library_counts["processing"],
                "completed": library_counts["completed"],
                "failed": library_counts["failed"],
                "total_size": int(total_size),
                "total_chunks": int(total_chunks),
            },
        }


def get_all_documents(limit=20, offset=0):
    """
    Retrieve registered documents with pagination.

    Args:
        limit: Maximum number of documents to retrieve.
        offset: Number of documents to skip.

    Returns:
        List of document metadata dictionaries.
    """

    with SessionLocal() as session:
        documents = session.scalars(
            select(Document)
            .order_by(Document.created_at.desc(), Document.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()

        return [serialize_document(document) for document in documents]


def serialize_document(document):
    """Document metadata as returned by the documents API."""

    return {
        "document_id": str(document.id),
        "title": document.title,
        "abstract": document.abstract,
        "authors": document.authors,
        "published_date": (
            document.published_date.isoformat()
            if document.published_date
            else None
        ),
        "source_name": document.source_name,
        "external_id": document.external_id,
        "doi": document.doi,
        "source_url": document.source_url,
        "pdf_url": document.pdf_url,
        "original_filename": document.original_filename,
        "file_size": document.file_size,
        "processing_status": document.processing_status,
        "chunk_count": document.chunk_count,
        "processed_at": (
            document.processed_at.isoformat()
            if document.processed_at
            else None
        ),
        "processing_error": document.processing_error,
        "downloaded_at": (
            document.downloaded_at.isoformat()
            if document.downloaded_at
            else None
        ),
        "created_at": (
            document.created_at.isoformat()
            if document.created_at
            else None
        ),
    }




def get_document_for_processing(document_id):
    """
    Retrieve the information required to process a document.
    """

    from uuid import UUID

    try:
        document_id = UUID(str(document_id))
    except ValueError:
        return None

    with SessionLocal() as session:
        document = session.get(Document, document_id)

        if document is None:
            return None

        return {
            "document_id": str(document.id),
            "file_path": resolve_document_path(document.file_path),
            "title": document.title,
            "original_filename": document.original_filename,
            "processing_status": document.processing_status,
        }


def retry_failed_document(document_id):
    """
    Atomically reset a failed document to pending.

    Returns True only when a failed document was successfully reset.
    """

    from uuid import UUID

    try:
        document_id = UUID(str(document_id))
    except ValueError:
        return False

    with SessionLocal.begin() as session:
        result = session.execute(
            update(Document)
            .where(
                Document.id == document_id,
                Document.processing_status == "failed",
            )
            .values(
                processing_status="pending",
                processing_started_at=None,
                processed_at=None,
                processing_error=None,
                chunk_count=0,
            )
        )

        return result.rowcount == 1



def prepare_all_documents_for_reprocessing():
    """
    Reset all eligible documents so they can be reprocessed.

    Returns:
        Dictionary containing status and document count.
    """

    with SessionLocal.begin() as session:

        # Do not reset documents that may currently be processing.
        processing_count = session.scalar(
            select(func.count())
            .select_from(Document)
            .where(Document.processing_status == "processing")
        )

        if processing_count:
            return {
                "status": "busy",
                "message": (
                    f"{processing_count} document(s) are currently "
                    "processing. Stop or wait for the active job first."
                ),
                "total": 0,
            }

        # Reset pending, completed and failed documents.
        result = session.execute(
            update(Document)
            .where(
                Document.processing_status.in_([
                    "pending",
                    "completed",
                    "failed",
                ])
            )
            .values(
                processing_status="pending",
                processing_started_at=None,
                processed_at=None,
                processing_error=None,
                chunk_count=0,
            )
        )

        total = result.rowcount or 0

        if total:
            # Completed documents leave the searchable corpus.
            bump_corpus_version()

        return {
            "status": "ready",
            "message": "Documents prepared for reprocessing.",
            "total": total,
        }
