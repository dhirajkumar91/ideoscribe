"""
Repair stored tables whose numbers were garbled by PyMuPDF's native cell
text ("0.71" stored as "071.", "400,274 (49.86%)" as "400274 (4986%), .").

Tables are re-extracted from the PDF with the fixed extractor and matched to
the stored tables by index and page. Only tables whose rows change are
updated (table_data, table_text and their embedding); captions, sections,
raw extraction data and everything else are left as they are.

Usage (from backend/):
    python scripts/repair_table_cells.py --dry-run
    python scripts/repair_table_cells.py
    python scripts/repair_table_cells.py --document-id <uuid>
"""

import argparse
import re
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from sqlalchemy import select, update  # noqa: E402

from database.models import Document, DocumentTable  # noqa: E402
from database.session import SessionLocal  # noqa: E402
from embeddings.batch_processor import generate_table_embeddings_in_batches  # noqa: E402
from pdf_processing.pdf_extractor import (  # noqa: E402
    build_table_search_text,
    extract_tables_from_pdf,
)

_DRIFT = re.compile(r"(?m)^[ \t]*[.,·\-−](?:[ \t]*[.,·\-−])*[ \t]*$")


def _has_drift(raw_rows):
    return any(
        isinstance(cell, str) and re.search(r"\d", cell) and _DRIFT.search(cell)
        for row in (raw_rows or []) if isinstance(row, list)
        for cell in row
    )


def _affected_documents(document_id=None):
    statement = (
        select(
            Document.id,
            Document.file_path,
            Document.original_filename,
            DocumentTable.id,
            DocumentTable.table_index,
            DocumentTable.page_start,
            DocumentTable.table_title,
            DocumentTable.section_title,
            DocumentTable.parent_section_title,
            DocumentTable.column_headers,
            DocumentTable.table_data,
            DocumentTable.raw_table_data,
        )
        .join(DocumentTable, DocumentTable.document_id == Document.id)
        .where(Document.processing_status == "completed")
        .order_by(Document.id, DocumentTable.table_index)
    )
    if document_id:
        statement = statement.where(Document.id == document_id)

    with SessionLocal() as session:
        rows = session.execute(statement).all()

    documents = {}
    for row in rows:
        document = documents.setdefault(row[0], {
            "file_path": row[1], "filename": row[2], "tables": [],
        })
        document["tables"].append({
            "id": row[3], "table_index": row[4], "page_start": row[5],
            "table_title": row[6], "section_title": row[7],
            "parent_section_title": row[8], "column_headers": row[9],
            "table_data": row[10], "raw_table_data": row[11],
        })

    return {
        doc_id: document
        for doc_id, document in documents.items()
        if any(_has_drift(table["raw_table_data"]) for table in document["tables"])
    }


def _repairs_for(document):
    """[(stored table, new rows, new table_text)] for tables whose rows change."""
    extracted = extract_tables_from_pdf(document["file_path"])
    stored = document["tables"]
    if len(extracted) != len(stored):
        print(f"  Table count changed ({len(stored)} stored, {len(extracted)} now); skipped.")
        return []

    repairs = []
    for table, fresh in zip(stored, extracted):
        if not _has_drift(table["raw_table_data"]):
            continue
        if fresh.get("page_number") != table["page_start"]:
            print(f"  Table {table['table_index']}: page mismatch; skipped.")
            continue
        new_rows = fresh.get("normalized_table_data")
        if new_rows is None:
            new_rows = fresh.get("data")
        if not isinstance(new_rows, list) or len(new_rows) != len(table["table_data"] or []):
            print(f"  Table {table['table_index']}: row structure changed; skipped.")
            continue
        if new_rows == table["table_data"]:
            continue
        text = build_table_search_text({
            "table_title": table["table_title"],
            "section_title": table["section_title"],
            "parent_section_title": table["parent_section_title"],
            "extraction_method": fresh.get("extraction_method"),
            "column_headers": table["column_headers"],
            "merged_cells": fresh.get("merged_cells", []),
            "normalized_table_data": new_rows,
        })
        repairs.append((table, new_rows, text))
    return repairs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--document-id")
    parser.add_argument("--dry-run", action="store_true", help="Report only; change nothing.")
    args = parser.parse_args()

    documents = _affected_documents(args.document_id)
    print(f"Documents with garbled table cells: {len(documents)}")
    totals = {"tables": 0, "embedded": 0, "documents": 0}

    for index, (document_id, document) in enumerate(documents.items(), start=1):
        print(f"\n[{index}/{len(documents)}] {document['filename']}")
        if not document["file_path"] or not Path(document["file_path"]).is_file():
            print("  PDF file not found; skipped.")
            continue
        try:
            repairs = _repairs_for(document)
        except Exception as error:
            print(f"  Re-extraction failed: {type(error).__name__}: {error}")
            continue
        if not repairs:
            print("  Nothing to repair.")
            continue

        for table, new_rows, _ in repairs[:2]:
            before = next((row for row in table["table_data"][1:] if row), [])
            after = new_rows[table["table_data"].index(before)] if before in table["table_data"] else []
            print(f"  Table {table['table_index']}: {before[:4]} -> {after[:4]}")

        if args.dry_run:
            print(f"  Would repair {len(repairs)} tables.")
            totals["tables"] += len(repairs)
            continue

        embedding_result = generate_table_embeddings_in_batches(tables=[
            {
                "table_index": table["table_index"],
                "table_text": text,
                "table_title": table["table_title"],
                "section_title": table["section_title"],
            }
            for table, _, text in repairs
        ])
        vectors = {item["table_index"]: item["embedding"] for item in embedding_result["results"]}

        with SessionLocal.begin() as session:
            for table, new_rows, text in repairs:
                values = {"table_data": new_rows, "table_text": text}
                if table["table_index"] in vectors:
                    values["embedding"] = vectors[table["table_index"]]
                session.execute(
                    update(DocumentTable)
                    .where(DocumentTable.id == table["id"])
                    .values(**values)
                )

        print(f"  Repaired {len(repairs)} tables ({len(vectors)} re-embedded).")
        totals["tables"] += len(repairs)
        totals["embedded"] += len(vectors)
        totals["documents"] += 1

    action = "would be repaired" if args.dry_run else "repaired"
    print(f"\n{totals['tables']} tables {action} in {len(documents)} documents.")
    if not args.dry_run:
        print("Restart the API (or wait for the search cache TTL) to drop cached results.")


if __name__ == "__main__":
    main()
