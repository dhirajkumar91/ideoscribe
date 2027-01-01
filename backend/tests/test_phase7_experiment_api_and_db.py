"""Phase 7 DB, API, LangGraph tool isolation, retry/cancel, and Alembic tests."""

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


@pytest.fixture(autouse=True)
def _isolated_storage_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TOPICDOC_DATASETS_DIR", str(tmp_path / "datasets"))
    monkeypatch.setenv("TOPICDOC_MODELS_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("TOPICDOC_ARTIFACTS_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("SANDBOX_EXECUTION_ENABLED", "true")


import api.routes.experiment_tracking as exp_routes
from adapters.persistence.postgres_execution import PostgresExecutionRepository
from adapters.persistence.postgres_experiment_tracking import PostgresExperimentTrackingRepository
from adapters.storage.local_stores import LocalDatasetStore, LocalExperimentArtifactStore
from auth.dependencies import get_current_user
from database.models.analysis_report import AnalysisReport
from database.models.experiment_tracking import (
    ExperimentConfigVersion,
    ExperimentLineage,
    ExperimentMetric,
    ExperimentMetricSeries,
    ExperimentReproducibilityManifest,
    ExperimentRun,
    ResearchExperiment,
)
from database.models.research_code_workspace import CodeGenerationVersion, CodeWorkspaceFile, ResearchCodeProject
from database.models.research_dataset import DatasetInspectionReport, DatasetSplit, DatasetVersion, ResearchDataset
from database.models.research_environment import ResearchEnvironment
from database.models.research_execution import (
    ExecutionArtifact,
    ExecutionEnvironmentImage,
    ExecutionEvent,
    ExecutionJob,
    ExecutionLogEntry,
    ExecutionResourceSample,
)
from database.models.research_lifecycle import (
    GapVerificationReport,
    ResearchHypothesis,
    ResearchMethodology,
    SolutionDesign,
)
from database.models.research_model_design import ModelArchitectureVersion, ModelDesign
from database.models.research_workspace import ResearchProject
from execution.code_workspace.workspace_manifest import build_workspace_manifest
from execution.jobs import ExecutionJobManager, ExecutionWorker
from execution.sandbox.base import SandboxExecutor, SandboxRunResult, SandboxSpec
from main import app
from research_core.config import PlatformSettings
from research_core.providers.llm.base import LLMProvider, LLMResponse
from research_core.services.experiment_tracking import ExperimentRegistry


class _FakeSandboxExecutor(SandboxExecutor):
    def detect_capabilities(self) -> dict[str, Any]:
        return {
            "runtime_installed": True,
            "runtime_daemon_reachable": True,
            "runtime_version": "29.0.0",
            "linux_containers_supported": True,
            "gpu_container_supported": False,
            "supported_isolation_features": ["non_root_user", "network_none"],
            "missing_requirements": [],
            "overall_available": True,
        }

    def prepare_environment(self, *, image_spec: dict[str, Any], timeout_seconds: int = 120) -> dict[str, Any]:
        return {"image_tag": image_spec["image_tag"], "image_digest": "sha256:envdigest777", "prep_log": "Built controlled env"}

    def create_sandbox(self, spec: SandboxSpec) -> str:
        return f"ctr-{spec.job_id[:8]}"

    def run_sandbox(self, *, sandbox_id: str, spec: SandboxSpec, is_cancelled=None, on_log_chunk=None, on_resource_sample=None) -> SandboxRunResult:
        if on_log_chunk:
            on_log_chunk("stdout", "Finished training epoch=10 loss=0.14")
        (spec.output_mount.host_path / "metrics.json").write_text(json.dumps({"val_acc": 0.93}), encoding="utf-8")
        return SandboxRunResult(
            sandbox_id=sandbox_id,
            exit_code=0,
            status="succeeded",
            duration_seconds=0.5,
            resource_samples=[{"recorded_at": "2026-12-16T00:00:00Z", "container_usage": {"cpu_percent": 55.0}}],
        )

    def poll_resources(self, sandbox_id: str, *, policy) -> dict[str, Any]:
        return {}

    def cancel_sandbox(self, sandbox_id: str) -> bool:
        return True

    def cleanup_sandbox(self, sandbox_id: str | None) -> None:
        return None


class _DummyLLM(LLMProvider):
    def generate(self, prompt, **kwargs) -> LLMResponse:
        return LLMResponse(text="{}", model="dummy", provider="dummy")


def _sqlite_session_factory():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)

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
        ExecutionJob.__table__,
        ExecutionEvent.__table__,
        ExecutionLogEntry.__table__,
        ExecutionArtifact.__table__,
        ExecutionResourceSample.__table__,
        ExecutionEnvironmentImage.__table__,
        ResearchExperiment.__table__,
        ExperimentConfigVersion.__table__,
        ExperimentRun.__table__,
        ExperimentMetric.__table__,
        ExperimentMetricSeries.__table__,
        ExperimentLineage.__table__,
        ExperimentReproducibilityManifest.__table__,
    ):
        tbl.create(bind=engine, checkfirst=True)
    return sessionmaker(bind=engine, expire_on_commit=False)


