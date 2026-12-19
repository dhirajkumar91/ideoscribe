"""Centralized configuration for TopicDoc Finder backend, Research Core, and MCP hosts.

Preserves all existing environment variable names and defaults so existing
deployments and test suites continue working unchanged.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from dotenv import load_dotenv

_FALSE_VALUES = {"0", "false", "no", "off", "disabled"}
_BACKEND_DIR = Path(__file__).resolve().parents[1]


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None or not value.strip():
        return default
    return value.strip().lower() not in _FALSE_VALUES


def _parse_int(value: str | None, default: int, *, minimum: int | None = None) -> int:
    try:
        parsed = int(value) if value is not None and value.strip() else default
    except ValueError:
        parsed = default
    if minimum is not None:
        parsed = max(minimum, parsed)
    return parsed


def _parse_float(value: str | None, default: float, *, minimum: float | None = None) -> float:
    try:
        parsed = float(value) if value is not None and value.strip() else default
    except ValueError:
        parsed = default
    if minimum is not None:
        parsed = max(minimum, parsed)
    return parsed


def _default_user_data_root() -> Path:
    if os.name == "nt":
        base = Path(os.getenv("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))
        return (base / "TopicDocFinder").resolve()
    base = Path(os.getenv("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
    return (base / "topicdoc-finder").resolve()


def _resolve_dir(env_value: str | None, default: Path) -> Path:
    if env_value and env_value.strip():
        return Path(env_value).expanduser().resolve()
    return default.resolve()


@dataclass(frozen=True)
class LLMSettings:
    provider: str = "gemini"
    api_mode: str = "developer"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"
    fast_chat_model: str = ""
    fast_chat_fallback_model: str = ""
    research_model: str = ""
    research_fallback_model: str = ""
    reasoning_model: str = ""
    reasoning_fallback_model: str = ""
    gemini_fallback_model: str = ""
    gemini_web_search_model: str = ""
    max_retries: int = 3
    min_request_interval: float = 13.0
    fast_chat_min_request_interval: float = 0.0
    fast_chat_max_concurrency: int = 16
    research_max_concurrency: int = 4
    timeout_seconds: float = 60.0
    fast_chat_thinking_budget: int | None = 0
    direct_chat_max_output_tokens: int = 2048
    direct_chat_history_limit: int = 8
    direct_chat_history_char_budget: int = 12000
    provider_cb_failure_threshold: int = 4
    provider_cb_cooldown_seconds: float = 20.0
    enable_lightweight_intent_classifier: bool = False
    dev_latency_metrics: bool = True
    google_cloud_project: str = ""
    google_cloud_location: str = "global"

    @property
    def effective_fast_chat_model(self) -> str:
        return self.fast_chat_model or self.gemini_model

    @property
    def effective_fast_chat_fallback_model(self) -> str:
        return self.fast_chat_fallback_model or self.gemini_fallback_model

    @property
    def effective_research_model(self) -> str:
        return self.research_model or self.gemini_model

    @property
    def effective_research_fallback_model(self) -> str:
        return self.research_fallback_model or self.gemini_fallback_model

    @property
    def effective_reasoning_model(self) -> str:
        return self.reasoning_model or self.effective_research_model

    @property
    def effective_reasoning_fallback_model(self) -> str:
        return self.reasoning_fallback_model or self.effective_research_fallback_model

    @classmethod
    def from_env(cls) -> "LLMSettings":
        base_model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip() or "gemini-3.8-flash"
        raw_tb = os.getenv("FAST_CHAT_THINKING_BUDGET", "").strip()
        thinking_budget: int | None = 0
        if raw_tb:
            try:
                parsed_tb = int(raw_tb)
                thinking_budget = None if parsed_tb < 0 else parsed_tb
            except ValueError:
                thinking_budget = 0
        return cls(
            provider=os.getenv("RESEARCH_CORE_PROVIDER", "gemini").strip().lower() or "gemini",
            api_mode=os.getenv("GEMINI_API_MODE", "developer").strip().lower() or "developer",
            gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            gemini_model=base_model,
            fast_chat_model=os.getenv("FAST_CHAT_MODEL", "").strip(),
            fast_chat_fallback_model=os.getenv("FAST_CHAT_FALLBACK_MODEL", "").strip(),
            research_model=os.getenv("RESEARCH_MODEL", "").strip(),
            research_fallback_model=os.getenv("RESEARCH_FALLBACK_MODEL", "").strip(),
            reasoning_model=os.getenv("REASONING_MODEL", "").strip(),
            reasoning_fallback_model=os.getenv("REASONING_FALLBACK_MODEL", "").strip(),
            gemini_fallback_model=os.getenv("GEMINI_FALLBACK_MODEL", "").strip(),
            gemini_web_search_model=os.getenv("GEMINI_WEB_SEARCH_MODEL", "").strip(),
            max_retries=_parse_int(os.getenv("GEMINI_MAX_RETRIES"), 3, minimum=1),
            min_request_interval=_parse_float(os.getenv("GEMINI_MIN_REQUEST_INTERVAL"), 13.0, minimum=0.0),
            fast_chat_min_request_interval=_parse_float(
                os.getenv("FAST_CHAT_MIN_REQUEST_INTERVAL"), 0.0, minimum=0.0
            ),
            fast_chat_max_concurrency=_parse_int(os.getenv("FAST_CHAT_MAX_CONCURRENCY"), 16, minimum=1),
            research_max_concurrency=_parse_int(os.getenv("RESEARCH_MAX_CONCURRENCY"), 4, minimum=1),
            timeout_seconds=_parse_float(os.getenv("LLM_TIMEOUT_SECONDS"), 60.0, minimum=5.0),
            fast_chat_thinking_budget=thinking_budget,
            direct_chat_max_output_tokens=_parse_int(
                os.getenv("DIRECT_CHAT_MAX_OUTPUT_TOKENS"), 2048, minimum=128
            ),
            direct_chat_history_limit=_parse_int(os.getenv("DIRECT_CHAT_HISTORY_LIMIT"), 8, minimum=1),
            direct_chat_history_char_budget=_parse_int(
                os.getenv("DIRECT_CHAT_HISTORY_CHAR_BUDGET"), 12000, minimum=1000
            ),
            provider_cb_failure_threshold=_parse_int(
                os.getenv("PROVIDER_CB_FAILURE_THRESHOLD"), 4, minimum=1
            ),
            provider_cb_cooldown_seconds=_parse_float(
                os.getenv("PROVIDER_CB_COOLDOWN_SECONDS"), 20.0, minimum=1.0
            ),
            enable_lightweight_intent_classifier=_parse_bool(
                os.getenv("ENABLE_LIGHTWEIGHT_INTENT_CLASSIFIER"), False
            ),
            dev_latency_metrics=_parse_bool(os.getenv("DEVELOPMENT_LATENCY_METRICS"), True),
            google_cloud_project=(os.getenv("GOOGLE_CLOUD_PROJECT") or os.getenv("GEMINI_VERTEX_PROJECT") or "").strip(),
            google_cloud_location=(os.getenv("GOOGLE_CLOUD_LOCATION") or os.getenv("GEMINI_VERTEX_LOCATION") or "global").strip(),
        )


@dataclass(frozen=True)
class StorageSettings:
    repository_backend: Literal["postgres", "json", "none"] = "postgres"
    json_storage_dir: Path = field(default_factory=lambda: _default_user_data_root() / "ResearchMCP")
    workspace_documents_dir: Path = field(default_factory=lambda: _default_user_data_root() / "ResearchPapers")
    upload_temp_dir: Path = field(default_factory=lambda: Path(tempfile.gettempdir()) / "topicdoc_finder_uploads")
    max_pdf_bytes: int = 50 * 1024 * 1024
    datasets_dir: Path = field(default_factory=lambda: _default_user_data_root() / "Datasets")
    models_dir: Path = field(default_factory=lambda: _default_user_data_root() / "Models")
    experiment_artifacts_dir: Path = field(default_factory=lambda: _default_user_data_root() / "ExperimentArtifacts")

    @classmethod
    def from_env(cls, *, default_backend: str = "postgres") -> "StorageSettings":
        data_root = _default_user_data_root()
        backend = os.getenv("RESEARCH_REPOSITORY_BACKEND", default_backend).strip().lower()
        if backend not in {"postgres", "json", "none"}:
            raise ValueError("RESEARCH_REPOSITORY_BACKEND must be 'postgres', 'json', or 'none'")

        default_json = (data_root / "ResearchMCP") if os.name == "nt" else (data_root / "research-mcp")
        default_papers = (data_root / "ResearchPapers") if os.name == "nt" else (data_root / "research-papers")

        return cls(
            repository_backend=backend,  # type: ignore[arg-type]
            json_storage_dir=_resolve_dir(os.getenv("RESEARCH_JSON_STORAGE_DIR"), default_json),
            workspace_documents_dir=_resolve_dir(os.getenv("RESEARCH_WORKSPACE_STORAGE_DIR"), default_papers),
            upload_temp_dir=_resolve_dir(
                os.getenv("RESEARCH_UPLOAD_DIRECTORY"),
                Path(tempfile.gettempdir()) / "topicdoc_finder_uploads",
            ),
            max_pdf_bytes=_parse_int(os.getenv("RESEARCH_MAX_PDF_BYTES"), 50 * 1024 * 1024, minimum=1),
            datasets_dir=_resolve_dir(os.getenv("TOPICDOC_DATASETS_DIR"), data_root / "Datasets"),
            models_dir=_resolve_dir(os.getenv("TOPICDOC_MODELS_DIR"), data_root / "Models"),
            experiment_artifacts_dir=_resolve_dir(
                os.getenv("TOPICDOC_ARTIFACTS_DIR"),
                data_root / "ExperimentArtifacts",
            ),
        )


@dataclass(frozen=True)
class WebSearchSettings:
    enabled: bool = True
    provider: str = "auto"
    tavily_api_key: str = ""
    serper_api_key: str = ""
    timeout_seconds: float = 15.0
    max_results: int = 5

    @classmethod
    def from_env(cls) -> "WebSearchSettings":
        return cls(
            enabled=_parse_bool(os.getenv("WEB_SEARCH_ENABLED"), True),
            provider=os.getenv("WEB_SEARCH_PROVIDER", "auto").strip().lower() or "auto",
            tavily_api_key=os.getenv("TAVILY_API_KEY", "").strip(),
            serper_api_key=os.getenv("SERPER_API_KEY", "").strip(),
            timeout_seconds=min(max(_parse_float(os.getenv("WEB_SEARCH_TIMEOUT_SECONDS"), 15.0), 2.0), 30.0),
            max_results=min(max(_parse_int(os.getenv("WEB_SEARCH_MAX_RESULTS"), 5), 1), 8),
        )


@dataclass(frozen=True)
class CacheSettings:
    redis_url: str = ""
    ttl_seconds: int = 3600

    @classmethod
    def from_env(cls) -> "CacheSettings":
        return cls(
            redis_url=os.getenv("REDIS_URL", "").strip(),
            ttl_seconds=_parse_int(os.getenv("RESEARCH_CACHE_TTL_SECONDS"), 3600, minimum=1),
        )


@dataclass(frozen=True)
class ExecutionSandboxSettings:
    """Sandbox configuration for future execution workers (disabled in Phase 0)."""

    enabled: bool = False
    timeout_seconds: int = 60
    memory_limit_mb: int = 512
    network_access: bool = False

    @classmethod
    def from_env(cls) -> "ExecutionSandboxSettings":
        return cls(
            enabled=_parse_bool(os.getenv("SANDBOX_EXECUTION_ENABLED"), False),
            timeout_seconds=_parse_int(os.getenv("SANDBOX_TIMEOUT_SECONDS"), 60, minimum=5),
            memory_limit_mb=_parse_int(os.getenv("SANDBOX_MEMORY_LIMIT_MB"), 512, minimum=64),
            network_access=_parse_bool(os.getenv("SANDBOX_NETWORK_ACCESS"), False),
        )


@dataclass(frozen=True)
class PlatformSettings:
    llm: LLMSettings
    storage: StorageSettings
    web_search: WebSearchSettings
    cache: CacheSettings
    sandbox: ExecutionSandboxSettings

    @classmethod
    def from_env(
        cls,
        *,
        load_backend_dotenv: bool = False,
        default_repository_backend: str = "postgres",
    ) -> "PlatformSettings":
        if load_backend_dotenv:
            load_dotenv(_BACKEND_DIR / ".env", override=False)
        return cls(
            llm=LLMSettings.from_env(),
            storage=StorageSettings.from_env(default_backend=default_repository_backend),
            web_search=WebSearchSettings.from_env(),
            cache=CacheSettings.from_env(),
            sandbox=ExecutionSandboxSettings.from_env(),
        )

    def safe_summary(self) -> dict[str, Any]:
        """Return non-sensitive configuration metadata for diagnostics and MCP resources."""
        return {
            "llm": {
                "provider": self.llm.provider,
                "api_mode": self.llm.api_mode,
                "model": self.llm.gemini_model,
                "fast_chat_model": self.llm.effective_fast_chat_model,
                "fast_chat_fallback_model": self.llm.effective_fast_chat_fallback_model,
                "research_model": self.llm.effective_research_model,
                "research_fallback_model": self.llm.effective_research_fallback_model,
                "reasoning_model": self.llm.effective_reasoning_model,
                "reasoning_fallback_model": self.llm.effective_reasoning_fallback_model,
                "fallback_configured": bool(self.llm.gemini_fallback_model or self.llm.fast_chat_fallback_model or self.llm.research_fallback_model),
                "api_key_configured": bool(self.llm.gemini_api_key),
                "max_retries": self.llm.max_retries,
                "min_request_interval": self.llm.min_request_interval,
                "fast_chat_min_request_interval": self.llm.fast_chat_min_request_interval,
                "fast_chat_max_concurrency": self.llm.fast_chat_max_concurrency,
                "research_max_concurrency": self.llm.research_max_concurrency,
                "timeout_seconds": self.llm.timeout_seconds,
            },
            "storage": {
                "repository_backend": self.storage.repository_backend,
                "max_pdf_bytes": self.storage.max_pdf_bytes,
                "workspace_documents_dir": str(self.storage.workspace_documents_dir),
                "datasets_dir": str(self.storage.datasets_dir),
                "models_dir": str(self.storage.models_dir),
                "experiment_artifacts_dir": str(self.storage.experiment_artifacts_dir),
            },
            "web_search": {
                "enabled": self.web_search.enabled,
                "provider": self.web_search.provider,
                "timeout_seconds": self.web_search.timeout_seconds,
                "max_results": self.web_search.max_results,
            },
            "cache": {
                "redis_configured": bool(self.cache.redis_url),
                "ttl_seconds": self.cache.ttl_seconds,
            },
            "sandbox": {
                "enabled": self.sandbox.enabled,
                "timeout_seconds": self.sandbox.timeout_seconds,
                "memory_limit_mb": self.sandbox.memory_limit_mb,
                "network_access": self.sandbox.network_access,
            },
        }


@lru_cache(maxsize=1)
def _cached_settings() -> PlatformSettings:
    return PlatformSettings.from_env(load_backend_dotenv=True)


def get_settings(*, reload: bool = False) -> PlatformSettings:
    """Return centralized platform settings (pass reload=True when env changes dynamically)."""
    if reload:
        _cached_settings.cache_clear()
    return _cached_settings()
