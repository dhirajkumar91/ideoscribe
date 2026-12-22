"""Copy the files Ideoscribe uses from this computer to Cloudflare R2.

Copies every library PDF, figure image and user-uploaded PDF that the
database refers to, then reads each copy back and compares it with the
original. Nothing on this computer or in the database is changed or deleted.
It can be stopped and run again: files already in R2 are skipped.

Needs the R2_... settings in backend/.env; STORAGE_MODE may still be "local".

    python scripts/copy_files_to_r2.py          # show what would be copied
    python scripts/copy_files_to_r2.py --apply  # copy
"""

import argparse
import hashlib
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import file_storage  # noqa: E402
from sqlalchemy import select  # noqa: E402

from database.models import Document, DocumentFigure  # noqa: E402
from database.models.research_workspace import ResearchProjectPaper  # noqa: E402
from database.session import SessionLocal  # noqa: E402

PARALLEL_COPIES = 4


def files_in_database():
    """{short name: path on this computer} and a list of problems."""
    with SessionLocal() as session:
        stored = [
            (area, value)
            for area, column in (
                (file_storage.PAPERS, Document.file_path),
                (file_storage.FIGURES, DocumentFigure.image_path),
                (file_storage.WORKSPACE, ResearchProjectPaper.file_path),
            )
            for value in session.scalars(select(column).where(column.is_not(None)).distinct())
        ]

    files, problems = {}, []
    for area, value in stored:
        name = f"{area}/{file_storage.file_name(value)}"
        if not file_storage.is_stored_name(name):
            problems.append(f"unusable file name: {value}")
            continue
        path = Path(file_storage.resolve_local(value, area))
        if area == file_storage.FIGURES:
            path = Path(file_storage.resolve_local(name))
        if not path.is_file():
            problems.append(f"not on this computer: {value}")
        elif name in files and files[name].resolve() != path.resolve():
            problems.append(f"two different files are named {name}: {files[name]} and {path}")
        else:
            files[name] = path
    return files, problems


def copy_file(storage, name, path):
    """"copied" or "skipped"; raises when the copy is not identical."""
    sha256 = file_storage.file_sha256(path)
    existing = storage.info(name)

    if existing:
        if existing["sha256"] == sha256 and existing["size"] == path.stat().st_size:
            return "skipped"
        raise RuntimeError("R2 already has a different file with this name; not overwritten")

    with open(path, "rb") as stream:
        storage.put(name, stream)

    digest = hashlib.sha256()
    for chunk in storage.chunks(name):
        digest.update(chunk)
    if digest.hexdigest() != sha256:
        raise RuntimeError("the copy in R2 is not identical to the original")
    return "copied"


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--apply", action="store_true", help="copy the files (default: only show)")
    args = parser.parse_args()

    files, problems = files_in_database()

    for area in (file_storage.PAPERS, file_storage.FIGURES, file_storage.WORKSPACE):
        paths = [path for name, path in files.items() if name.startswith(f"{area}/")]
        megabytes = sum(path.stat().st_size for path in paths) / 1024 / 1024
        print(f"{area:<10} {len(paths):>5} files  {megabytes:>8.1f} MB")

    counts = {"copied": 0, "skipped": 0}

    if args.apply:
        storage = file_storage.R2Storage.from_env()

        def run(item):
            try:
                return item[0], copy_file(storage, *item), None
            except Exception as error:  # noqa: BLE001 - report and go on
                return item[0], None, error

        with ThreadPoolExecutor(max_workers=PARALLEL_COPIES) as pool:
            for number, (name, status, error) in enumerate(pool.map(run, files.items()), start=1):
                if error:
                    problems.append(f"{name}: {error}")
                else:
                    counts[status] += 1
                if number % 25 == 0 or number == len(files):
                    print(f"  {number}/{len(files)}")

        print(f"\nCopied and checked: {counts['copied']}; already in R2: {counts['skipped']}")

    if problems:
        print(f"\nProblems: {len(problems)}")
        for problem in problems:
            print(f"  - {problem}")

    if not args.apply:
        print("\nNothing was copied. Run again with --apply to copy.")

    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
