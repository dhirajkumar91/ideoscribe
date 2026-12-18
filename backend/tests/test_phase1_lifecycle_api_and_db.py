"""Phase 1 tests for PostgreSQL ORM models, Alembic migrations, repository isolation, and API endpoints."""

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

# Enable compiling ResearchProject's PG UUID alongside Phase 1 models on an in-memory SQLite DB
# solely inside this test module for real SQL/FK/Constraint verification without touching existing models.
@compiles(PG_UUID, "sqlite")
def _compile_pg_uuid_sqlite(_element: Any, _compiler: Any, **_kw: Any) -> str:
    return "CHAR(36)"


@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(_element: Any, _compiler: Any, **_kw: Any) -> str:
    return "JSON"


import api.routes.research_lifecycle as lifecycle_routes
from adapters.persistence.postgres_lifecycle import PostgresLifecycleRepository
from auth.dependencies import get_current_user
from database.models.analysis_report import AnalysisReport
from database.models.research_lifecycle import (
    GapEvidence,
    GapVerificationReport,
    ResearchHypothesis,
    ResearchMethodology,
    SolutionDesign,
)
from database.models.research_workspace import ResearchProject
from main import app
from research_core.providers.llm.base import LLMProvider, LLMResponse
from research_core.schemas.lifecycle import (
    GapVerificationReportData,
    HypothesisData,
    MethodologyData,
    ProvenanceEvidenceRecord,
    SolutionDesignData,
)
from research_core.services.gap_verification import GapVerificationService


class _FakeLLMProvider(LLMProvider):
    def __init__(self, payload_by_marker: dict[str, dict[str, Any]]) -> None:
        self._payload_by_marker = payload_by_marker

    def generate(
        self,
        prompt: str | list[Any],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        response_mime_type: str | None = None,
        response_schema: Any | None = None,
    ) -> LLMResponse:
        text_prompt = str(prompt)
        for marker, payload in self._payload_by_marker.items():
            if marker in text_prompt:
                return LLMResponse(text=json.dumps(payload), model="fake-gemini", provider="fake")
        raise AssertionError(f"Unexpected LLM prompt without matching test marker: {text_prompt[:160]}")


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

    tables = [
        ResearchProject.__table__,
        AnalysisReport.__table__,
        GapVerificationReport.__table__,
        GapEvidence.__table__,
        ResearchHypothesis.__table__,
        SolutionDesign.__table__,
        ResearchMethodology.__table__,
    ]
    for tbl in tables:
        tbl.create(engine, checkfirst=True)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


def _seed_project(session_factory: Any, *, owner_id: str, external_id: str, name: str) -> str:
    with session_factory() as session:
        with session.begin():
            project = ResearchProject(
                id=uuid.uuid4(),
                owner_id=owner_id,
                external_id=external_id,
                name=name,
                description="Test project",
            )
            session.add(project)
            session.flush()
            return str(project.id)


def test_alembic_migrations_generate_phase1_ddl_from_fresh_and_phase0() -> None:
    backend_dir = Path(__file__).resolve().parents[1]

    fresh = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
        cwd=backend_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    assert fresh.returncode == 0, fresh.stderr

    incremental = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "ab72cad46c57:head", "--sql"],
        cwd=backend_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    assert incremental.returncode == 0, incremental.stderr
    for table_name in (
        "gap_verification_reports",
        "gap_evidence",
        "research_hypotheses",
        "solution_designs",
        "research_methodologies",
    ):
        assert f"CREATE TABLE {table_name}" in incremental.stdout
        assert f"CREATE TABLE {table_name}" in fresh.stdout


