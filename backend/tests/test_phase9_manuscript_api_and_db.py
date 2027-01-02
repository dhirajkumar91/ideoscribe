"""API, PostgreSQL/SQLite persistence, LangGraph isolation & Alembic tests for Phase 9."""

from __future__ import annotations

import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import api.routes.manuscript as ms_routes
import api.services.research_agent as ra
from adapters.persistence.postgres_manuscript import PostgresManuscriptRepository
from auth.dependencies import get_current_user
from database.models.evaluation import EvaluationMetricResult, ModelEvaluation
from database.models.experiment_tracking import ExperimentConfigVersion, ExperimentRun, ResearchExperiment
from database.models.research_code_workspace import CodeGenerationVersion, ResearchCodeProject
from database.models.research_dataset import DatasetSplit, DatasetVersion, ResearchDataset
from database.models.research_environment import ResearchEnvironment
from database.models.research_execution import ExecutionJob
from database.models.research_lifecycle import ResearchHypothesis, ResearchMethodology, SolutionDesign
from database.models.research_model_design import ModelArchitectureVersion, ModelDesign
from main import app
from research_core.agents.manuscript_nodes import (
    make_citation_validation_node,
    make_claim_validation_node,
    make_evidence_aggregation_node,
    make_figure_table_generation_node,
    make_manuscript_context_retrieval_node,
    make_manuscript_export_node,
    make_manuscript_review_node,
    make_outline_generation_node,
    make_section_generation_node,
)
from research_core.providers.llm.base import LLMProvider, LLMResponse
from research_core.services.manuscript import ManuscriptRegistry
from tests.test_phase9_manuscript_services import _seed_project, _sqlite_factory


class _FakeLLM(LLMProvider):
    def generate(self, prompt, **kwargs) -> LLMResponse:
        return LLMResponse(text="Grounded draft with wer=0.125.", model="fake", provider="fake")


