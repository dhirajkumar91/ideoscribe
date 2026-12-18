"""Environment-based configuration for the standalone MCP host."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal
import tempfile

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
        # Resolve .env relative to the backend package via centralized PlatformSettings,
        # preserving existing MCPConfig attributes and json default backend.
        from research_core.config import PlatformSettings

        settings = PlatformSettings.from_env(
            load_backend_dotenv=True,
            default_repository_backend="json",
        )
        return cls(
            provider=settings.llm.provider,
            gemini_model=settings.llm.gemini_model,
            gemini_fallback_model=settings.llm.gemini_fallback_model,
            retry_count=settings.llm.max_retries,
            request_interval=settings.llm.min_request_interval,
            upload_directory=settings.storage.upload_temp_dir,
            max_pdf_bytes=settings.storage.max_pdf_bytes,
            repository_backend=settings.storage.repository_backend,
            json_storage_directory=settings.storage.json_storage_dir,
        )