def _seed_project(factory, tmp_path: Path, *, owner_id: str = "user-a", hyp_status: str = "approved"):
    ds_store = LocalDatasetStore(tmp_path / "datasets")
    raw_csv = b"f1,f2,label\n0.1,0.2,0\n0.8,0.9,1\n"
    proj_id = uuid.uuid4()
    ds_id = uuid.uuid4()
    stored = ds_store.store_dataset_file(owner_id=owner_id, project_id=str(proj_id), dataset_id=str(ds_id), filename="data.csv", content=raw_csv)

    with factory() as s, s.begin():
        proj = ResearchProject(id=proj_id, external_id=f"ext-{proj_id.hex[:6]}", owner_id=owner_id, name="Phase 7 Project")
        s.add(proj)
        s.flush()

        hyp = ResearchHypothesis(id=uuid.uuid4(), project_id=proj_id, owner_id=owner_id, source_gap_id="g1", title="H1", problem_statement="p", hypothesis_statement="h", expected_outcome="o", status=hyp_status)
        env = ResearchEnvironment(id=uuid.uuid4(), owner_id=owner_id, project_id=proj_id, environment_name="PyTorch CPU", operating_system="Linux", python_executable="/usr/bin/python3", python_version="3.11.8", framework="pytorch", framework_version="2.4.1", compute_provider="local_cpu", device_type="cpu", validation_status="valid", is_active=True)
        ds = ResearchDataset(id=ds_id, project_id=proj_id, owner_id=owner_id, name="DS1", domain_id="tabular_ml", format_name="csv")
        for obj in (hyp, env, ds):
            s.add(obj)
        s.flush()

        sol = SolutionDesign(id=uuid.uuid4(), project_id=proj_id, owner_id=owner_id, hypothesis_id=hyp.id, title="S1", model_strategy="custom_from_scratch", research_problem="p", proposed_approach="a", technical_reasoning="r", status="approved")
        dver = DatasetVersion(id=uuid.uuid4(), dataset_id=ds.id, project_id=proj_id, owner_id=owner_id, version_number=1, storage_uri=stored.storage_uri, relative_path=stored.relative_path, filename=stored.filename, sha256=stored.sha256, size_bytes=stored.size_bytes, manifest={"object_id": stored.object_id}, is_locked=True)
        for obj in (sol, dver):
            s.add(obj)
        s.flush()

        meth = ResearchMethodology(id=uuid.uuid4(), project_id=proj_id, owner_id=owner_id, solution_design_id=sol.id, title="M1", version=2, architecture_description="arch", dataset_split_strategy="stratified", proposed_method="mlp", training_strategy="adamw")
        split = DatasetSplit(id=uuid.uuid4(), dataset_id=ds.id, version_id=dver.id, project_id=proj_id, owner_id=owner_id, name="split-v1", strategy="stratified", random_seed=42, split_ratios={"train": 0.8, "test": 0.2}, split_assignments={"train": [0], "test": [1]}, leakage_check_passed=True, status="approved")
        for obj in (meth, split):
            s.add(obj)
        s.flush()

        design = ModelDesign(id=uuid.uuid4(), project_id=proj_id, owner_id=owner_id, hypothesis_id=hyp.id, solution_design_id=sol.id, methodology_id=meth.id, dataset_version_id=dver.id, model_name="CustomNet", framework="pytorch", strategy="custom_from_scratch", architecture_spec={}, review_status="approved")
        s.add(design)
        s.flush()

        arch_ver = ModelArchitectureVersion(id=uuid.uuid4(), model_design_id=design.id, project_id=proj_id, owner_id=owner_id, version_number=1, strategy="custom_from_scratch", framework="pytorch", architecture_spec={}, review_status="approved", is_locked=True)
        s.add(arch_ver)
        s.flush()

        cp_id = uuid.uuid4()
        files_map = {"src/training/trainer.py": "print('run')\n", "requirements.txt": "numpy==1.26.4\n"}
        manifest = build_workspace_manifest(code_project_id=str(cp_id), version_number=1, parent_version_number=None, owner_id=owner_id, project_id=str(proj_id), files_map=files_map, change_summary="v1")
        cp = ResearchCodeProject(id=cp_id, project_id=proj_id, owner_id=owner_id, model_design_id=design.id, architecture_version_id=arch_ver.id, dataset_version_id=dver.id, methodology_id=meth.id, name="CodeP", framework="pytorch", storage_uri=f"local://code/{owner_id}/{proj_id}/{cp_id}", current_version_number=1, validation_status="valid", validation_report={"valid": True, "errors": []}, review_status="approved")
        s.add(cp)
        s.flush()

        cver = CodeGenerationVersion(id=uuid.uuid4(), code_project_id=cp.id, project_id=proj_id, owner_id=owner_id, version_number=1, status="approved", is_approved=True, manifest=manifest, files_snapshot=files_map, validation_report={"valid": True, "errors": []}, change_summary="Approved")
        s.add(cver)

    return {
        "project_id": str(proj_id),
        "hypothesis_id": str(hyp.id),
        "solution_design_id": str(sol.id),
        "methodology_id": str(meth.id),
        "model_design_id": str(design.id),
        "architecture_version_id": str(arch_ver.id),
        "code_project_id": str(cp.id),
        "code_generation_version_id": str(cver.id),
        "dataset_version_id": str(dver.id),
        "dataset_split_id": str(split.id),
        "environment_id": str(env.id),
        "dataset_store": ds_store,
        "artifact_store": LocalExperimentArtifactStore(tmp_path / "artifacts"),
    }


