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
    single_db: bool = True
    socket_timeout_seconds: float = 5.0
    socket_connect_timeout_seconds: float = 5.0
    ttl_seconds: int = 3600

    @classmethod
    def from_env(cls) -> "CacheSettings":
        return cls(
            redis_url=os.getenv("REDIS_URL", "").strip(),
            single_db=_parse_bool(os.getenv("REDIS_SINGLE_DB"), True),
            socket_timeout_seconds=_parse_float(os.getenv("REDIS_SOCKET_TIMEOUT_SECONDS"), 5.0, minimum=0.5),
            socket_connect_timeout_seconds=_parse_float(os.getenv("REDIS_SOCKET_CONNECT_TIMEOUT_SECONDS"), 5.0, minimum=0.5),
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
class MultiProviderGatewaySettings:
    groq_api_key: str = ""
    groq_fast_model: str = "qwen/qwen3.8-27b"
    groq_reasoning_model: str = "openai/gpt-oss-120b"
    groq_max_concurrent_requests: int = 2
    groq_timeout_seconds: float = 90.0
    groq_max_output_tokens: int | None = None

    sambanova_api_key: str = ""
    sambanova_base_url: str = "https://api.sambanova.ai/v1"
    sambanova_reasoning_model: str = "gpt-oss-120b"
    sambanova_timeout_seconds: float = 90.0
    sambanova_max_concurrent_requests: int = 1

    openrouter_api_key: str = ""
    openrouter_fast_model: str = ""
    openrouter_reasoning_model: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_timeout_seconds: float = 90.0
    openrouter_max_concurrent_requests: int = 1
    openrouter_site_url: str = ""
    openrouter_app_name: str = "Ideoscribe"

    free_tier_only: bool = True
    allow_paid_requests: bool = False
    max_provider_fallbacks: int = 3
    provider_cooldown_seconds: float = 300.0
    quota_tracking_enabled: bool = True
    usage_tracking_enabled: bool = True
    max_task_token_budget: int = 100000
    max_task_requests: int = 30
    max_task_duration_seconds: float = 600.0

    @classmethod
    def from_env(cls) -> "MultiProviderGatewaySettings":
        raw_groq_max = os.getenv("GROQ_MAX_OUTPUT_TOKENS", "").strip()
        groq_max_tokens: int | None = None
        if raw_groq_max:
            groq_max_tokens = _parse_int(raw_groq_max, 4096, minimum=64)
        free_only = _parse_bool(os.getenv("LLM_FREE_TIER_ONLY"), True)
        allow_paid = _parse_bool(os.getenv("LLM_ALLOW_PAID_REQUESTS"), False)
        if free_only and allow_paid:
            # Strict free-tier protection takes precedence when LLM_FREE_TIER_ONLY=true.
            allow_paid = False
        return cls(
            groq_api_key=os.getenv("GROQ_API_KEY", "").strip(),
            groq_fast_model=os.getenv("GROQ_FAST_MODEL", "qwen/qwen3.8-27b").strip() or "qwen/qwen3.8-27b",
            groq_reasoning_model=os.getenv("GROQ_REASONING_MODEL", "openai/gpt-oss-120b").strip() or "openai/gpt-oss-120b",
            groq_max_concurrent_requests=_parse_int(os.getenv("GROQ_MAX_CONCURRENT_REQUESTS"), 2, minimum=1),
            groq_timeout_seconds=_parse_float(os.getenv("GROQ_TIMEOUT_SECONDS"), 90.0, minimum=5.0),
            groq_max_output_tokens=groq_max_tokens,
            sambanova_api_key=os.getenv("SAMBANOVA_API_KEY", "").strip(),
            sambanova_base_url=(os.getenv("SAMBANOVA_BASE_URL", "https://api.sambanova.ai/v1").strip() or "https://api.sambanova.ai/v1").rstrip("/"),
            sambanova_reasoning_model=os.getenv("SAMBANOVA_REASONING_MODEL", "gpt-oss-120b").strip() or "gpt-oss-120b",
            sambanova_timeout_seconds=_parse_float(os.getenv("SAMBANOVA_TIMEOUT_SECONDS"), 90.0, minimum=5.0),
            sambanova_max_concurrent_requests=_parse_int(os.getenv("SAMBANOVA_MAX_CONCURRENT_REQUESTS"), 1, minimum=1),
            openrouter_api_key=os.getenv("OPENROUTER_API_KEY", "").strip(),
            openrouter_fast_model=os.getenv("OPENROUTER_FAST_MODEL", "").strip(),
            openrouter_reasoning_model=os.getenv("OPENROUTER_REASONING_MODEL", "").strip(),
            openrouter_base_url=(os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").strip() or "https://openrouter.ai/api/v1").rstrip("/"),
            openrouter_timeout_seconds=_parse_float(os.getenv("OPENROUTER_TIMEOUT_SECONDS"), 90.0, minimum=5.0),
            openrouter_max_concurrent_requests=_parse_int(os.getenv("OPENROUTER_MAX_CONCURRENT_REQUESTS"), 1, minimum=1),
            openrouter_site_url=os.getenv("OPENROUTER_SITE_URL", "").strip(),
            openrouter_app_name=os.getenv("OPENROUTER_APP_NAME", "Ideoscribe").strip() or "Ideoscribe",
            free_tier_only=free_only,
            allow_paid_requests=allow_paid,
            max_provider_fallbacks=_parse_int(os.getenv("LLM_MAX_PROVIDER_FALLBACKS"), 3, minimum=0),
            provider_cooldown_seconds=_parse_float(os.getenv("LLM_PROVIDER_COOLDOWN_SECONDS"), 300.0, minimum=5.0),
            quota_tracking_enabled=_parse_bool(os.getenv("LLM_QUOTA_TRACKING_ENABLED"), True),
            usage_tracking_enabled=_parse_bool(os.getenv("LLM_USAGE_TRACKING_ENABLED"), True),
            max_task_token_budget=_parse_int(os.getenv("LLM_MAX_TASK_TOKEN_BUDGET"), 100000, minimum=1000),
            max_task_requests=_parse_int(os.getenv("LLM_MAX_TASK_REQUESTS"), 30, minimum=1),
            max_task_duration_seconds=_parse_float(os.getenv("LLM_MAX_TASK_DURATION_SECONDS"), 600.0, minimum=10.0),
        )


@dataclass(frozen=True)
class ResearchSearchOrchestrationSettings:
    exa_api_key: str = ""
    exa_search_type: str = "auto"
    exa_num_results: int = 8
    exa_timeout_seconds: float = 20.0
    exa_max_text_characters: int = 12000

    brave_api_key: str = ""
    brave_endpoint: str = "https://api.search.brave.com/res/v1/web/search"
    brave_timeout_seconds: float = 20.0
    brave_max_results: int = 8

    tavily_api_key: str = ""
    tavily_timeout_seconds: float = 20.0
    tavily_max_results: int = 8

    jina_api_key: str = ""
    jina_reader_base_url: str = "https://r.jina.ai/"
    jina_timeout_seconds: float = 30.0
    jina_max_content_characters: int = 30000

    mode: Literal["quick", "standard", "deep_research"] = "standard"
    parallel_enabled: bool = True
    exa_brave_parallel: bool = True
    tavily_fallback: bool = True
    jina_enabled: bool = True
    max_parallel_queries: int = 3
    max_total_results: int = 20
    min_unique_relevant_sources: int = 5
    max_fallback_attempts: int = 1
    total_timeout_seconds: float = 60.0

    @classmethod
    def from_env(cls) -> "ResearchSearchOrchestrationSettings":
        mode_raw = os.getenv("RESEARCH_SEARCH_MODE", "standard").strip().lower()
        mode = mode_raw if mode_raw in {"quick", "standard", "deep_research"} else "standard"
        jina_base = (os.getenv("JINA_READER_BASE_URL", "https://r.jina.ai/").strip() or "https://r.jina.ai/")
        if not jina_base.endswith("/"):
            jina_base += "/"
        return cls(
            exa_api_key=os.getenv("EXA_API_KEY", "").strip(),
            exa_search_type=os.getenv("EXA_SEARCH_TYPE", "auto").strip() or "auto",
            exa_num_results=_parse_int(os.getenv("EXA_NUM_RESULTS"), 8, minimum=1),
            exa_timeout_seconds=_parse_float(os.getenv("EXA_TIMEOUT_SECONDS"), 20.0, minimum=2.0),
            exa_max_text_characters=_parse_int(os.getenv("EXA_MAX_TEXT_CHARACTERS"), 12000, minimum=500),
            brave_api_key=os.getenv("BRAVE_SEARCH_API_KEY", "").strip(),
            brave_endpoint=os.getenv("BRAVE_SEARCH_ENDPOINT", "https://api.search.brave.com/res/v1/web/search").strip(),
            brave_timeout_seconds=_parse_float(os.getenv("BRAVE_SEARCH_TIMEOUT_SECONDS"), 20.0, minimum=2.0),
            brave_max_results=_parse_int(os.getenv("BRAVE_SEARCH_MAX_RESULTS"), 8, minimum=1),
            tavily_api_key=os.getenv("TAVILY_API_KEY", "").strip(),
            tavily_timeout_seconds=_parse_float(os.getenv("TAVILY_TIMEOUT_SECONDS"), 20.0, minimum=2.0),
            tavily_max_results=_parse_int(os.getenv("TAVILY_MAX_RESULTS"), 8, minimum=1),
            jina_api_key=os.getenv("JINA_API_KEY", "").strip(),
            jina_reader_base_url=jina_base,
            jina_timeout_seconds=_parse_float(os.getenv("JINA_TIMEOUT_SECONDS"), 30.0, minimum=3.0),
            jina_max_content_characters=_parse_int(os.getenv("JINA_MAX_CONTENT_CHARACTERS"), 30000, minimum=500),
            mode=mode,  # type: ignore[arg-type]
            parallel_enabled=_parse_bool(os.getenv("RESEARCH_SEARCH_PARALLEL_ENABLED"), True),
            exa_brave_parallel=_parse_bool(os.getenv("RESEARCH_SEARCH_EXA_BRAVE_PARALLEL"), True),
            tavily_fallback=_parse_bool(os.getenv("RESEARCH_SEARCH_TAVILY_FALLBACK"), True),
            jina_enabled=_parse_bool(os.getenv("RESEARCH_SEARCH_JINA_ENABLED"), True),
            max_parallel_queries=_parse_int(os.getenv("RESEARCH_SEARCH_MAX_PARALLEL_QUERIES"), 3, minimum=1),
            max_total_results=_parse_int(os.getenv("RESEARCH_SEARCH_MAX_TOTAL_RESULTS"), 20, minimum=1),
            min_unique_relevant_sources=_parse_int(os.getenv("RESEARCH_SEARCH_MIN_UNIQUE_RELEVANT_SOURCES"), 5, minimum=1),
            max_fallback_attempts=_parse_int(os.getenv("RESEARCH_SEARCH_MAX_FALLBACK_ATTEMPTS"), 1, minimum=0),
            total_timeout_seconds=_parse_float(os.getenv("RESEARCH_SEARCH_TOTAL_TIMEOUT_SECONDS"), 60.0, minimum=5.0),
        )


@dataclass(frozen=True)
class MultiAgentOrchestrationSettings:
    enabled: bool = True
    master_supervisor_enabled: bool = True
    research_supervisor_enabled: bool = True
    development_supervisor_enabled: bool = True
    max_depth: int = 4
    max_iterations: int = 12
    max_tool_calls: int = 20
    max_retries: int = 2
    task_timeout_seconds: float = 300.0
    max_parallel_subtasks: int = 4
    max_parallel_paper_analyses: int = 2
    enable_model_escalation: bool = True
    enable_provider_fallback: bool = True
    allow_paid_fallback: bool = False
    allow_unconfigured_provider: bool = False

    # Paper batch & context budget settings
    max_parallel_papers: int = 2
    paper_analysis_max_chunks: int = 30
    paper_analysis_chunk_size_tokens: int = 6000
    paper_analysis_chunk_overlap_tokens: int = 500
    paper_analysis_output_reserve_tokens: int = 5000
    paper_batch_background_enabled: bool = True
    paper_batch_auto_start_gap_analysis: bool = False
    context_safety_margin: float = 0.15
    context_estimation_enabled: bool = True

    role_bindings: dict[str, tuple[str, str, str | None, str | None]] = field(default_factory=dict)

    @classmethod
    def from_env(cls) -> "MultiAgentOrchestrationSettings":
        max_par_papers = _parse_int(
            os.getenv("MAX_PARALLEL_PAPERS") or os.getenv("AGENT_MAX_PARALLEL_PAPER_ANALYSES"),
            2,
            minimum=1,
        )
        bindings: dict[str, tuple[str, str, str | None, str | None]] = {
            "master_supervisor": (
                os.getenv("AGENT_MASTER_MODEL_PROVIDER", "groq").strip().lower() or "groq",
                os.getenv("AGENT_MASTER_MODEL", "qwen/qwen3.8-27b").strip() or "qwen/qwen3.8-27b",
                "openrouter",
                os.getenv("OPENROUTER_FAST_MODEL", "").strip() or None,
            ),
            "research_supervisor": (
                os.getenv("AGENT_RESEARCH_SUPERVISOR_PROVIDER", "groq").strip().lower() or "groq",
                os.getenv("AGENT_RESEARCH_SUPERVISOR_MODEL", "qwen/qwen3.8-27b").strip() or "qwen/qwen3.8-27b",
                "openrouter",
                os.getenv("OPENROUTER_FAST_MODEL", "").strip() or None,
            ),
            "paper_analyst": (
                os.getenv("AGENT_PAPER_ANALYST_PROVIDER", "groq").strip().lower() or "groq",
                os.getenv("AGENT_PAPER_ANALYST_MODEL", "qwen/qwen3.8-27b").strip() or "qwen/qwen3.8-27b",
                os.getenv("AGENT_PAPER_ANALYST_FALLBACK_PROVIDER", "groq").strip().lower() or "groq",
                os.getenv("AGENT_PAPER_ANALYST_FALLBACK_MODEL", "openai/gpt-oss-120b").strip() or "openai/gpt-oss-120b",
            ),
            "gap_researcher": (
                os.getenv("AGENT_GAP_RESEARCHER_PROVIDER", "groq").strip().lower() or "groq",
                os.getenv("AGENT_GAP_RESEARCHER_MODEL", "openai/gpt-oss-120b").strip() or "openai/gpt-oss-120b",
                os.getenv("AGENT_GAP_RESEARCHER_FALLBACK_PROVIDER", "sambanova").strip().lower() or "sambanova",
                os.getenv("AGENT_GAP_RESEARCHER_FALLBACK_MODEL", "gpt-oss-120b").strip() or "gpt-oss-120b",
            ),
            "cross_paper_analyst": (
                os.getenv("AGENT_CROSS_PAPER_PROVIDER", "groq").strip().lower() or "groq",
                os.getenv("AGENT_CROSS_PAPER_MODEL", "openai/gpt-oss-120b").strip() or "openai/gpt-oss-120b",
                os.getenv("AGENT_CROSS_PAPER_FALLBACK_PROVIDER", "sambanova").strip().lower() or "sambanova",
                os.getenv("AGENT_CROSS_PAPER_FALLBACK_MODEL", "gpt-oss-120b").strip() or "gpt-oss-120b",
            ),
            # Writes research-proposal papers (Write paper): long, cited prose from reading notes.
            "paper_writer": (
                os.getenv("AGENT_PAPER_WRITER_PROVIDER", "groq").strip().lower() or "groq",
                os.getenv("AGENT_PAPER_WRITER_MODEL", "openai/gpt-oss-120b").strip() or "openai/gpt-oss-120b",
                os.getenv("AGENT_PAPER_WRITER_FALLBACK_PROVIDER", "sambanova").strip().lower() or "sambanova",
                os.getenv("AGENT_PAPER_WRITER_FALLBACK_MODEL", "gpt-oss-120b").strip() or "gpt-oss-120b",
            ),
            "development_supervisor": (
                os.getenv("AGENT_DEVELOPMENT_SUPERVISOR_PROVIDER", "groq").strip().lower() or "groq",
                os.getenv("AGENT_DEVELOPMENT_SUPERVISOR_MODEL", "qwen/qwen3.8-27b").strip() or "qwen/qwen3.8-27b",
                "openrouter",
                os.getenv("OPENROUTER_FAST_MODEL", "").strip() or None,
            ),
            "independent_reviewer": (
                os.getenv("AGENT_REVIEWER_PROVIDER", "sambanova").strip().lower() or "sambanova",
                os.getenv("AGENT_REVIEWER_MODEL", "gpt-oss-120b").strip() or "gpt-oss-120b",
                os.getenv("AGENT_REVIEWER_FALLBACK_PROVIDER", "groq").strip().lower() or "groq",
                os.getenv("AGENT_REVIEWER_FALLBACK_MODEL", "qwen/qwen3.8-27b").strip() or "qwen/qwen3.8-27b",
            ),
        }
        return cls(
            enabled=_parse_bool(os.getenv("MULTI_AGENT_ENABLED"), True),
            master_supervisor_enabled=_parse_bool(os.getenv("AGENT_MASTER_SUPERVISOR_ENABLED"), True),
            research_supervisor_enabled=_parse_bool(os.getenv("AGENT_RESEARCH_SUPERVISOR_ENABLED"), True),
            development_supervisor_enabled=_parse_bool(os.getenv("AGENT_DEVELOPMENT_SUPERVISOR_ENABLED"), True),
            max_depth=_parse_int(os.getenv("AGENT_MAX_DEPTH"), 4, minimum=1),
            max_iterations=_parse_int(os.getenv("AGENT_MAX_ITERATIONS"), 12, minimum=1),
            max_tool_calls=_parse_int(os.getenv("AGENT_MAX_TOOL_CALLS"), 20, minimum=1),
            max_retries=_parse_int(os.getenv("AGENT_MAX_RETRIES"), 2, minimum=0),
            task_timeout_seconds=_parse_float(os.getenv("AGENT_TASK_TIMEOUT_SECONDS"), 300.0, minimum=10.0),
            max_parallel_subtasks=_parse_int(os.getenv("AGENT_MAX_PARALLEL_SUBTASKS"), 4, minimum=1),
            max_parallel_paper_analyses=_parse_int(os.getenv("AGENT_MAX_PARALLEL_PAPER_ANALYSES"), max_par_papers, minimum=1),
            enable_model_escalation=_parse_bool(os.getenv("AGENT_ENABLE_MODEL_ESCALATION"), True),
            enable_provider_fallback=_parse_bool(os.getenv("AGENT_ENABLE_PROVIDER_FALLBACK"), True),
            allow_paid_fallback=False,
            allow_unconfigured_provider=_parse_bool(os.getenv("AGENT_ALLOW_UNCONFIGURED_PROVIDER"), False),
            max_parallel_papers=max_par_papers,
            paper_analysis_max_chunks=_parse_int(os.getenv("PAPER_ANALYSIS_MAX_CHUNKS"), 30, minimum=1),
            paper_analysis_chunk_size_tokens=_parse_int(os.getenv("PAPER_ANALYSIS_CHUNK_SIZE_TOKENS"), 6000, minimum=500),
            paper_analysis_chunk_overlap_tokens=_parse_int(os.getenv("PAPER_ANALYSIS_CHUNK_OVERLAP_TOKENS"), 500, minimum=0),
            paper_analysis_output_reserve_tokens=_parse_int(os.getenv("PAPER_ANALYSIS_OUTPUT_RESERVE_TOKENS"), 5000, minimum=500),
            paper_batch_background_enabled=_parse_bool(os.getenv("PAPER_BATCH_BACKGROUND_ENABLED"), True),
            paper_batch_auto_start_gap_analysis=_parse_bool(os.getenv("PAPER_BATCH_AUTO_START_GAP_ANALYSIS"), False),
            context_safety_margin=min(max(_parse_float(os.getenv("AGENT_CONTEXT_SAFETY_MARGIN"), 0.15), 0.0), 0.5),
            context_estimation_enabled=_parse_bool(os.getenv("AGENT_CONTEXT_ESTIMATION_ENABLED"), True),
            role_bindings=bindings,
        )


@dataclass(frozen=True)
class PlatformSettings:
    llm: LLMSettings
    storage: StorageSettings
    web_search: WebSearchSettings
    cache: CacheSettings
    sandbox: ExecutionSandboxSettings
    gateway: MultiProviderGatewaySettings = field(default_factory=MultiProviderGatewaySettings.from_env)
    search_orchestration: ResearchSearchOrchestrationSettings = field(
        default_factory=ResearchSearchOrchestrationSettings.from_env
    )
    agents: MultiAgentOrchestrationSettings = field(default_factory=MultiAgentOrchestrationSettings.from_env)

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
            gateway=MultiProviderGatewaySettings.from_env(),
            search_orchestration=ResearchSearchOrchestrationSettings.from_env(),
            agents=MultiAgentOrchestrationSettings.from_env(),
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
            "gateway": {
                "free_tier_only": self.gateway.free_tier_only,
                "allow_paid_requests": self.gateway.allow_paid_requests,
                "groq_configured": bool(self.gateway.groq_api_key),
                "sambanova_configured": bool(self.gateway.sambanova_api_key),
                "openrouter_configured": bool(self.gateway.openrouter_api_key),
                "gemini_configured": bool(self.llm.gemini_api_key),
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
            "search_orchestration": {
                "mode": self.search_orchestration.mode,
                "exa_configured": bool(self.search_orchestration.exa_api_key),
                "brave_configured": bool(self.search_orchestration.brave_api_key),
                "tavily_configured": bool(self.search_orchestration.tavily_api_key),
                "jina_enabled": self.search_orchestration.jina_enabled,
            },
            "agents": {
                "multi_agent_enabled": self.agents.enabled,
                "max_parallel_papers": self.agents.max_parallel_papers,
                "max_depth": self.agents.max_depth,
                "max_iterations": self.agents.max_iterations,
                "enable_model_escalation": self.agents.enable_model_escalation,
            },
            "cache": {
                "redis_configured": bool(self.cache.redis_url),
                "redis_single_db": self.cache.single_db,
                "redis_socket_timeout_seconds": self.cache.socket_timeout_seconds,
                "redis_socket_connect_timeout_seconds": self.cache.socket_connect_timeout_seconds,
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