def test_phase9_api_end_to_end_ownership_and_export(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    factory = _sqlite_factory()
    seeded = _seed_project(factory, tmp_path, owner_id="user-a", with_eval=True)
    repo = PostgresManuscriptRepository(session_factory=factory)

    current_user = {"id": "user-a", "role": "researcher"}
    app.dependency_overrides[get_current_user] = lambda: current_user
    monkeypatch.setattr(
        ms_routes,
        "_registry",
        lambda: ManuscriptRegistry(repo, artifact_store=seeded["store"]),
    )

    try:
        client = TestClient(app)

        created = client.post(
            f"/api/projects/{seeded['project_id']}/manuscripts",
            json={"title": "DSS Speech Study", "manuscript_type": "research_article", "citation_style": "IEEE"},
        )
        assert created.status_code == 200, created.text
        ms_id = created.json()["id"]

        # Cross-owner isolation check
        current_user["id"] = "user-b"
        assert client.get(f"/api/manuscripts/{ms_id}").status_code == 404
        assert client.post(f"/api/manuscripts/{ms_id}/validate").status_code == 404
        current_user["id"] = "user-a"

        # Outline & section draft
        out_res = client.post(f"/api/manuscripts/{ms_id}/outline/generate", json={"include_planned_sections": False})
        assert out_res.status_code == 200
        sections = out_res.json()["sections"]
        res_sec = next(s for s in sections if s["section_type"] == "results")

        gen_sec = client.post(f"/api/manuscripts/{ms_id}/sections/{res_sec['section_id']}/generate", json={})
        assert gen_sec.status_code == 200
        assert "0.125" in gen_sec.json()["content"]

        # Patch researcher text cleanly
        patch_res = client.patch(
            f"/api/manuscripts/{ms_id}/sections/{res_sec['section_id']}",
            json={"content": "Measured validation split wer=0.125 across ten speakers."},
        )
        assert patch_res.status_code == 200

        # Generate figure & table, validate claims & citations
        assert client.post(f"/api/manuscripts/{ms_id}/figures/generate", json={"figure_type": "metric_comparison"}).status_code == 200
        assert client.post(f"/api/manuscripts/{ms_id}/tables/generate", json={"table_type": "main_evaluation_results"}).status_code == 200
        assert client.post(f"/api/manuscripts/{ms_id}/citations/validate", json={"renumber_ieee": True}).status_code == 200
        val_res = client.post(f"/api/manuscripts/{ms_id}/validate")
        assert val_res.status_code == 200

        # A draft of the current text can be downloaded before approval; nothing is recorded.
        import pymupdf

        draft = client.get(f"/api/manuscripts/{ms_id}/draft/download", params={"format": "pdf"})
        assert draft.status_code == 200, draft.text
        assert draft.content.startswith(b"%PDF") and "_DRAFT.pdf" in draft.headers["content-disposition"]
        draft_text = "".join(p.get_text() for p in pymupdf.open(stream=draft.content, filetype="pdf"))
        assert "DRAFT" in draft_text and "Measured validation split" in draft_text
        assert "Tables and Figures" in draft_text  # manually generated figure/table artifacts are kept
        draft_docx = client.get(f"/api/manuscripts/{ms_id}/draft/download", params={"format": "docx"})
        assert draft_docx.status_code == 200 and draft_docx.content[:2] == b"PK"
        assert client.get(f"/api/manuscripts/{ms_id}/draft/download", params={"format": "latex"}).status_code == 422
        assert client.get(f"/api/manuscripts/{ms_id}/exports").json()["exports"] == []
        current_user["id"] = "user-b"
        assert client.get(f"/api/manuscripts/{ms_id}/draft/download").status_code == 404
        current_user["id"] = "user-a"

        # Unapproved export blocked
        assert client.post(f"/api/manuscripts/{ms_id}/export", json={"export_format": "markdown"}).status_code == 422

        # Approve and export Markdown + LaTeX + PDF + DOCX
        app_res = client.post(f"/api/manuscripts/{ms_id}/review/approve", json={"change_summary": "Ready for export"})
        assert app_res.status_code == 200, app_res.text
        assert client.post(f"/api/manuscripts/{ms_id}/export", json={"export_format": "markdown"}).status_code == 200
        assert client.post(f"/api/manuscripts/{ms_id}/export", json={"export_format": "latex"}).status_code == 200
        assert client.post(f"/api/manuscripts/{ms_id}/export", json={"export_format": "pdf"}).status_code == 200

        docx_res = client.post(f"/api/manuscripts/{ms_id}/export", json={"export_format": "docx"})
        assert docx_res.status_code == 200, docx_res.text

        exports = client.get(f"/api/manuscripts/{ms_id}/exports").json()["exports"]
        assert len(exports) == 4

        # Download rebuilds the file from its immutable version; other owners cannot download it.
        docx_export = next(e for e in exports if e["export_format"] == "docx")
        dl = client.get(f"/api/manuscripts/{ms_id}/exports/{docx_export['id']}/download")
        assert dl.status_code == 200
        assert dl.content[:2] == b"PK"  # DOCX is a zip container
        assert "attachment" in dl.headers["content-disposition"]
        current_user["id"] = "user-b"
        assert client.get(f"/api/manuscripts/{ms_id}/exports/{docx_export['id']}/download").status_code == 404
        current_user["id"] = "user-a"
    finally:
        app.dependency_overrides.clear()


def test_phase9_langgraph_nodes_and_tool_isolation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    factory = _sqlite_factory()
    seeded = _seed_project(factory, tmp_path, owner_id="user-a", with_eval=True)
    repo = PostgresManuscriptRepository(session_factory=factory)
    reg = ManuscriptRegistry(repo, artifact_store=seeded["store"])
    from research_core.services.manuscript.schemas import ManuscriptCreateInput

    ms = reg.create_manuscript(
        owner_id="user-a", project_id=seeded["project_id"], payload=ManuscriptCreateInput(title="Graph Study")
    )

    state: dict[str, Any] = {
        "owner_id": "user-a",
        "project_id": seeded["project_id"],
        "scope": "project",
        "manuscript_id": ms["id"],
        "events": [],
    }
    state.update(make_evidence_aggregation_node(reg)(state))
    state.update(make_outline_generation_node(reg)(state))
    state["section_id"] = state["outline_sections"][0]["section_id"]
    state.update(make_manuscript_context_retrieval_node(reg)(state))
    state.update(make_section_generation_node(reg)(state))
    state.update(make_citation_validation_node(reg)(state))
    state.update(make_claim_validation_node(reg)(state))
    state["table_type"] = "main_evaluation_results"
    state.update(make_figure_table_generation_node(reg)(state))

    # Review node must stop at awaiting_researcher_review without self-approving!
    rev = make_manuscript_review_node(reg)(state)
    assert rev["status"] == "awaiting_researcher_review"
    blocked_exp = make_manuscript_export_node(reg)(state)
    assert blocked_exp["export_result"]["status"] == "awaiting_researcher_approval"

    class _ChatRepoStub:
        def list_paper_records(self, _pid):
            return []

    monkeypatch.setattr(ra, "PostgresResearchChatRepository", lambda: _ChatRepoStub())
    monkeypatch.setattr(ra, "_services", lambda: (None, type("S", (), {"provider": _FakeLLM()})(), None, None, None))

    seen: dict[str, set[str]] = {}
    orig_create = __import__("research_core.agents.graph", fromlist=["create_research_agent"]).create_research_agent

    def _cap(label: str):
        def _fn(provider, registry, **kw):
            seen[label] = {t.name for t in registry._tools.values()}
            return orig_create(provider, registry, **kw)
        return _fn

    monkeypatch.setattr("research_core.agents.graph.create_research_agent", _cap("general"))
    ra.build_general_agent(web_search_enabled=True)
    monkeypatch.setattr("research_core.agents.graph.create_research_agent", _cap("project"))
    ra.build_project_agent(
        owner_id="user-a",
        project={"id": str(uuid.uuid4()), "external_id": "p", "name": "P"},
        scope="project",
        selected_paper_ids=[],
    )

    phase9_tools = {
        "create_manuscript",
        "retrieve_manuscript_evidence",
        "generate_manuscript_outline",
        "generate_manuscript_section",
        "revise_manuscript_section",
        "validate_manuscript_citations",
        "validate_manuscript_claims",
        "generate_manuscript_figure_or_table",
        "compare_manuscript_versions",
        "prepare_manuscript_export",
    }
    assert seen["general"].isdisjoint(phase9_tools)
    assert phase9_tools.issubset(seen["project"])


def test_phase9_alembic_heads_and_sql() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    heads = subprocess.run([sys.executable, "-m", "alembic", "heads"], cwd=str(backend_dir), capture_output=True, text=True, check=True)
    lines = [ln.strip() for ln in heads.stdout.splitlines() if ln.strip()]
    assert len(lines) == 1
    history = subprocess.run([sys.executable, "-m", "alembic", "history"], cwd=str(backend_dir), capture_output=True, text=True, check=True)
    assert "f3a9d2e64c12" in history.stdout

    sql = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head", "--sql"], cwd=str(backend_dir), capture_output=True, text=True, check=True)
    for table in (
        "research_manuscripts",
        "manuscript_versions",
        "manuscript_sections",
        "manuscript_claims",
        "manuscript_citations",
        "manuscript_artifacts",
        "manuscript_exports",
    ):
        assert f"CREATE TABLE {table}" in sql.stdout