def test_database_relationships_cascades_and_pretrained_check_constraint() -> None:
    session_factory = _sqlite_session_factory()
    proj_id = _seed_project(session_factory, owner_id="owner-1", external_id="ext-1", name="Alpha")
    repo = PostgresLifecycleRepository(session_factory=session_factory)

    # DB constraint forbids pretrained_adaptation without non-empty justification
    with pytest.raises(IntegrityError):
        with session_factory() as session:
            with session.begin():
                hyp = ResearchHypothesis(
                    id=uuid.uuid4(),
                    project_id=uuid.UUID(proj_id),
                    owner_id="owner-1",
                    source_gap_id="gap-1",
                    title="H1",
                    problem_statement="P",
                    hypothesis_statement="H",
                    expected_outcome="O",
                    validation_criteria=["metric"],
                )
                session.add(hyp)
                session.flush()
                session.add(
                    SolutionDesign(
                        id=uuid.uuid4(),
                        project_id=uuid.UUID(proj_id),
                        owner_id="owner-1",
                        hypothesis_id=hyp.id,
                        title="Bad Pretrained",
                        model_strategy="pretrained_adaptation",
                        pretrained_justification="  ",
                        research_problem="P",
                        proposed_approach="A",
                        technical_reasoning="R",
                        limitations=["L"],
                    )
                )

    report = repo.save_verification_report(
        GapVerificationReportData(
            project_id=proj_id,
            owner_id="owner-1",
            gap_id="gap-1",
            gap_title="Gap 1",
            gap_description="Desc",
            verification_status="verified_open",
            novelty_verdict="requires_further_verification",
            summary="Summary",
            supporting_count=1,
            evidence=[
                ProvenanceEvidenceRecord(
                    source_title="Paper 1",
                    source_identifier_or_url="https://arxiv.org/abs/1",
                    evidence_type="academic_literature",
                    classification="supporting",
                    explanation="Open gap confirmed.",
                    confidence="high",
                    limitations="None",
                )
            ],
        )
    )
    hyp = repo.save_hypothesis(
        HypothesisData(
            project_id=proj_id,
            owner_id="owner-1",
            source_gap_id="gap-1",
            verification_report_id=report["id"],
            title="H1",
            problem_statement="Prob",
            hypothesis_statement="Stmt",
            expected_outcome="Out",
            validation_criteria=["F1"],
            status="approved",
        )
    )
    sol = repo.save_solution_design(
        SolutionDesignData(
            project_id=proj_id,
            owner_id="owner-1",
            hypothesis_id=hyp["id"],
            title="Custom Net",
            model_strategy="custom_from_scratch",
            research_problem="Prob",
            proposed_approach="Custom blocks",
            technical_reasoning="Strong inductive bias",
            limitations=["Compute cost"],
            status="approved",
        )
    )
    meth = repo.save_or_replace_methodology(
        MethodologyData(
            project_id=proj_id,
            owner_id="owner-1",
            solution_design_id=sol["id"],
            title="Meth v1",
            architecture_description="Encoder",
            component_descriptions=[{"name": "Block"}],
            data_preprocessing=["scale"],
            dataset_split_strategy="80/20",
            baseline_methods=["Baseline"],
            proposed_method="Custom",
            training_strategy="AdamW",
            hyperparameters={"lr": 0.001},
            evaluation_metrics=["F1"],
        )
    )
    assert meth["version"] == 1

    # Deleting the project cascades down through verification reports, evidence, hypotheses, solutions, and methodologies
    with session_factory() as session:
        with session.begin():
            project_row = session.get(ResearchProject, uuid.UUID(proj_id))
            session.delete(project_row)

    assert repo.get_latest_verification_report("owner-1", proj_id, "gap-1") is None
    assert repo.get_hypothesis("owner-1", hyp["id"]) is None
    assert repo.get_solution_design("owner-1", sol["id"]) is None
    assert repo.get_methodology("owner-1", meth["id"]) is None


