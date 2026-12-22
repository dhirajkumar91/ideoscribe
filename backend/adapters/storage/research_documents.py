"""Safe durable storage for PDFs uploaded through the research workspace."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import file_storage
from research_core.exceptions import DocumentValidationError


def research_storage_root() -> Path:
    configured = os.getenv("RESEARCH_WORKSPACE_STORAGE_DIR")
    if configured:
        return Path(configured).expanduser().resolve()
    if os.name == "nt":
        return (Path(os.getenv("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "TopicDocFinder" / "ResearchPapers").resolve()
    return (Path(os.getenv("XDG_DATA_HOME") or (Path.home() / ".local" / "share")) / "topicdoc-finder" / "research-papers").resolve()


def research_pdf_name(digest: str) -> str:
    """Short name of an uploaded PDF: the same PDF is stored only once."""
    return file_storage.stored_name(file_storage.WORKSPACE, f"{digest}.pdf")


def store_research_pdf(filename: str, content: bytes, *, max_bytes: int = 50 * 1024 * 1024) -> tuple[str, str]:
    """Store an uploaded PDF; returns its short name and SHA-256."""
    if not filename.lower().endswith(".pdf"):
        raise DocumentValidationError("Only PDF files are supported")
    if not content:
        raise DocumentValidationError("PDF file is empty")
    if len(content) > max_bytes:
        raise DocumentValidationError(f"PDF exceeds the configured {max_bytes} byte limit")
    if b"%PDF-" not in content[:1024]:
        raise DocumentValidationError("File does not appear to contain a PDF header")
    digest = hashlib.sha256(content).hexdigest()
    name = research_pdf_name(digest)
    if not file_storage.exists(name):
        file_storage.save_bytes(name, content)
    return name, digest
