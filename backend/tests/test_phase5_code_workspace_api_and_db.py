"""Phase 5 tests for code workspace ORM models, Alembic migration, versioning, restoration, ownership, and API routes."""

from __future__ import annotations

import json
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.dialects.postgresql import JSONB, UUID as PG_UUID
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


@compiles(PG_UUID, "sqlite")
def _compile_pg_uuid_sqlite(_element: Any, _compiler: Any, **_kw: Any) -> str:
    return "CHAR(36)"


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(_element: Any, _compiler: Any, **_kw: Any) -> str:
    return "JSON"


import api.routes.code_workspace as cw_routes
from adapters.persistence.postgres_code_workspace import PostgresCodeWorkspaceRepository
from auth.dependencies import get_current_user
from database.models.analysis_report import AnalysisReport
from database.models.research_code_workspace import (
    CodeGenerationVersion,
    CodeWorkspaceFile,
    ResearchCodeProject,
)
from database.models.research_dataset import DatasetInspectionReport, DatasetSplit, DatasetVersion, ResearchDataset
from database.models.research_environment import ResearchEnvironment
from database.models.research_lifecycle import (
    GapVerificationReport,
    ResearchHypothesis,
    ResearchMethodology,
    SolutionDesign,
)
from database.models.research_model_design import ModelArchitectureVersion, ModelDesign
from database.models.research_workspace import ResearchProject
from execution.code_workspace.project_manager import CodeWorkspaceProjectManager
from main import app
from research_core.providers.llm.base import LLMProvider, LLMResponse
from research_core.services.code_generation import CodeGenerationService


class _FakeRepairLLM(LLMProvider):
    def __init__(self, repaired_source: str) -> None:
        self._repaired = repaired_source

    def generate(
        self,
        prompt: str | list[Any],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        response_mime_type: str | None = None,
        response_schema: Any | None = None,
    ) -> LLMResponse:
        return LLMResponse(
            text=json.dumps({
                "edits": [{
                    "file": "src/models/model.py",
                    "explanation": "Restored valid PyTorch model implementation.",
                    "content": self._repaired,
                }]
            }),
            model="fake",
            provider="fake",
        )


def _sqlite_session_factory():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn: Any, _record: Any) -> None:
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    for tbl in (
        ResearchProject.__table__,
        AnalysisReport.__table__,
        GapVerificationReport.__table__,
        ResearchHypothesis.__table__,
        SolutionDesign.__table__,
        ResearchMethodology.__table__,
        ResearchEnvironment.__table__,
        ResearchDataset.__table__,
        DatasetVersion.__table__,
        DatasetInspectionReport.__table__,
        DatasetSplit.__table__,
        ModelDesign.__table__,
        ModelArchitectureVersion.__table__,
        ResearchCodeProject.__table__,
        CodeGenerationVersion.__table__,
        CodeWorkspaceFile.__table__,
    ):
        tbl.create(engine, checkfirst=True)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


