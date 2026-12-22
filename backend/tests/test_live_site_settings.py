"""Settings that differ between development and the live site."""

import json

import main
from api.routes import research_gap


def test_cors_defaults_to_the_dev_server(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "")
    assert main.cors_origins() == ["http://localhost:5173", "http://127.0.0.1:5173"]


def test_cors_origins_from_settings(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "https://a.example.com/, https://b.example.com")
    assert main.cors_origins() == ["https://a.example.com", "https://b.example.com"]


def test_gap_settings_fall_back_to_the_bundled_file(monkeypatch, tmp_path):
    bundled, saved = tmp_path / "bundled.json", tmp_path / "data" / "saved.json"
    bundled.write_text(json.dumps({**research_gap.DEFAULT_CONFIG, "minimum_gap_target": 6}))
    monkeypatch.setattr(research_gap, "BUNDLED_CONFIG_FILE", bundled)
    monkeypatch.setattr(research_gap, "CONFIG_FILE", saved)
    assert research_gap.get_research_gap_config()["minimum_gap_target"] == 6

    changed = research_gap.ResearchGapConfig(**{**research_gap.DEFAULT_CONFIG, "minimum_gap_target": 5})
    research_gap.update_research_gap_config(changed)
    assert research_gap.get_research_gap_config()["minimum_gap_target"] == 5
    assert json.loads(bundled.read_text())["minimum_gap_target"] == 6
