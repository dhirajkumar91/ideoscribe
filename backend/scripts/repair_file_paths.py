"""Give documents the short file name used by file_storage (papers/x.pdf).

Older rows of the documents table store absolute paths, which break when the
project folder is moved or the project runs on another computer. This script
finds each file by name in the storage (backend/downloads, or R2 when
STORAGE_MODE=r2) and stores its short name instead. No file is changed.
Documents that failed only because their file was not found are set back to
pending so they can be processed again.

    python scripts/repair_file_paths.py          # show what would change
    python scripts/repair_file_paths.py --apply  # make the changes
"""

import argparse
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(BACKEND_DIR / ".env")

import file_storage  # noqa: E402
from sqlalchemy import select  # noqa: E402

from database.models import Document  # noqa: E402
from database.session import SessionLocal  # noqa: E402


def is_missing_file_error(error):
    return bool(error) and "not found" in error.lower()


def find_short_name(stored):
    """Short name of a document's file; None when the file is not in the storage."""
    name = f"{file_storage.PAPERS}/{file_storage.file_name(stored)}"
    if not file_storage.is_stored_name(name) or not file_storage.exists(name):
        return None
    return name


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    args = parser.parse_args()

    repaired = reset = still_missing = 0

    with SessionLocal.begin() as session:
        documents = session.scalars(select(Document)).all()

        for document in documents:
            new_path = find_short_name(document.file_path)

            if new_path == document.file_path:
                continue

            if new_path is None:
                # A file kept in another folder is fine where it is.
                if not Path(document.file_path).exists():
                    still_missing += 1
                    print(f"MISSING  {(document.title or document.original_filename)[:70]}\n         {document.file_path}")
                continue

            other = Path(document.file_path)
            if (
                other.exists()
                and file_storage.file_sha256(other) != document.file_hash
            ):
                print(f"SKIPPED  {document.file_path}: the file is not the registered PDF")
                continue

            repaired += 1
            print(f"REPAIR   {(document.title or document.original_filename)[:70]}\n         -> {new_path}")

            if args.apply:
                document.file_path = new_path

            if document.processing_status == "failed" and is_missing_file_error(document.processing_error):
                reset += 1
                if args.apply:
                    document.processing_status = "pending"
                    document.processing_error = None
                    document.processing_started_at = None
                    document.processed_at = None
                    document.chunk_count = 0

        if not args.apply:
            session.rollback()

    verb = "Repaired" if args.apply else "Would repair"
    print(
        f"\n{verb} {repaired} path(s); "
        f"{reset} failed document(s) {'set' if args.apply else 'would be set'} back to pending; "
        f"{still_missing} file(s) not found in the storage."
    )
    if not args.apply and repaired:
        print("Run again with --apply to save these changes.")


if __name__ == "__main__":
    main()