def _seed_approved_model(session_factory: Any, *, owner_id: str, approved: bool = True) -> dict[str, str]:
    with session_factory() as session:
        with session.begin():
            proj = ResearchProject(id=uuid.uuid4(), owner_id=owner_id, external_id=f"cw-{uuid.uuid4().hex[:6]}", name="CW Project", description="")
            session.add(proj)
            session.flush()

            hyp = ResearchHypothesis(
                id=uuid.uuid4(),
                project_id=proj.id,
                owner_id=owner_id,
                source_gap_id="g1",
                title="H1",
                problem_statement="P",
                hypothesis_statement="H",
                expected_outcome="O",
                validation_criteria=["f1_macro"],
                status="approved",
            )
            session.add(hyp)
            session.flush()

            sol = SolutionDesign(
                id=uuid.uuid4(),
                project_id=proj.id,
                owner_id=owner_id,
                hypothesis_id=hyp.id,
                title="S1",
                model_strategy="custom_from_scratch",
                research_problem="P",
                proposed_approach="Custom dense",
                technical_reasoning="Reason",
                limitations=["Compute"],
                status="approved",
            )
            session.add(sol)
            session.flush()

            meth = ResearchMethodology(
                id=uuid.uuid4(),
                project_id=proj.id,
                owner_id=owner_id,
                solution_design_id=sol.id,
                title="Meth",
                version=1,
                architecture_description="Custom",
                component_descriptions=[{"name": "Dense"}],
                data_preprocessing=["norm"],
                dataset_split_strategy="stratified",
                baseline_methods=["LR"],
                proposed_method="Custom",
                training_strategy="AdamW",
                hyperparameters={"lr": 0.001, "epochs": 5},
                evaluation_metrics=["f1_macro"],
            )
            session.add(meth)
            session.flush()

            ds = ResearchDataset(
                id=uuid.uuid4(),
                owner_id=owner_id,
                project_id=proj.id,
                name="TabularDS",
                domain_id="tabular_ml",
                format_name="csv",
            )
            session.add(ds)
            session.flush()

            dver = DatasetVersion(
                id=uuid.uuid4(),
                dataset_id=ds.id,
                project_id=proj.id,
                owner_id=owner_id,
                version_number=1,
                storage_uri=f"local://dataset/{owner_id}/{proj.id}/ds/data.csv",
                relative_path=f"{owner_id}/{proj.id}/ds/data.csv",
                filename="data.csv",
                sha256="a" * 64,
                size_bytes=200,
            )
            session.add(dver)
            session.flush()

            dsplit = DatasetSplit(
                id=uuid.uuid4(),
                dataset_id=ds.id,
                version_id=dver.id,
                project_id=proj.id,
                owner_id=owner_id,
                name="approved_split",
                strategy="stratified",
                random_seed=42,
                split_assignments={"train": ["r1", "r2"], "validation": ["r3"], "test": ["r4"]},
                status="approved",
            )
            session.add(dsplit)
            session.flush()

            spec = {
                "model_name": "CustomTabNet",
                "description": "Custom gated dense model",
                "research_hypothesis_id": str(hyp.id),
                "solution_design_id": str(sol.id),
                "methodology_id": str(meth.id),
                "dataset_version_id": str(dver.id),
                "domain_id": "tabular_ml",
                "framework": "pytorch",
                "model_strategy": "custom_from_scratch",
                "architecture_type": "custom_mlp",
                "input_specification": {"modality": "tabular"},
                "output_specification": {"shape": ["batch", 2]},
                "components": [
                    {"component_id": "in_1", "registry_key": "input_tensor", "category": "input"},
                    {"component_id": "dense_1", "registry_key": "linear_dense", "category": "dense", "config": {"in_features": 8, "out_features": 16}},
                    {"component_id": "head_1", "registry_key": "classification_head", "category": "classification_head", "config": {"in_features": 16, "num_classes": 2}},
                ],
                "loss_functions": ["cross_entropy"],
                "evaluation_metrics": ["f1_macro"],
                "limitations": ["Small depth"],
            }
            md = ModelDesign(
                id=uuid.uuid4(),
                project_id=proj.id,
                owner_id=owner_id,
                hypothesis_id=hyp.id,
                solution_design_id=sol.id,
                methodology_id=meth.id,
                dataset_version_id=dver.id,
                model_name="CustomTabNet",
                strategy="custom_from_scratch",
                framework="pytorch",
                architecture_spec=spec,
                validation_report={"valid": True, "status": "valid"},
                review_status="approved" if approved else "proposed",
            )
            session.add(md)
            session.flush()
            return {"project_id": str(proj.id), "model_design_id": str(md.id), "split_id": str(dsplit.id)}


def test_alembic_migration_b9d4e8f15c05_generates_code_workspace_ddl() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "a3b9d7e42c04:head", "--sql"],
        cwd=backend_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    for tbl in ("research_code_projects", "code_generation_versions", "code_workspace_files"):
        assert f"CREATE TABLE {tbl}" in proc.stdout


