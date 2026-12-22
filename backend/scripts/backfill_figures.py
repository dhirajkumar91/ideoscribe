"""
Extract figures for documents that were processed before figure extraction
existed, without reprocessing their text, chunks or tables.

Usage (from backend/):
    python -m scripts.backfill_figures                 # completed docs with no figures
    python -m scripts.backfill_figures --all           # every completed doc (replaces figures)
    python -m scripts.backfill_figures --document-id <uuid>
    python -m scripts.backfill_figures --limit 5 --no-embed
"""

import argparse
import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import file_storage  # noqa: E402
from sqlalchemy import exists, select  # noqa: E402

from database.content_repository import replace_document_figures  # noqa: E402
from database.models import Document, DocumentFigure, DocumentTable  # noqa: E402
from database.session import SessionLocal  # noqa: E402
from ingestion.figures import config  # noqa: E402
from ingestion.figures.pipeline import run_figure_stage  # noqa: E402


def _documents(document_id=None, include_existing=False, limit=None):
    statement = (
        select(Document.id, Document.file_path, Document.original_filename)
        .where(Document.processing_status == "completed")
        .order_by(Document.created_at.asc())
    )
    if document_id:
        statement = statement.where(Document.id == document_id)
    elif not include_existing:
        statement = statement.where(
            ~exists().where(DocumentFigure.document_id == Document.id)
        )
    if limit:
        statement = statement.limit(limit)
    with SessionLocal() as session:
        return session.execute(statement).all()


def _stored_tables(document_id):
    """Table locations, so table rules are not mistaken for figures."""
    with SessionLocal() as session:
        rows = session.execute(
            select(DocumentTable.page_start, DocumentTable.coordinates)
            .where(DocumentTable.document_id == document_id)
        ).all()
    return [{"page_start": page, "coordinates": coordinates} for page, coordinates in rows]


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--document-id", help="Only this document.")
    parser.add_argument("--all", action="store_true", help="Also redo documents that already have figures.")
    parser.add_argument("--limit", type=int, help="At most this many documents.")
    parser.add_argument("--no-embed", action="store_true", help="Skip embeddings (figures are found lexically only).")
    args = parser.parse_args()

    if not config.FIGURE_EXTRACTION_ENABLED:
        print("FIGURE_EXTRACTION_ENABLED is off; nothing to do.")
        return

    documents = _documents(args.document_id, args.all, args.limit)
    print(f"Documents to process: {len(documents)}")

    totals = {"documents": 0, "figures": 0, "embedded": 0, "skipped": 0}
    started = time.monotonic()

    for index, (document_id, file_path, filename) in enumerate(documents, start=1):
        label = filename or file_path
        print(f"\n[{index}/{len(documents)}] {label}")

        with file_storage.LocalFiles() as files:
            try:
                pdf_path = files.path(file_path)
            except OSError as error:
                print(f"  {error}")
                pdf_path = None

            if pdf_path is None or not pdf_path.is_file():
                print("  PDF file not found; skipped.")
                totals["skipped"] += 1
                continue

            figures = run_figure_stage(
                document_id=document_id,
                file_path=str(pdf_path),
                tables=_stored_tables(document_id),
                embed=not args.no_embed,
            )
        if figures is None:
            print("  Figure extraction failed; existing figures kept.")
            totals["skipped"] += 1
            continue

        try:
            saved = replace_document_figures(document_id, figures)
        except Exception as error:
            print(f"  Saving figures failed: {type(error).__name__}: {error}")
            totals["skipped"] += 1
            continue

        embedded = sum(1 for figure in figures if figure.get("embedding") is not None)
        captioned = sum(1 for figure in figures if figure.get("caption"))
        print(f"  Saved {saved} figures ({captioned} captioned, {embedded} embedded)")
        totals["documents"] += 1
        totals["figures"] += saved
        totals["embedded"] += embedded

    print(
        f"\nDone in {time.monotonic() - started:.0f}s: "
        f"{totals['figures']} figures from {totals['documents']} documents "
        f"({totals['embedded']} embedded), {totals['skipped']} skipped."
    )


if __name__ == "__main__":
    main()
