"""Phase 4 tests for model architecture ORM constraints, immutable versions, Alembic migration, and API endpoints."""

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
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool


@compiles(PG_UUID, "sqlite")
def _compile_pg_uuid_sqlite(_element: Any, _compiler: Any, **_kw: Any) -> str:
    return "CHAR(36)"


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(_element: Any, _compiler: Any, **_kw: Any) -> str:
    return "JSON"


import api.routes.model_workspace as mw_routes
from adapters.persistence.postgres_model_design import PostgresModelDesignRepository
from auth.dependencies import get_current_user
from database.models.analysis_report import AnalysisReport
from database.models.research_dataset import DatasetInspectionReport, DatasetVersion, ResearchDataset
from database.models.research_environment import ResearchEnvironment
from database.models.research_lifecycle import (
    GapVerificationReport,
    ResearchHypothesis,
    ResearchMethodology,
    SolutionDesign,
)
from database.models.research_model_design import ModelArchitectureVersion, ModelDesign
from database.models.research_workspace import ResearchProject
from main import app
from research_core.providers.llm.base import LLMProvider, LLMResponse
from research_core.services.model_management import ModelDesignService


class _FakeModelLLM(LLMProvider):
    def __init__(self, payloads: list[dict[str, Any]]) -> None:
        self._payloads = list(payloads)

    def generate(
        self,
        prompt: str | list[Any],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        response_mime_type: str | None = None,
        response_schema: Any | None = None,
    ) -> LLMResponse:
        return LLMResponse(text=json.dumps(self._payloads.pop(0)), model="fake", provider="fake")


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
        ModelDesign.__table__,
        ModelArchitectureVersion.__table__,
    ):
        tbl.create(engine, checkfirst=True)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


def _seed_context(session_factory: Any, *, owner_id: str, approved: bool = True) -> dict[str, str]:
    with session_factory() as session:
        with session.begin():
            proj = ResearchProject(id=uuid.uuid4(), owner_id=owner_id, external_id=f"mw-proj-{uuid.uuid4().hex[:8]}", name="MW Project", description="")
            session.add(proj)
            session.flush()

            hyp = ResearchHypothesis(
                id=uuid.uuid4(),
                project_id=proj.id,
                owner_id=owner_id,
                source_gap_id="g1",
                title="H1",
                problem_statement="P",
                hypothesis_statement="Custom layers improve convergence",
                expected_outcome="Lower loss",
                validation_criteria=["f1_macro"],
                status="approved" if approved else "proposed",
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
                proposed_approach="Custom residual net",
                technical_reasoning="Direct domain bias",
                limitations=["Compute"],
                status="approved" if approved else "proposed",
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
                component_descriptions=[{"name": "Enc"}],
                data_preprocessing=["scale"],
                dataset_split_strategy="stratified",
                baseline_methods=["Linear"],
                proposed_method="Custom",
                training_strategy="AdamW",
                hyperparameters={"lr": 0.001},
                evaluation_metrics=["f1_macro"],
            )
            session.add(meth)
            session.flush()
            return {"project_id": str(proj.id), "hypothesis_id": str(hyp.id), "solution_id": str(sol.id), "methodology_id": str(meth.id)}


def _spec_payload(ctx: dict[str, str], *, name: str = "CustomResMLP", strategy: str = "custom_from_scratch", out_dim: int = 32) -> dict[str, Any]:
    return {
        "model_name": name,
        "description": "Custom gated architecture",
        "research_hypothesis_id": ctx["hypothesis_id"],
        "solution_design_id": ctx["solution_id"],
        "methodology_id": ctx["methodology_id"],
        "domain_id": "tabular_ml",
        "framework": "pytorch",
        "model_strategy": strategy,
        "pretrained_justification": "Domain prior required" if strategy == "pretrained_adaptation" else "",
        "architecture_type": "custom_mlp",
        "input_specification": {"modality": "tabular", "shape": ["batch", 10]},
        "output_specification": {"shape": ["batch", 2]},
        "components": [
            {"component_id": "in", "registry_key": "input_tensor", "category": "input"},
            {"component_id": "dense1", "registry_key": "linear_dense", "category": "dense", "config": {"in_features": 10, "out_features": out_dim}},
            {"component_id": "head1", "registry_key": "classification_head", "category": "classification_head", "config": {"in_features": out_dim, "num_classes": 2}},
            {"component_id": "out", "registry_key": "output_layer", "category": "output"},
        ],
        "component_connections": [
            {"source": "in", "target": "dense1"},
            {"source": "dense1", "target": "head1"},
            {"source": "head1", "target": "out"},
        ],
        "loss_functions": ["cross_entropy"],
        "evaluation_metrics": ["f1_macro"],
        "limitations": ["Tabular continuous bias"],
    }


def test_alembic_migration_a3b9d7e42c04_generates_model_tables_ddl() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "f2a7c8d91e03:head", "--sql"],
        cwd=backend_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "CREATE TABLE model_designs" in proc.stdout
    assert "CREATE TABLE model_architecture_versions" in proc.stdout


