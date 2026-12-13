"""Safe durable storage for PDFs uploaded through the research workspace."""

from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path

from research_core.exceptions import DocumentValidationError


def research_storage_root() -> Path:
    configured = os.getenv("RESEARCH_WORKSPACE_STORAGE_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    if os.name == "nt":
        return (Path(os.getenv("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "TopicDocFinder" / "ResearchPapers").resolve()
    return (Path(os.getenv("XDG_DATA_HOME") or (Path.home() / ".local" / "share")) / "topicdoc-finder" / "research-papers").resolve()


def store_research_pdf(filename: str, content: bytes, *, max_bytes: int = 50 * 1024 * 1024) -> tuple[Path, str]:
    if not filename.lower().endswith(".pdf"):
        raise DocumentValidationError("Only PDF files are supported")
    if not content:
        raise DocumentValidationError("PDF file is empty")
    if len(content) > max_bytes:
        raise DocumentValidationError(f"PDF exceeds the configured {max_bytes} byte limit")
    if b"%PDF-" not in content[:1024]:
        raise DocumentValidationError("File does not appear to contain a PDF header")
    digest = hashlib.sha256(content).hexdigest()
    root = research_storage_root()
    root.mkdir(parents=True, exist_ok=True)
    destination = root / f"{digest}.pdf"
    if not destination.exists():
        temporary: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(mode="wb", dir=root, prefix=".upload_", suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, destination)
        finally:
            if temporary and temporary.exists():
                temporary.unlink(missing_ok=True)
    return destination, digest
