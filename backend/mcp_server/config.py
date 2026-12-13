"""Environment-based configuration for the standalone MCP host."""

from dataclasses import dataclass, field
import os
from pathlib import Path
from typing import Literal
import tempfile

from dotenv import load_dotenv
from adapters.persistence.json_file import default_storage_directory


@dataclass(frozen=True)
class MCPConfig:
    provider: str = "gemini"
    gemini_model: str = "gemini-3.8-flash"
    gemini_fallback_model: str = ""
    retry_count: int = 3
    request_interval: float = 13.0
    upload_directory: Path = Path(tempfile.gettempdir()) / "topicdoc_finder_uploads"
    max_pdf_bytes: int = 50 * 1024 * 1024
    repository_backend: Literal["json", "postgres", "none"] = "json"
    json_storage_directory: Path = field(default_factory=default_storage_directory)

    def __post_init__(self) -> None:
        if self.repository_backend not in {"json", "postgres", "none"}:
            raise ValueError("repository_backend must be 'json', 'postgres', or 'none'")

    @classmethod
    def from_env(cls) -> "MCPConfig":
        # Resolve .env relative to the backend package, independent of the
        # client's working directory. Existing process variables take priority.
        backend_env = Path(__file__).resolve().parents[1] / ".env"
        load_dotenv(backend_env, override=False)
        backend = os.getenv("RESEARCH_REPOSITORY_BACKEND", "json").strip().lower()
        if backend not in {"json", "postgres", "none"}:
            raise ValueError("RESEARCH_REPOSITORY_BACKEND must be 'json', 'postgres', or 'none'")
        return cls(
            provider=os.getenv("RESEARCH_CORE_PROVIDER", "gemini").strip().lower(),
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
            gemini_fallback_model=os.getenv("GEMINI_FALLBACK_MODEL", "").strip(),
            retry_count=max(1, int(os.getenv("GEMINI_MAX_RETRIES", "3"))),
            request_interval=max(0.0, float(os.getenv("GEMINI_MIN_REQUEST_INTERVAL", "13"))),
            upload_directory=Path(os.getenv("RESEARCH_UPLOAD_DIRECTORY", str(Path(tempfile.gettempdir()) / "topicdoc_finder_uploads"))),
            max_pdf_bytes=max(1, int(os.getenv("RESEARCH_MAX_PDF_BYTES", str(50 * 1024 * 1024)))),
            repository_backend=backend,
            json_storage_directory=Path(os.getenv("RESEARCH_JSON_STORAGE_DIR", str(default_storage_directory()))).expanduser(),
        )