def test_model_design_db_pretrained_constraint_and_api_lifecycle(monkeypatch: pytest.MonkeyPatch) -> None:
    session_factory = _sqlite_session_factory()
    approved_ctx = _seed_context(session_factory, owner_id="owner-1", approved=True)
    unapproved_ctx = _seed_context(session_factory, owner_id="owner-1", approved=False)
    repo = PostgresModelDesignRepository(session_factory=session_factory)

    # DB CheckConstraint rejects pretrained_adaptation without justification
    with pytest.raises(IntegrityError):
        with session_factory() as session:
            with session.begin():
                session.add(
                    ModelDesign(
                        id=uuid.uuid4(),
                        project_id=uuid.UUID(approved_ctx["project_id"]),
                        owner_id="owner-1",
                        hypothesis_id=uuid.UUID(approved_ctx["hypothesis_id"]),
                        solution_design_id=uuid.UUID(approved_ctx["solution_id"]),
                        methodology_id=uuid.UUID(approved_ctx["methodology_id"]),
                        model_name="Illegal",
                        strategy="pretrained_adaptation",
                        pretrained_justification="  ",
                        framework="pytorch",
                    )
                )

    c1 = _spec_payload(approved_ctx, name="CandCustom", strategy="custom_from_scratch", out_dim=32)
    c2 = _spec_payload(approved_ctx, name="CandHybrid", strategy="hybrid_architecture", out_dim=64)
    fake_llm = _FakeModelLLM([
        {
            "candidates": [
                {"architecture_spec": c1, "technical_rationale": "Custom blocks", "expected_limitations": ["L1"]},
                {"architecture_spec": c2, "technical_rationale": "Hybrid blocks", "expected_limitations": ["L2"]},
            ]
        }
    ])

    active_user = {"id": "owner-1"}
    app.dependency_overrides[get_current_user] = lambda: active_user
    monkeypatch.setattr(mw_routes, "_repository", lambda: repo)
    monkeypatch.setattr(mw_routes, "_service", lambda *, with_llm=False: ModelDesignService(repo, provider=fake_llm if with_llm else None))

    try:
        client = TestClient(app)

        # 1. Component explorer
        comp_res = client.get("/api/model-components")
        assert comp_res.status_code == 200
        assert len(comp_res.json()["categories"]) == 15

        # 2. Unapproved solution design blocked from generating architectures
        blocked_gen = client.post(
            f"/api/solution-designs/{unapproved_ctx['solution_id']}/model-designs/generate",
            json={"domain_id": "tabular_ml"},
        )
        assert blocked_gen.status_code == 422

        # 3. Generate candidates for approved solution design
        gen_res = client.post(
            f"/api/solution-designs/{approved_ctx['solution_id']}/model-designs/generate",
            json={"domain_id": "tabular_ml", "strategies": ["custom_from_scratch", "hybrid_architecture"]},
        )
        assert gen_res.status_code == 200
        items = gen_res.json()["items"]
        assert len(items) == 2
        d1_id, d2_id = items[0]["id"], items[1]["id"]

        # 4. List & get & compare
        assert len(client.get(f"/api/projects/{approved_ctx['project_id']}/model-designs").json()["items"]) == 2
        assert client.get(f"/api/model-designs/{d1_id}").status_code == 200
        cmp_res = client.post(f"/api/model-designs/{d1_id}/compare", json={"other_model_design_ids": [d2_id]})
        assert cmp_res.status_code == 200
        assert cmp_res.json()["candidate_count"] == 2
        assert cmp_res.json()["measured_performance_available"] is False

        # 5. PATCH creates immutable version 2 snapshot + validate
        patch_res = client.patch(
            f"/api/model-designs/{d1_id}",
            json={"architecture_spec": {"model_name": "CandCustomV2"}, "change_summary": "Renamed v2"},
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["version_number"] == 2

        versions = client.get(f"/api/model-designs/{d1_id}/versions").json()["items"]
        assert len(versions) == 2
        assert versions[1]["parent_version_id"] == versions[0]["id"]
        assert client.post(f"/api/model-designs/{d1_id}/validate").status_code == 200

        # 6. Approve d1, reject d2
        assert client.post(f"/api/model-designs/{d1_id}/approve", json={"review_notes": "Clean fit"}).json()["review_status"] == "approved"
        assert client.post(f"/api/model-designs/{d2_id}/reject", json={"review_notes": "Too heavy"}).json()["review_status"] == "rejected"

        # 7. Ownership enforcement: owner-2 cannot read/modify/approve owner-1 designs (forged X-Client-Id ignored!)
        active_user["id"] = "owner-2"
        assert client.get(f"/api/model-designs/{d1_id}", headers={"X-Client-Id": "owner-1"}).status_code == 404
        assert client.post(f"/api/model-designs/{d1_id}/approve").status_code == 404
        assert client.get(f"/api/projects/{approved_ctx['project_id']}/model-designs").status_code == 404
    finally:
        app.dependency_overrides.clear()