def _config_payload(seeded: dict[str, Any], **overrides) -> dict[str, Any]:
    cfg = {
        "hypothesis_id": seeded["hypothesis_id"],
        "solution_design_id": seeded["solution_design_id"],
        "methodology_id": seeded["methodology_id"],
        "model_design_id": seeded["model_design_id"],
        "architecture_version_id": seeded["architecture_version_id"],
        "code_project_id": seeded["code_project_id"],
        "code_generation_version_id": seeded["code_generation_version_id"],
        "dataset_version_id": seeded["dataset_version_id"],
        "dataset_split_id": seeded["dataset_split_id"],
        "environment_id": seeded["environment_id"],
        "framework": "pytorch",
        "learning_rate": 0.001,
        "batch_size": 32,
        "epoch_count": 10,
        "random_seed": 42,
        "selected_metrics": ["val_acc"],
    }
    cfg.update(overrides)
    return cfg


def test_phase7_full_api_workflow_ownership_and_reproducibility(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    factory = _sqlite_session_factory()
    exp_repo = PostgresExperimentTrackingRepository(session_factory=factory)
    exec_repo = PostgresExecutionRepository(session_factory=factory)
    fake_exec = _FakeSandboxExecutor()
    settings = PlatformSettings.from_env()

    seeded = _seed_project(factory, tmp_path / "p1", owner_id="user-a")
    other_seeded = _seed_project(factory, tmp_path / "p2", owner_id="user-a")

    current_user = {"id": "user-a", "role": "researcher"}
    app.dependency_overrides[get_current_user] = lambda: current_user
    monkeypatch.setattr(
        exp_routes,
        "_registry",
        lambda: ExperimentRegistry(
            exp_repo,
            execution_manager=ExecutionJobManager(repository=exec_repo, executor=fake_exec, settings=settings),
        ),
    )

    try:
        client = TestClient(app)

        # Cross-project hypothesis rejected at experiment creation (422)
        bad_cross = client.post(
            f"/api/projects/{seeded['project_id']}/experiments",
            json={
                "name": "CrossProj",
                "research_objective": "Test isolation",
                "configuration": _config_payload(seeded, hypothesis_id=other_seeded["hypothesis_id"]),
            },
        )
        assert bad_cross.status_code == 422

        # Unapproved hypothesis rejected (422)
        unapproved = _seed_project(factory, tmp_path / "p3", owner_id="user-a", hyp_status="proposed")
        bad_unapproved = client.post(
            f"/api/projects/{unapproved['project_id']}/experiments",
            json={
                "name": "UnapprovedExp",
                "research_objective": "Should fail",
                "configuration": _config_payload(unapproved),
            },
        )
        assert bad_unapproved.status_code == 422

        # Create baseline & derived experiment cleanly
        exp1_resp = client.post(
            f"/api/projects/{seeded['project_id']}/experiments",
            json={
                "name": "Baseline CustomNet",
                "description": "Initial baseline run",
                "research_objective": "Evaluate CustomNet baseline on tabular split",
                "configuration": _config_payload(seeded),
            },
        )
        assert exp1_resp.status_code == 200, exp1_resp.text
        exp1 = exp1_resp.json()
        exp1_id = exp1["id"]
        cfg1_id = exp1["current_config_version_id"]

        # Create immutable config v2 and diff against v1
        cfg2_resp = client.post(
            f"/api/experiments/{exp1_id}/configurations",
            json={
                "parent_version_id": cfg1_id,
                "change_summary": "Lower learning rate to 0.0005",
                "configuration": _config_payload(seeded, learning_rate=0.0005),
            },
        )
        assert cfg2_resp.status_code == 200
        cfg2_id = cfg2_resp.json()["id"]
        assert cfg2_resp.json()["version_number"] == 2

        diff_resp = client.get(f"/api/experiments/{exp1_id}/configurations/{cfg2_id}/diff")
        assert diff_resp.status_code == 200
        assert any(c["field"] == "learning_rate" for c in diff_resp.json()["changes"])

        # Run submission without explicit approval rejected (422)
        unapproved_run = client.post(
            f"/api/experiments/{exp1_id}/runs",
            json={"config_version_id": cfg2_id, "approved_for_execution": False},
        )
        assert unapproved_run.status_code == 422

        # Submit approved run -> creates 1st ExecutionJob and ExperimentRun
        run1_resp = client.post(
            f"/api/experiments/{exp1_id}/runs",
            json={"config_version_id": cfg2_id, "approved_for_execution": True, "notes": "Run 1"},
        )
        assert run1_resp.status_code == 200, run1_resp.text
        run1 = run1_resp.json()
        assert run1["status"] == "queued"

        # Ownership enforcement (user-b with forged X-Client-Id cannot view/cancel/log/compare user-a data)
        current_user["id"] = "user-b"
        assert client.get(f"/api/experiments/{exp1_id}", headers={"X-Client-Id": "user-a"}).status_code == 404
        assert client.get(f"/api/experiment-runs/{run1['id']}", headers={"X-Client-Id": "user-a"}).status_code == 404
        assert client.post(f"/api/experiment-runs/{run1['id']}/cancel", headers={"X-Client-Id": "user-a"}).status_code == 404

        # Worker executes run1 asynchronously -> status synchronizes on fetch
        current_user["id"] = "user-a"
        worker = ExecutionWorker(
            repository=exec_repo,
            executor=fake_exec,
            settings=settings,
            dataset_store=seeded["dataset_store"],
            artifact_store=seeded["artifact_store"],
        )
        worker.run_once()

        synced = client.get(f"/api/experiment-runs/{run1['id']}").json()
        assert synced["status"] == "succeeded"

        # Artifacts synced without binary storage in PostgreSQL
        arts = client.get(f"/api/experiment-runs/{run1['id']}/artifacts").json()
        assert len(arts["artifacts"]) == 1
        art_id = arts["artifacts"][0]["id"]
        assert arts["artifacts"][0]["relative_path"] == "metrics.json"

        # Record validated metric with artifact provenance & time series
        m_resp = client.post(
            f"/api/experiment-runs/{run1['id']}/metrics",
            json={
                "metric_name": "val_acc",
                "metric_value": 0.93,
                "dataset_split": "validation",
                "evaluation_phase": "validation",
                "source_type": "execution_generated",
                "verification_status": "validated",
                "source_artifact_id": art_id,
                "series_points": [{"epoch": 1, "value": 0.72}, {"epoch": 10, "value": 0.93}],
            },
        )
        assert m_resp.status_code == 200, m_resp.text
        assert len(m_resp.json()["series"]) == 2

        # Reproducibility manifest + verification
        repro = client.get(f"/api/experiment-runs/{run1['id']}/reproducibility").json()
        assert repro["guarantees_bit_for_bit_determinism"] is False
        assert repro["dimensions"]["environment_reproducibility"] == "captured_with_digest"
        ver = client.post(f"/api/experiment-runs/{run1['id']}/verify-reproducibility").json()
        assert ver["verified"] is True

        # Cancel & retry creates a brand-new job and new run, preserving history
        run2_id = client.post(
            f"/api/experiments/{exp1_id}/runs",
            json={"config_version_id": cfg1_id, "approved_for_execution": True},
        ).json()["id"]
        c2 = client.post(f"/api/experiment-runs/{run2_id}/cancel", json={"reason": "Stop"}).json()
        assert c2["status"] == "cancelled"
        run3 = client.post(f"/api/experiment-runs/{run2_id}/retry", json={}).json()
        assert run3["retried_from_run_id"] == run2_id
        assert run3["execution_job_id"] != c2["execution_job_id"]
        assert run3["run_number"] == 3

        # Lineage + Comparison between exp1 and a derived ablation exp2
        exp2_id = client.post(
            f"/api/projects/{seeded['project_id']}/experiments",
            json={
                "name": "Ablation Dropout 0.4",
                "research_objective": "Ablate dropout",
                "configuration": _config_payload(seeded, hyperparameters={"dropout": 0.4}),
            },
        ).json()["id"]
        lin = client.post(
            f"/api/experiments/{exp2_id}/lineage",
            json={"parent_experiment_id": exp1_id, "relationship_type": "ablation", "rationale": "Higher regularization"},
        )
        assert lin.status_code == 200

        cmp_resp = client.post(
            "/api/experiments/compare",
            json={"experiment_ids": [exp1_id, exp2_id]},
        )
        assert cmp_resp.status_code == 200
        assert cmp_resp.json()["target_count"] == 2

        # Patch & Archive
        assert client.patch(f"/api/experiments/{exp2_id}", json={"description": "Updated desc"}).json()["description"] == "Updated desc"
        assert client.post(f"/api/experiments/{exp2_id}/archive").json()["status"] == "archived"
    finally:
        app.dependency_overrides.clear()


def test_phase7_langgraph_tools_and_general_scope_isolation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import api.services.research_agent as ra

    class _ChatRepoStub:
        def list_paper_records(self, _pid):
            return []

    monkeypatch.setattr(ra, "PostgresResearchChatRepository", lambda: _ChatRepoStub())
    monkeypatch.setattr(ra, "_services", lambda: (None, type("S", (), {"provider": _DummyLLM()})(), None, None, None))

    seen_tools: dict[str, set[str]] = {}
    orig_create = __import__("research_core.agents.graph", fromlist=["create_research_agent"]).create_research_agent

    def _capture(label: str):
        def _wrapper(provider, registry, **kw):
            seen_tools[label] = {t.name for t in registry._tools.values()}
            return orig_create(provider, registry, **kw)
        return _wrapper

    monkeypatch.setattr("research_core.agents.graph.create_research_agent", _capture("general"))
    ra.build_general_agent(web_search_enabled=True)

    monkeypatch.setattr("research_core.agents.graph.create_research_agent", _capture("project"))
    ra.build_project_agent(
        owner_id="user-a",
        project={"id": str(uuid.uuid4()), "external_id": "ext-1", "name": "P1"},
        scope="project",
        selected_paper_ids=[],
    )

    exp_tools = {
        "create_experiment",
        "get_experiment",
        "list_experiments",
        "create_experiment_configuration",
        "submit_experiment_run",
        "get_experiment_run_status",
        "get_experiment_metrics",
        "get_experiment_reproducibility",
        "compare_experiments",
    }
    assert seen_tools["general"].isdisjoint(exp_tools)
    assert exp_tools.issubset(seen_tools["project"])


def test_phase7_alembic_heads_and_sql() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    heads = subprocess.run([sys.executable, "-m", "alembic", "heads"], cwd=str(backend_dir), capture_output=True, text=True, check=True)
    lines = [ln.strip() for ln in heads.stdout.splitlines() if ln.strip()]
    assert len(lines) == 1
    history = subprocess.run([sys.executable, "-m", "alembic", "history"], cwd=str(backend_dir), capture_output=True, text=True, check=True)
    assert "d4e8b1f29a07" in history.stdout

    sql = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head", "--sql"], cwd=str(backend_dir), capture_output=True, text=True, check=True)
    for table in (
        "research_experiments",
        "experiment_config_versions",
        "experiment_runs",
        "experiment_metrics",
        "experiment_metric_series",
        "experiment_lineage",
        "experiment_reproducibility_manifests",
    ):
        assert f"CREATE TABLE {table}" in sql.stdout
