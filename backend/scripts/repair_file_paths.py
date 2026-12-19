"""Point documents at their PDFs again after the project folder was moved.

The documents table stores absolute file paths. After renaming the project
folder (for example topicdoc-finder -> ideoscribe) those paths no longer
exist. This script finds each missing file by name in backend/downloads and
stores the new path. Documents that failed only because their file was not
found are set back to pending so they can be processed again.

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

from sqlalchemy import select  # noqa: E402

from database.document_repository import resolve_document_path  # noqa: E402
from database.models import Document  # noqa: E402
from database.session import SessionLocal  # noqa: E402


def is_missing_file_error(error):
    return bool(error) and "not found" in error.lower()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="write the changes (default: dry run)")
    args = parser.parse_args()

    repaired = reset = still_missing = 0

    with SessionLocal.begin() as session:
        documents = session.scalars(select(Document)).all()

        for document in documents:
            if Path(document.file_path).exists():
                continue

            new_path = resolve_document_path(document.file_path)

            if not Path(new_path).exists():
                still_missing += 1
                print(f"MISSING  {(document.title or document.original_filename)[:70]}\n         {document.file_path}")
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
        f"{still_missing} file(s) not found in {BACKEND_DIR / 'downloads'}."
    )
    if not args.apply and repaired:
        print("Run again with --apply to save these changes.")


if __name__ == "__main__":
    main()