def test_phase1_api_end_to_end_ownership_and_client_id_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
    session_factory = _sqlite_session_factory()
    proj_owner1 = _seed_project(session_factory, owner_id="user-owner-1", external_id="proj-1", name="Owner 1 Project")
    _proj_owner2 = _seed_project(session_factory, owner_id="user-owner-2", external_id="proj-2", name="Owner 2 Project")
    repo = PostgresLifecycleRepository(session_factory=session_factory)

    fake_llm = _FakeLLMProvider({
        "PROPOSED RESEARCH GAP:": {
            "verification_status": "verified_open",
            "summary": "Verified open with retrieved literature.",
            "already_solved_papers": [],
            "evidence": [
                {
                    "source_title": "Sparse Evidence Paper",
                    "source_identifier_or_url": "https://arxiv.org/abs/9999.0001",
                    "publication_date": "2026-01-05",
                    "evidence_type": "academic_literature",
                    "classification": "supporting",
                    "explanation": "Confirms gap remains unresolved.",
                    "confidence": "high",
                    "limitations": "Evaluated only on tabular benchmarks.",
                }
            ],
            "limitations": [],
            "novelty_verdict": "requires_further_verification",
        },
        "APPROVED SOLUTION DESIGN:": {
            "title": "Experiment Methodology v1",
            "architecture_description": "Custom state-space architecture",
            "component_descriptions": [{"name": "SSMBlock", "role": "Sequence mixing"}],
            "data_preprocessing": ["Normalize features"],
            "dataset_split_strategy": "Stratified 5-fold CV",
            "baseline_methods": ["XGBoost", "Transformer"],
            "proposed_method": "SparseSSM",
            "training_strategy": "Cosine LR schedule",
            "hyperparameters": {"lr": 0.001, "layers": 4},
            "evaluation_metrics": ["Macro-F1", "AUROC"],
            "ablation_studies": ["Disable sparse gating"],
            "reproducibility_requirements": ["Seeds 1..5"],
            "expected_computational_resources": {"gpu": "1x A10G"},
        },
    })

    active_user = {"id": "user-owner-1"}
    app.dependency_overrides[get_current_user] = lambda: active_user
    monkeypatch.setattr(lifecycle_routes, "_repository", lambda: repo)
    monkeypatch.setattr(lifecycle_routes, "_llm_provider", lambda: fake_llm)
    monkeypatch.setattr(
        lifecycle_routes,
        "_gap_verification_service",
        lambda: GapVerificationService(
            fake_llm,
            literature_search_fn=lambda _q, _n: {
                "papers": [
                    {
                        "title": "Sparse Evidence Paper",
                        "source_url": "https://arxiv.org/abs/9999.0001",
                        "published_date": "2026-01-05",
                        "abstract": "Open gap confirmed.",
                    }
                ],
                "errors": {},
            },
        ),
    )

    try:
        client = TestClient(app)

        # 1. Verify gap (forged X-Client-Id header cannot hijack another user's project!)
        res = client.post(
            f"/api/projects/{proj_owner1}/gaps/gap-abc/verify",
            headers={"X-Client-Id": "user-owner-2"},
            json={
                "gap_title": "Sparse temporal gap",
                "gap_description": "Needs sparse attention across long horizons.",
                "include_web_search": False,
            },
        )
        assert res.status_code == 200
        ver = res.json()
        assert ver["owner_id"] == "user-owner-1"
        assert len(ver["evidence"]) == 1

        # 2. Fetch latest verification report
        get_ver = client.get(f"/api/projects/{proj_owner1}/gaps/gap-abc/verification")
        assert get_ver.status_code == 200
        assert get_ver.json()["id"] == ver["id"]

        # 3. Create manual hypothesis + approve via PATCH
        hyp_res = client.post(
            f"/api/projects/{proj_owner1}/hypotheses",
            json={
                "mode": "manual",
                "source_gap_id": "gap-abc",
                "verification_report_id": ver["id"],
                "title": "SparseSSM reduces memory",
                "problem_statement": "Dense attention scales quadratically.",
                "hypothesis_statement": "Sparse SSM matches accuracy at 50% memory.",
                "expected_outcome": "Parity within 0.5 F1 at half VRAM.",
                "validation_criteria": ["Compare peak VRAM and Macro-F1"],
            },
        )
        assert hyp_res.status_code == 200
        hyp = hyp_res.json()
        assert hyp["status"] == "proposed"

        list_hyps = client.get(f"/api/projects/{proj_owner1}/hypotheses")
        assert list_hyps.status_code == 200
        assert len(list_hyps.json()["items"]) == 1

        get_hyp = client.get(f"/api/hypotheses/{hyp['id']}")
        assert get_hyp.status_code == 200

        patch_hyp = client.patch(
            f"/api/hypotheses/{hyp['id']}",
            json={"status": "approved", "review_notes": "Approved for architecture design"},
        )
        assert patch_hyp.status_code == 200
        assert patch_hyp.json()["status"] == "approved"

        # 4. Pretrained without justification rejected with 422; custom succeeds
        bad_sol = client.post(
            f"/api/hypotheses/{hyp['id']}/solution-designs",
            json={
                "mode": "manual",
                "title": "Bad Pretrained",
                "model_strategy": "pretrained_adaptation",
                "pretrained_justification": "",
                "research_problem": "Quadratic attention",
                "proposed_approach": "Fine-tune existing model",
                "technical_reasoning": "Easy",
                "limitations": ["Overfits"],
            },
        )
        assert bad_sol.status_code == 422

        sol_res = client.post(
            f"/api/hypotheses/{hyp['id']}/solution-designs",
            json={
                "mode": "manual",
                "title": "Custom SparseSSM",
                "model_strategy": "custom_from_scratch",
                "research_problem": "Quadratic attention",
                "proposed_approach": "Custom sparse block mixer",
                "technical_reasoning": "Sub-quadratic scaling",
                "limitations": ["Sensitivity to sparsity factor"],
            },
        )
        assert sol_res.status_code == 200
        sol = sol_res.json()

        list_sols = client.get(f"/api/hypotheses/{hyp['id']}/solution-designs")
        assert list_sols.status_code == 200
        assert len(list_sols.json()["items"]) == 1

        # 5. Methodology requires approved solution design (422 before approval, 200 after)
        unapproved_meth = client.post(
            f"/api/solution-designs/{sol['id']}/methodology",
            json={"mode": "generate"},
        )
        assert unapproved_meth.status_code == 422

        approve_sol = client.patch(
            f"/api/solution-designs/{sol['id']}",
            json={"status": "approved"},
        )
        assert approve_sol.status_code == 200

        meth_res = client.post(
            f"/api/solution-designs/{sol['id']}/methodology",
            json={"mode": "generate"},
        )
        assert meth_res.status_code == 200
        meth = meth_res.json()
        assert meth["version"] == 1

        get_meth = client.get(f"/api/solution-designs/{sol['id']}/methodology")
        assert get_meth.status_code == 200

        patch_meth = client.patch(
            f"/api/methodologies/{meth['id']}",
            json={
                "hyperparameters": {"lr": 0.0005, "layers": 6},
                "change_summary": "Increased depth to 6 layers",
            },
        )
        assert patch_meth.status_code == 200
        updated_meth = patch_meth.json()
        assert updated_meth["version"] == 2
        assert len(updated_meth["version_history"]) == 1

        # 6. Cross-user access rejection: user-owner-2 cannot read/modify user-owner-1 resources
        active_user["id"] = "user-owner-2"
        assert client.get(f"/api/projects/{proj_owner1}/hypotheses").status_code == 404
        assert client.get(f"/api/hypotheses/{hyp['id']}").status_code == 404
        assert client.patch(f"/api/hypotheses/{hyp['id']}", json={"status": "rejected"}).status_code == 404
        assert client.get(f"/api/solution-designs/{sol['id']}/methodology").status_code == 404
        assert client.patch(f"/api/methodologies/{meth['id']}", json={"title": "Hijacked"}).status_code == 404

        # Even passing user-owner-1 in X-Client-Id cannot bypass authenticated owner isolation!
        hijack = client.get(
            f"/api/hypotheses/{hyp['id']}",
            headers={"X-Client-Id": "user-owner-1"},
        )
        assert hijack.status_code == 404
    finally:
        app.dependency_overrides.clear()
