"""PDF validation and safe temporary-copy handling."""

from __future__ import annotations

import hashlib
import re
import shutil
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from research_core.exceptions import DocumentValidationError


@dataclass(frozen=True)
class ValidatedPDF:
    path: Path
    name: str
    size_bytes: int
    sha256: str


class PDFAdapter:
    def __init__(self, upload_directory: str | Path | None = None, max_bytes: int = 50 * 1024 * 1024) -> None:
        self.upload_directory = Path(upload_directory) if upload_directory else Path(tempfile.gettempdir()) / "topicdoc_finder_uploads"
        self.max_bytes = max_bytes

    def validate(self, path: str | Path) -> ValidatedPDF:
        source = Path(path).expanduser()
        if not source.is_file():
            raise DocumentValidationError("PDF file does not exist or is not a regular file")
        if source.suffix.lower() != ".pdf":
            raise DocumentValidationError("Only PDF files are supported")
        size = source.stat().st_size
        if size == 0:
            raise DocumentValidationError("PDF file is empty")
        if size > self.max_bytes:
            raise DocumentValidationError(f"PDF exceeds the configured {self.max_bytes} byte limit")
        digest = hashlib.sha256()
        with source.open("rb") as stream:
            header = stream.read(1024)
            if b"%PDF-" not in header:
                raise DocumentValidationError("File does not appear to contain a PDF header")
            digest.update(header)
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return ValidatedPDF(path=source, name=source.name, size_bytes=size, sha256=digest.hexdigest())

    @contextmanager
    def safe_copy(self, document: ValidatedPDF) -> Iterator[Path]:
        self.upload_directory.mkdir(parents=True, exist_ok=True)
        safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", document.path.stem).strip("._-") or "research_paper"
        with tempfile.TemporaryDirectory(prefix="paper_", dir=self.upload_directory) as directory:
            destination = Path(directory) / f"{safe_stem}.pdf"
            shutil.copyfile(document.path, destination)
            yield destination
