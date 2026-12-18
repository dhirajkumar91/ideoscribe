"""Phase 0 integration tests verifying backend and MCP adapters use centralized configuration."""

from __future__ import annotations

from pathlib import Path

import pytest

from api.services import quick_tools, research_repository
from mcp_server.config import MCPConfig


def test_research_repository_uses_centralized_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("RESEARCH_REPOSITORY_BACKEND", "json")
    monkeypatch.setenv("RESEARCH_JSON_STORAGE_DIR", str(tmp_path / "repo_json"))

    repo = research_repository.create_research_repository()
    assert repo.__class__.__name__ == "CachedAnalysisRepository"
    assert repo.repository.__class__.__name__ == "JSONFileRepository"

    monkeypatch.setenv("RESEARCH_REPOSITORY_BACKEND", "none")
    with pytest.raises(ValueError, match="postgres.*json"):
        research_repository.create_research_repository()


def test_quick_tools_services_read_centralized_llm_and_upload_settings(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    upload_dir = tmp_path / "uploads"
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.8-flash")
    monkeypatch.setenv("RESEARCH_UPLOAD_DIRECTORY", str(upload_dir))
    monkeypatch.setenv("RESEARCH_REPOSITORY_BACKEND", "json")
    monkeypatch.setenv("RESEARCH_JSON_STORAGE_DIR", str(tmp_path / "quick_tools_json"))

    _repo, paper_service, _gap_service, _comparison_service, _workflow = quick_tools._services()
    assert paper_service.provider.model == "gemini-3.8-flash"
    assert paper_service.pdf_adapter.upload_directory == upload_dir.resolve()
    assert paper_service.pdf_adapter.max_bytes == 50 * 1024 * 1024


def test_mcp_config_preserves_json_default_via_platform_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.delenv("RESEARCH_REPOSITORY_BACKEND", raising=False)
    monkeypatch.setenv("RESEARCH_JSON_STORAGE_DIR", str(tmp_path / "mcp_json"))
    monkeypatch.setenv("GEMINI_MAX_RETRIES", "4")

    cfg = MCPConfig.from_env()
    assert cfg.repository_backend == "json"
    assert cfg.json_storage_directory == (tmp_path / "mcp_json").resolve()
    assert cfg.retry_count == 4