def test_code_workspace_api_end_to_end_editing_repair_versioning_and_ownership(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    session_factory = _sqlite_session_factory()
    approved_ctx = _seed_approved_model(session_factory, owner_id="owner-1", approved=True)
    unapproved_ctx = _seed_approved_model(session_factory, owner_id="owner-1", approved=False)
    repo = PostgresCodeWorkspaceRepository(session_factory=session_factory)
    ws_manager = CodeWorkspaceProjectManager(tmp_path / "code_ws")

    repair_holder: dict[str, str] = {"good_model": ""}
    active_user = {"id": "owner-1"}
    app.dependency_overrides[get_current_user] = lambda: active_user
    monkeypatch.setattr(cw_routes, "_repository", lambda: repo)
    monkeypatch.setattr(cw_routes, "_workspace_manager", lambda: ws_manager)
    monkeypatch.setattr(
        cw_routes,
        "_service",
        lambda *, with_llm=False: CodeGenerationService(
            repo,
            workspace_manager=ws_manager,
            provider=_FakeRepairLLM(repair_holder["good_model"]) if with_llm else None,
        ),
    )

    try:
        client = TestClient(app)

        # 1. Unapproved ModelDesign cannot generate code
        blocked = client.post(f"/api/model-designs/{unapproved_ctx['model_design_id']}/generate-code")
        assert blocked.status_code == 422

        # 2. Generate complete editable project from approved ModelDesign
        gen_res = client.post(
            f"/api/model-designs/{approved_ctx['model_design_id']}/generate-code",
            json={"dataset_split_id": approved_ctx["split_id"]},
        )
        assert gen_res.status_code == 200
        cp = gen_res.json()["code_project"]
        v1 = gen_res.json()["version"]
        assert cp["validation_status"] == "valid"
        assert cp["current_version_number"] == 1
        assert cp["review_status"] == "proposed"

        # 3. List, get, and browse files
        assert len(client.get(f"/api/projects/{approved_ctx['project_id']}/code-projects").json()["items"]) == 1
        assert client.get(f"/api/code-projects/{cp['id']}").status_code == 200
        files_list = client.get(f"/api/code-projects/{cp['id']}/files").json()["items"]
        assert any(item["relative_path"] == "src/models/model.py" for item in files_list)

        model_read = client.get(f"/api/code-projects/{cp['id']}/files/src/models/model.py")
        assert model_read.status_code == 200
        repair_holder["good_model"] = model_read.json()["content"]
        assert "dense_1" in repair_holder["good_model"]

        # 4. Path traversal blocked on file API
        assert client.get(f"/api/code-projects/{cp['id']}/files/../../secret.txt").status_code in {404, 422}

        # 5. Edit file introduces broken code -> creates v2, /validate detects error, /approve blocked (422)
        edit_res = client.put(
            f"/api/code-projects/{cp['id']}/files/src/models/model.py",
            json={"content": "def broken(:\n", "change_summary": "Intentional syntax error"},
        )
        assert edit_res.status_code == 200
        v2 = edit_res.json()["version"]
        assert v2["version_number"] == 2
        assert edit_res.json()["validation_report"]["valid"] is False

        val_res = client.post(f"/api/code-projects/{cp['id']}/validate")
        assert val_res.status_code == 200
        assert val_res.json()["valid"] is False
        assert client.post(f"/api/code-projects/{cp['id']}/approve").status_code == 422

        # 6. Bounded AI repair proposal creates proposed_repair without overwriting active v2 file!
        prop_res = client.post(f"/api/code-projects/{cp['id']}/repair-proposal")
        assert prop_res.status_code == 200
        proposal = prop_res.json()
        assert proposal["requires_researcher_approval"] is True
        assert proposal["validation_report"]["valid"] is True
        assert client.get(f"/api/code-projects/{cp['id']}/files/src/models/model.py").json()["content"] == "def broken(:\n"

        # 7. Compare versions + restore v1 creates non-destructive audit v4 -> approve passes
        cmp_res = client.get(
            f"/api/code-projects/{cp['id']}/versions/{v1['id']}/compare",
            params={"target_version_id": v2["id"]},
        )
        assert cmp_res.status_code == 200
        assert cmp_res.json()["changed_files"] == 1

        restored = client.post(f"/api/code-projects/{cp['id']}/versions/{v1['id']}/restore")
        assert restored.status_code == 200
        assert restored.json()["version_number"] >= 3
        assert len(client.get(f"/api/code-projects/{cp['id']}/versions").json()["items"]) >= 3

        app_res = client.post(f"/api/code-projects/{cp['id']}/approve", json={"review_notes": "Ready for Phase 6"})
        assert app_res.status_code == 200
        assert app_res.json()["review_status"] == "approved"

        # 8. Cross-user access rejection (forged X-Client-Id ignored!)
        active_user["id"] = "owner-2"
        assert client.get(f"/api/code-projects/{cp['id']}", headers={"X-Client-Id": "owner-1"}).status_code == 404
        assert client.get(f"/api/code-projects/{cp['id']}/files").status_code == 404
        assert client.put(f"/api/code-projects/{cp['id']}/files/README.md", json={"content": "hijack"}).status_code == 404
        assert client.post(f"/api/code-projects/{cp['id']}/approve").status_code == 404
    finally:
        app.dependency_overrides.clear()
