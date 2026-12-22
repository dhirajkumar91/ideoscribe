"""
Register PDFs already in backend/downloads as pending documents, so the
ingestion pipeline (python -m ingestion.batch) can process them.

Run from the backend directory:

    python scripts/register_local_pdfs.py
"""

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import file_storage  # noqa: E402
from database.document_repository import (  # noqa: E402
    DOWNLOADS_DIR,
    save_document_metadata,
)


DOWNLOAD_DIR = DOWNLOADS_DIR


def register_local_pdfs():

    pdf_files = sorted(DOWNLOAD_DIR.glob("*.pdf"))

    if not pdf_files:
        print("No PDF files found.")
        return

    registered = 0
    duplicates = 0
    failed = 0

    print(f"Found {len(pdf_files)} PDFs.\n")

    for pdf_file in pdf_files:

        try:

            stored = pdf_file

            if file_storage.is_remote():
                stored = file_storage.save_new_file(
                    file_storage.PAPERS,
                    pdf_file.name,
                    pdf_file,
                    file_storage.file_sha256(pdf_file),
                )

            result = save_document_metadata(
                file_path=stored,
                pdf_url=pdf_file.resolve().as_uri(),
                source_name="local",
                title=None,
                abstract=None,
                authors=None,
                published_date=None,
                external_id=pdf_file.stem,
                source_url=None,
                matched_keywords=None,
            )

            if result["status"] == "saved":

                registered += 1

                print(
                    f"[REGISTERED] {pdf_file.name}"
                )

            elif result["status"] == "duplicate":

                duplicates += 1

                print(
                    f"[DUPLICATE] {pdf_file.name}"
                )

        except Exception as error:

            failed += 1

            print(
                f"[FAILED] {pdf_file.name}: {error}"
            )

    print("\n" + "=" * 50)
    print("REGISTRATION SUMMARY")
    print("=" * 50)
    print(f"Newly registered: {registered}")
    print(f"Already registered: {duplicates}")
    print(f"Failed: {failed}")
    print(f"Total scanned: {len(pdf_files)}")


if __name__ == "__main__":
    register_local_pdfs()