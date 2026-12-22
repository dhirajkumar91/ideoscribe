"""Tests for standard dotenv loading, explicit env precedence, caching, and provider config."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from dotenv import load_dotenv

import research_core.config as cfg_mod
from research_core.config import PlatformSettings, get_settings
from research_core.providers.llm.registry import ProviderRegistry, get_provider_registry
from research_core.services.search_orchestrator import BraveSearchAdapter, ExaSearchAdapter, ResearchSearchOrchestrator


def _clear_keys(monkeypatch: pytest.MonkeyPatch, keys: list[str]) -> None:
    for k in keys:
        monkeypatch.delenv(k, raising=False)


def test_load_all_provider_keys_from_dotenv_and_other_cwd(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    target_keys = [
        "GEMINI_API_KEY",
        "GROQ_API_KEY",
        "SAMBANOVA_API_KEY",
        "OPENROUTER_API_KEY",
        "OPENROUTER_FAST_MODEL",
        "OPENROUTER_REASONING_MODEL",
        "EXA_API_KEY",
        "BRAVE_SEARCH_API_KEY",
    ]
    _clear_keys(monkeypatch, target_keys)

    fake_backend = tmp_path / "backend"
    fake_backend.mkdir()
    fake_env = fake_backend / ".env"
    fake_env.write_text(
        "\n".join(
            [
                "GEMINI_API_KEY=gemini_fake_1",
                "GROQ_API_KEY=groq_fake_1",
                "SAMBANOVA_API_KEY=samba_fake_1",
                "OPENROUTER_API_KEY=or_fake_1",
                "OPENROUTER_FAST_MODEL=meta-llama/llama-3.3-70b-instruct:free",
                "OPENROUTER_REASONING_MODEL=qwen/qwen3-235b-a22b:free",
                "EXA_API_KEY=exa_fake_1",
                "BRAVE_SEARCH_API_KEY=brave_fake_1",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cfg_mod, "_BACKEND_DIR", fake_backend)

    other_dir = tmp_path / "some_other_workdir"
    other_dir.mkdir()
    monkeypatch.chdir(other_dir)

    settings = get_settings(reload=True)
    assert settings.llm.gemini_api_key == "gemini_fake_1"
    assert settings.gateway.groq_api_key == "groq_fake_1"
    assert settings.gateway.sambanova_api_key == "samba_fake_1"
    assert settings.gateway.openrouter_api_key == "or_fake_1"
    assert settings.search_orchestration.exa_api_key == "exa_fake_1"
    assert settings.search_orchestration.brave_api_key == "brave_fake_1"

    reg = get_provider_registry(reset=True)
    assert reg.is_provider_configured("gemini") is True
    assert reg.is_provider_configured("groq") is True
    assert reg.is_provider_configured("sambanova") is True
    assert reg.is_provider_configured("openrouter") is True

    orch = ResearchSearchOrchestrator()
    assert orch.exa.is_configured is True
    assert orch.brave.is_configured is True


def test_explicit_env_precedence_and_missing_or_empty_keys(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    target_keys = [
        "GROQ_API_KEY",
        "SAMBANOVA_API_KEY",
        "OPENROUTER_API_KEY",
        "OPENROUTER_FAST_MODEL",
        "EXA_API_KEY",
        "BRAVE_SEARCH_API_KEY",
    ]
    _clear_keys(monkeypatch, target_keys)

    fake_backend = tmp_path / "backend"
    fake_backend.mkdir()
    fake_env = fake_backend / ".env"
    fake_env.write_text(
        "\n".join(
            [
                "GROQ_API_KEY=groq_from_file",
                "SAMBANOVA_API_KEY=samba_from_file",
                "OPENROUTER_API_KEY=",
                "OPENROUTER_FAST_MODEL=meta-llama/llama-3.3-70b-instruct:free",
                "EXA_API_KEY=exa_from_file",
                "BRAVE_SEARCH_API_KEY=",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(cfg_mod, "_BACKEND_DIR", fake_backend)

    # Explicit deployment env overrides (including explicit empty value) win over .env via override=False
    monkeypatch.setenv("GROQ_API_KEY", "groq_explicit_deployment_override")
    monkeypatch.setenv("EXA_API_KEY", "")

    settings = get_settings(reload=True)
    assert settings.gateway.groq_api_key == "groq_explicit_deployment_override"
    assert settings.gateway.sambanova_api_key == "samba_from_file"
    assert settings.gateway.openrouter_api_key == ""
    assert settings.search_orchestration.exa_api_key == ""
    assert settings.search_orchestration.brave_api_key == ""

    reg = ProviderRegistry()
    assert reg.is_provider_configured("groq") is True
    assert reg.is_provider_configured("sambanova") is True
    assert reg.is_provider_configured("openrouter") is False
    assert ExaSearchAdapter().is_configured is False
    assert BraveSearchAdapter().is_configured is False


def test_cached_settings_and_explicit_reload(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    _clear_keys(monkeypatch, ["GROQ_API_KEY", "EXA_API_KEY", "BRAVE_SEARCH_API_KEY"])

    fake_backend = tmp_path / "backend"
    fake_backend.mkdir()
    fake_env = fake_backend / ".env"
    fake_env.write_text("GROQ_API_KEY=initial_key\n", encoding="utf-8")
    monkeypatch.setattr(cfg_mod, "_BACKEND_DIR", fake_backend)

    first = get_settings(reload=True)
    assert first.gateway.groq_api_key == "initial_key"

    monkeypatch.setenv("GROQ_API_KEY", "reloaded_key")
    # Cached call returns initial snapshot until reload=True
    assert get_settings().gateway.groq_api_key == "initial_key"
    assert get_settings(reload=True).gateway.groq_api_key == "reloaded_key"

    load_dotenv(fake_env, override=False)
    assert os.getenv("GROQ_API_KEY") == "reloaded_key"
