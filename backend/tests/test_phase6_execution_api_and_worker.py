"""Phase 6 tests for 17-point eligibility, durable queue/worker, API endpoints, ownership, LangGraph, and Alembic."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest


@pytest.fixture(autouse=True)
def _isolated_storage_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TOPICDOC_DATASETS_DIR", str(tmp_path / "datasets"))
    monkeypatch.setenv("TOPICDOC_MODELS_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("TOPICDOC_ARTIFACTS_DIR", str(tmp_path / "artifacts"))
    monkeypatch.setenv("SANDBOX_EXECUTION_ENABLED", "true")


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


import api.routes.execution as exec_routes
from adapters.persistence.postgres_execution import PostgresExecutionRepository
from adapters.storage.local_stores import LocalDatasetStore, LocalExperimentArtifactStore
from auth.dependencies import get_current_user
from database.models.analysis_report import AnalysisReport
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
from execution.jobs import ExecutionJobManager, ExecutionJobQueue, ExecutionWorker
from execution.sandbox.base import SandboxExecutor, SandboxRunResult, SandboxSpec
from main import app
from research_core.agents import create_execution_workspace_graph
from research_core.config import PlatformSettings
from research_core.exceptions import ResearchInputValidationError
from research_core.providers.llm.base import LLMProvider, LLMResponse


class _FakeSandboxExecutor(SandboxExecutor):
    def __init__(self, *, gpu_capable: bool = False, overall_available: bool = True, fail_exit: int | None = None) -> None:
        self.gpu_capable = gpu_capable
        self.overall_available = overall_available
        self.fail_exit = fail_exit
        self.cleaned: list[str | None] = []
        self.cancelled: list[str] = []

    def detect_capabilities(self) -> dict[str, Any]:
        return {
            "runtime_installed": self.overall_available,
            "runtime_daemon_reachable": self.overall_available,
            "runtime_version": "29.0.0" if self.overall_available else None,
            "linux_containers_supported": self.overall_available,
            "gpu_container_supported": self.gpu_capable,
            "supported_isolation_features": ["non_root_user", "no_network", "read_only_root_fs"],
            "missing_requirements": [] if self.overall_available else ["Docker daemon unreachable"],
            "overall_available": self.overall_available,
        }

    def prepare_environment(self, *, image_spec: dict[str, Any], timeout_seconds: int = 120) -> dict[str, Any]:
        return {
            "image_tag": image_spec["image_tag"],
            "image_digest": "sha256:fakeimgdigest",
            "prep_log": f"Built controlled image {image_spec['image_tag']}",
        }

    def create_sandbox(self, spec: SandboxSpec) -> str:
        return f"fake-ctr-{spec.job_id[:8]}"

    def run_sandbox(self, *, sandbox_id: str, spec: SandboxSpec, is_cancelled=None, on_log_chunk=None, on_resource_sample=None) -> SandboxRunResult:
        assert spec.security_policy.mount_docker_sock is False
        assert spec.security_policy.dataset_mount_read_only is True
        assert spec.code_mount.read_only is True
        if on_log_chunk:
            on_log_chunk("stdout", "Epoch 1/1 loss=0.25 api_key=SECRET12345")
        if is_cancelled and is_cancelled():
            return SandboxRunResult(
                sandbox_id=sandbox_id,
                exit_code=137,
                status="cancelled",
                failure_category="user_cancelled",
                error_summary="Cancelled by user",
                duration_seconds=0.2,
            )
        if self.fail_exit is not None:
            return SandboxRunResult(
                sandbox_id=sandbox_id,
                exit_code=self.fail_exit,
                status="failed",
                failure_category="process_failed",
                error_summary=f"Exited {self.fail_exit}",
                duration_seconds=0.3,
            )
        (spec.output_mount.host_path / "metrics.json").write_text(json.dumps({"val_acc": 0.91}), encoding="utf-8")
        sample = {"recorded_at": "2026-01-01T00:00:00Z", "container_usage": {"cpu_percent": 40.0}}
        if on_resource_sample:
            on_resource_sample(sample)
        return SandboxRunResult(
            sandbox_id=sandbox_id,
            exit_code=0,
            status="succeeded",
            duration_seconds=0.4,
            resource_samples=[sample],
        )

    def poll_resources(self, sandbox_id: str, *, policy) -> dict[str, Any]:
        return {}

    def cancel_sandbox(self, sandbox_id: str) -> bool:
        self.cancelled.append(sandbox_id)
        return True

    def cleanup_sandbox(self, sandbox_id: str | None) -> None:
        self.cleaned.append(sandbox_id)


class _DummyLLM(LLMProvider):
    def generate(self, prompt, **kwargs) -> LLMResponse:
        return LLMResponse(text="{}", model="dummy", provider="dummy")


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
        ExecutionJob.__table__,
        ExecutionEvent.__table__,
        ExecutionLogEntry.__table__,
        ExecutionArtifact.__table__,
        ExecutionResourceSample.__table__,
        ExecutionEnvironmentImage.__table__,
    ):
        tbl.create(bind=engine, checkfirst=True)
    return sessionmaker(bind=engine, expire_on_commit=False)


def _seed_full_stack(factory, tmp_path: Path, *, owner_id: str = "user-a", env_framework: str = "pytorch"):
    ds_store = LocalDatasetStore(tmp_path / "datasets")
    raw_csv = b"x1,x2,y\n0.1,0.2,0\n0.9,0.8,1\n"
    proj_id = uuid.uuid4()
    ds_id = uuid.uuid4()
    stored_ds = ds_store.store_dataset_file(
        owner_id=owner_id,
        project_id=str(proj_id),
        dataset_id=str(ds_id),
        filename="train.csv",
        content=raw_csv,
    )

    with factory() as s, s.begin():
        proj = ResearchProject(id=proj_id, external_id=f"ext-{proj_id.hex[:6]}", owner_id=owner_id, name="Exec Test Project")
        hyp = ResearchHypothesis(id=uuid.uuid4(), project_id=proj_id, owner_id=owner_id, source_gap_id="g1", title="H1", problem_statement="p", hypothesis_statement="h", expected_outcome="o")
        sol = SolutionDesign(id=uuid.uuid4(), project_id=proj_id, owner_id=owner_id, hypothesis_id=hyp.id, title="S1", model_strategy="custom_from_scratch", research_problem="p", proposed_approach="a", technical_reasoning="r")
        meth = ResearchMethodology(id=uuid.uuid4(), project_id=proj_id, owner_id=owner_id, solution_design_id=sol.id, title="M1", architecture_description="arch", dataset_split_strategy="stratified", proposed_method="mlp", training_strategy="adam")
        env = ResearchEnvironment(
            id=uuid.uuid4(),
            owner_id=owner_id,
            project_id=proj_id,
            environment_name="PyTorch CPU",
            operating_system="Linux",
            python_executable="/usr/bin/python3",
            python_version="3.11.8",
            framework=env_framework,
            framework_version="2.4.1",
            compute_provider="local_cpu",
            device_type="cpu",
            validation_status="valid",
            is_active=True,
        )
        ds = ResearchDataset(id=ds_id, project_id=proj_id, owner_id=owner_id, name="DS1", domain_id="tabular_ml", format_name="csv")
        dver = DatasetVersion(
            id=uuid.uuid4(),
            dataset_id=ds.id,
            project_id=proj_id,
            owner_id=owner_id,
            version_number=1,
            storage_uri=stored_ds.storage_uri,
            relative_path=stored_ds.relative_path,
            filename=stored_ds.filename,
            sha256=stored_ds.sha256,
            size_bytes=stored_ds.size_bytes,
            manifest={"object_id": stored_ds.object_id},
            is_locked=True,
        )
        split = DatasetSplit(id=uuid.uuid4(), dataset_id=ds.id, version_id=dver.id, project_id=proj_id, owner_id=owner_id, name="split-v1", strategy="random", random_seed=42, split_ratios={"train": 0.8, "test": 0.2}, split_assignments={"train": [0], "test": [1]}, leakage_check_passed=True, status="approved")
        design = ModelDesign(id=uuid.uuid4(), project_id=proj_id, owner_id=owner_id, hypothesis_id=hyp.id, solution_design_id=sol.id, methodology_id=meth.id, dataset_version_id=dver.id, model_name="CustomMLP", framework="pytorch", strategy="custom_from_scratch", architecture_spec={}, review_status="approved")
        arch_ver = ModelArchitectureVersion(id=uuid.uuid4(), model_design_id=design.id, project_id=proj_id, owner_id=owner_id, version_number=1, strategy="custom_from_scratch", framework="pytorch", architecture_spec={}, review_status="approved", is_locked=True)

        files_map = {
            "src/training/trainer.py": "print('training')\n",
            "requirements.txt": "numpy==1.26.4\n",
        }
        cp_id = uuid.uuid4()
        manifest = build_workspace_manifest(
            code_project_id=str(cp_id),
            version_number=1,
            parent_version_number=None,
            owner_id=owner_id,
            project_id=str(proj_id),
            files_map=files_map,
            change_summary="Initial approved code",
        )
        cp = ResearchCodeProject(
            id=cp_id,
            project_id=proj_id,
            owner_id=owner_id,
            model_design_id=design.id,
            architecture_version_id=arch_ver.id,
            dataset_version_id=dver.id,
            methodology_id=meth.id,
            name="CustomMLP Code",
            framework="pytorch",
            storage_uri=f"local://code/{owner_id}/{proj_id}/{cp_id}",
            current_version_number=1,
            validation_status="valid",
            validation_report={"valid": True, "errors": []},
            review_status="approved",
        )
        cver = CodeGenerationVersion(
            id=uuid.uuid4(),
            code_project_id=cp.id,
            project_id=proj_id,
            owner_id=owner_id,
            version_number=1,
            status="approved",
            is_approved=True,
            manifest=manifest,
            files_snapshot=files_map,
            validation_report={"valid": True, "errors": []},
            change_summary="Approved release",
        )
        s.add(proj)
        s.flush()
        for layer1 in (hyp, env, ds):
            s.add(layer1)
        s.flush()
        for layer2 in (sol, dver):
            s.add(layer2)
        s.flush()
        for layer3 in (meth, split):
            s.add(layer3)
        s.flush()
        s.add(design)
        s.flush()
        s.add(arch_ver)
        s.flush()
        s.add(cp)
        s.flush()
        s.add(cver)

    return {
        "project_id": str(proj_id),
        "code_project_id": str(cp_id),
        "code_version_id": str(cver.id),
        "arch_version_id": str(arch_ver.id),
        "dataset_version_id": str(dver.id),
        "dataset_split_id": str(split.id),
        "methodology_id": str(meth.id),
        "environment_id": str(env.id),
        "model_design_id": str(design.id),
        "dataset_store": ds_store,
        "artifact_store": LocalExperimentArtifactStore(tmp_path / "artifacts"),
    }


# ---- 16C & 16E: API, 17-Point Eligibility, Ownership & Retry ----


def test_execution_eligibility_and_api_end_to_end(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("TOPICDOC_STORAGE_ROOT", str(tmp_path / "platform"))
    factory = _sqlite_session_factory()
    repo = PostgresExecutionRepository(session_factory=factory)
    seeded = _seed_full_stack(factory, tmp_path, owner_id="user-a")
    fake_exec = _FakeSandboxExecutor(gpu_capable=False, overall_available=True)

    current_user = {"id": "user-a", "role": "researcher"}
    app.dependency_overrides[get_current_user] = lambda: current_user
    monkeypatch.setattr(exec_routes, "_repository", lambda: repo)
    monkeypatch.setattr(
        exec_routes,
        "_manager",
        lambda: ExecutionJobManager(repository=repo, executor=fake_exec, settings=PlatformSettings.from_env()),
    )

    try:
        client = TestClient(app)

        # Capabilities & resources endpoints
        caps_resp = client.get("/api/execution-capabilities")
        assert caps_resp.status_code == 200
        assert caps_resp.json()["overall_available"] is True

        res_resp = client.get("/api/execution-resources")
        assert res_resp.status_code == 200
        assert "host" in res_resp.json()

        valid_payload = {
            "environment_id": seeded["environment_id"],
            "dataset_split_id": seeded["dataset_split_id"],
            "entry_point": "src/training/trainer.py",
        }

        # Submit happy path -> queued
        sub = client.post(f"/api/code-projects/{seeded['code_project_id']}/executions", json=valid_payload)
        assert sub.status_code == 200, sub.text
        job_id = sub.json()["id"]
        assert sub.json()["status"] == "queued"

        # GPU requested without confirmation -> 422
        r_no_confirm = client.post(
            f"/api/code-projects/{seeded['code_project_id']}/executions",
            json={**valid_payload, "gpu_requested": True, "gpu_confirmed": False},
        )
        assert r_no_confirm.status_code == 422

        # GPU requested + confirmed on CPU-only host -> 503 (refuses silent CPU fallback!)
        r_no_gpu = client.post(
            f"/api/code-projects/{seeded['code_project_id']}/executions",
            json={**valid_payload, "gpu_requested": True, "gpu_confirmed": True},
        )
        assert r_no_gpu.status_code == 503

        # Unapproved repair proposal version -> 422
        with factory() as s, s.begin():
            prop_ver = CodeGenerationVersion(
                code_project_id=uuid.UUID(seeded["code_project_id"]),
                project_id=uuid.UUID(seeded["project_id"]),
                owner_id="user-a",
                version_number=2,
                status="proposed",
                is_approved=False,
                manifest=build_workspace_manifest(
                    code_project_id=seeded["code_project_id"],
                    version_number=2,
                    parent_version_number=1,
                    owner_id="user-a",
                    project_id=seeded["project_id"],
                    files_map={"src/training/trainer.py": "print(2)\n"},
                ),
                files_snapshot={"src/training/trainer.py": "print(2)\n"},
                validation_report={"valid": True, "errors": []},
            )
            s.add(prop_ver)
            s.flush()
            prop_id = str(prop_ver.id)

        r_prop = client.post(
            f"/api/code-projects/{seeded['code_project_id']}/executions",
            json={**valid_payload, "code_generation_version_id": prop_id},
        )
        assert r_prop.status_code == 422

        # Ownership enforcement (X-Client-Id spoofing ignored)
        current_user["id"] = "user-b"
        assert client.get(f"/api/executions/{job_id}", headers={"X-Client-Id": "user-a"}).status_code == 404
        assert client.post(f"/api/executions/{job_id}/cancel", headers={"X-Client-Id": "user-a"}).status_code == 404
        assert client.get(f"/api/executions/{job_id}/logs", headers={"X-Client-Id": "user-a"}).status_code == 404
        assert client.get(f"/api/executions/{job_id}/artifacts", headers={"X-Client-Id": "user-a"}).status_code == 404
        assert client.post(f"/api/executions/{job_id}/retry", headers={"X-Client-Id": "user-a"}).status_code == 404

        # Worker executes job_id asynchronously
        current_user["id"] = "user-a"
        worker = ExecutionWorker(
            repository=repo,
            executor=fake_exec,
            settings=PlatformSettings.from_env(),
            dataset_store=seeded["dataset_store"],
            artifact_store=seeded["artifact_store"],
        )
        finished = worker.run_once()
        assert finished is not None
        assert finished["id"] == job_id
        assert finished["status"] == "succeeded", f"{finished.get('failure_category')}: {finished.get('error_summary')}"
        assert len(fake_exec.cleaned) == 1

        # Logs, events, artifacts APIs
        logs_resp = client.get(f"/api/executions/{job_id}/logs")
        assert logs_resp.status_code == 200
        joined_logs = "\n".join(e["content"] for e in logs_resp.json()["entries"])
        assert "SECRET12345" not in joined_logs

        events_resp = client.get(f"/api/executions/{job_id}/events")
        assert events_resp.status_code == 200
        assert [e["to_status"] for e in events_resp.json()["events"]] == ["queued", "preparing", "running", "succeeded"]

        arts_resp = client.get(f"/api/executions/{job_id}/artifacts")
        assert arts_resp.status_code == 200
        assert arts_resp.json()["artifacts"][0]["relative_path"] == "metrics.json"
        assert len(arts_resp.json()["resource_samples"]) == 1

        # Cancel queued job + retry cancelled job
        sub2 = client.post(f"/api/code-projects/{seeded['code_project_id']}/executions", json=valid_payload)
        job2_id = sub2.json()["id"]
        c2 = client.post(f"/api/executions/{job2_id}/cancel", json={"reason": "Stop run"})
        assert c2.status_code == 200
        assert c2.json()["status"] == "cancelled"

        retry_resp = client.post(f"/api/executions/{job2_id}/retry", json={})
        assert retry_resp.status_code == 200
        assert retry_resp.json()["retried_from_job_id"] == job2_id
        assert retry_resp.json()["status"] == "queued"

        listed = client.get(f"/api/projects/{seeded['project_id']}/executions")
        assert listed.status_code == 200
        assert len(listed.json()["executions"]) >= 3
    finally:
        app.dependency_overrides.clear()


def test_eligibility_rejects_tampered_manifest_unapproved_code_wrong_env_and_missing_runtime(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("TOPICDOC_STORAGE_ROOT", str(tmp_path / "platform"))
    factory = _sqlite_session_factory()
    repo = PostgresExecutionRepository(session_factory=factory)
    seeded = _seed_full_stack(factory, tmp_path, owner_id="user-a", env_framework="tensorflow")
    fake_exec = _FakeSandboxExecutor(overall_available=True)
    mgr = ExecutionJobManager(repository=repo, executor=fake_exec, settings=PlatformSettings.from_env())

    from research_core.schemas.execution import ExecutionRequestConfig
    from execution.jobs import ExecutionEligibilityError
    from execution.sandbox import SandboxRuntimeUnavailableError

    req = ExecutionRequestConfig(
        environment_id=seeded["environment_id"],
        dataset_split_id=seeded["dataset_split_id"],
        entry_point="src/training/trainer.py",
    )

    # Mismatched framework (pytorch vs tensorflow)
    with pytest.raises(ExecutionEligibilityError, match="incompatible"):
        mgr.submit_job(owner_id="user-a", code_project_id=seeded["code_project_id"], request=req)

    # Fix environment framework, then tamper with code snapshot
    with factory() as s, s.begin():
        env = s.get(ResearchEnvironment, uuid.UUID(seeded["environment_id"]))
        env.framework = "pytorch"
        cver = s.get(CodeGenerationVersion, uuid.UUID(seeded["code_version_id"]))
        cver.files_snapshot = {"src/training/trainer.py": "print('tampered!')\n", "requirements.txt": "numpy==1.26.4\n"}

    with pytest.raises(ExecutionEligibilityError, match="Checksum mismatch"):
        mgr.submit_job(owner_id="user-a", code_project_id=seeded["code_project_id"], request=req)

    # Unapproved code project
    with factory() as s, s.begin():
        cp = s.get(ResearchCodeProject, uuid.UUID(seeded["code_project_id"]))
        cp.review_status = "pending_review"
    with pytest.raises(ExecutionEligibilityError, match="approved"):
        mgr.submit_job(owner_id="user-a", code_project_id=seeded["code_project_id"], request=req)

    # Runtime unavailable rejects without fallback
    seeded_ok = _seed_full_stack(factory, tmp_path / "run2", owner_id="user-a")
    mgr_down = ExecutionJobManager(
        repository=repo,
        executor=_FakeSandboxExecutor(overall_available=False),
        settings=PlatformSettings.from_env(),
    )
    with pytest.raises(SandboxRuntimeUnavailableError, match="unreachable"):
        mgr_down.submit_job(
            owner_id="user-a",
            code_project_id=seeded_ok["code_project_id"],
            request=ExecutionRequestConfig(
                environment_id=seeded_ok["environment_id"],
                dataset_split_id=seeded_ok["dataset_split_id"],
            ),
        )


# ---- 16D: Queue Exclusivity, State Machine & Stale Worker Recovery ----


def test_queue_exclusive_claim_invalid_transition_and_stale_recovery(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("TOPICDOC_STORAGE_ROOT", str(tmp_path / "platform"))
    factory = _sqlite_session_factory()
    repo = PostgresExecutionRepository(session_factory=factory)
    queue = ExecutionJobQueue(repo)
    seeded = _seed_full_stack(factory, tmp_path, owner_id="user-a")
    mgr = ExecutionJobManager(repository=repo, executor=_FakeSandboxExecutor(), settings=PlatformSettings.from_env())

    from research_core.schemas.execution import ExecutionRequestConfig

    job = mgr.submit_job(
        owner_id="user-a",
        code_project_id=seeded["code_project_id"],
        request=ExecutionRequestConfig(
            environment_id=seeded["environment_id"],
            dataset_split_id=seeded["dataset_split_id"],
        ),
    )
    c1 = queue.claim_next("worker-1")
    c2 = queue.claim_next("worker-2")
    assert c1 is not None and c1["id"] == job["id"] and c1["status"] == "preparing"
    assert c2 is None

    # Invalid direct jump: preparing -> succeeded rejected
    with pytest.raises(ResearchInputValidationError, match="Invalid execution state transition"):
        queue.transition(job["id"], to_status="succeeded")

    # Simulate stale worker crash
    with factory() as s, s.begin():
        row = s.get(ExecutionJob, uuid.UUID(job["id"]))
        row.status = "running"
        row.heartbeat_at = datetime.now(timezone.utc) - timedelta(seconds=600)

    recovered = queue.recover_stale(stale_after_seconds=120)
    assert job["id"] in recovered
    after = repo.get_job("user-a", job["id"])
    assert after is not None and after["status"] == "worker_interrupted"


# ---- 16F: LangGraph Execution Approval Gate & Agent Scope Isolation ----


def test_langgraph_execution_approval_gate_and_scope_isolation(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("TOPICDOC_STORAGE_ROOT", str(tmp_path / "platform"))
    factory = _sqlite_session_factory()
    repo = PostgresExecutionRepository(session_factory=factory)
    seeded = _seed_full_stack(factory, tmp_path, owner_id="user-a")
    mgr = ExecutionJobManager(repository=repo, executor=_FakeSandboxExecutor(), settings=PlatformSettings.from_env())
    graph = create_execution_workspace_graph(mgr)

    req_dict = {
        "environment_id": seeded["environment_id"],
        "dataset_split_id": seeded["dataset_split_id"],
        "entry_point": "src/training/trainer.py",
    }

    # Pending decision stops at human approval gate without submitting
    paused = graph.invoke({
        "owner_id": "user-a",
        "project_id": seeded["project_id"],
        "code_project_id": seeded["code_project_id"],
        "request_config": req_dict,
        "execution_decision": "pending",
    })
    assert paused["status"] == "awaiting_execution_approval"
    assert paused.get("job_id") is None

    # Approved decision queues job cleanly (does NOT execute code inline)
    approved = graph.invoke({
        "owner_id": "user-a",
        "project_id": seeded["project_id"],
        "code_project_id": seeded["code_project_id"],
        "request_config": req_dict,
        "execution_decision": "approved",
    })
    assert approved["status"] == "queued"
    assert approved["job"]["status"] == "queued"
    assert any(ev["type"] == "tool_result" for ev in approved["events"])

    # Verify General agent lacks project execution tools, while Project agent includes them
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
        project={"id": seeded["project_id"], "external_id": "ext-p", "name": "P"},
        scope="project",
        selected_paper_ids=[],
    )
    exec_tools = {"preflight_model_execution", "submit_model_execution", "get_execution_status", "cancel_model_execution"}
    assert seen_tools["general"].isdisjoint(exec_tools)
    assert exec_tools.issubset(seen_tools["project"])


def test_phase6_alembic_heads_and_sql_generation() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    heads = subprocess.run(
        [sys.executable, "-m", "alembic", "heads"],
        cwd=str(backend_dir),
        capture_output=True,
        text=True,
        check=True,
    )
    lines = [ln.strip() for ln in heads.stdout.splitlines() if ln.strip()]
    assert len(lines) == 1
    history = subprocess.run(
        [sys.executable, "-m", "alembic", "history"],
        cwd=str(backend_dir),
        capture_output=True,
        text=True,
        check=True,
    )
    assert "c7f1a2d94e06" in history.stdout
    sql = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
        cwd=str(backend_dir),
        capture_output=True,
        text=True,
        check=True,
    )
    assert "CREATE TABLE execution_jobs" in sql.stdout
    assert "CREATE TABLE execution_artifacts" in sql.stdout


# ---- Synthetic test-run: works before any dataset exists ----


def test_synthetic_check_runs_without_a_dataset_and_uses_the_apps_own_script(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("TOPICDOC_STORAGE_ROOT", str(tmp_path / "platform"))
    factory = _sqlite_session_factory()
    repo = PostgresExecutionRepository(session_factory=factory)
    seeded = _seed_full_stack(factory, tmp_path, owner_id="user-a")
    # Like a researcher who has not uploaded a dataset yet.
    with factory() as s, s.begin():
        s.get(ResearchCodeProject, uuid.UUID(seeded["code_project_id"])).dataset_version_id = None

    from execution.jobs import ExecutionEligibilityError
    from execution.sandbox.synthetic_harness import SYNTHETIC_ENTRY_POINT
    from research_core.schemas.execution import ExecutionRequestConfig

    seen: dict[str, Any] = {}

    class _RecordingExecutor(_FakeSandboxExecutor):
        def run_sandbox(self, *, sandbox_id, spec, **kwargs):
            harness = spec.code_mount.host_path / SYNTHETIC_ENTRY_POINT
            seen["command"] = spec.command
            seen["harness"] = harness.read_text(encoding="utf-8") if harness.is_file() else None
            seen["data_files"] = list(spec.dataset_mount.host_path.iterdir())
            return super().run_sandbox(sandbox_id=sandbox_id, spec=spec, **kwargs)

    executor = _RecordingExecutor()
    mgr = ExecutionJobManager(repository=repo, executor=executor, settings=PlatformSettings.from_env())

    # A real run still needs the dataset, and says so plainly.
    with pytest.raises(ExecutionEligibilityError, match="needs your dataset"):
        mgr.submit_job(
            owner_id="user-a",
            code_project_id=seeded["code_project_id"],
            request=ExecutionRequestConfig(environment_id=seeded["environment_id"]),
        )

    synthetic = ExecutionRequestConfig(
        environment_id=seeded["environment_id"],
        entry_point=SYNTHETIC_ENTRY_POINT,
        training_config={"execution_type": "synthetic"},
        batch_size=4,
        epoch_limit=1,
    )
    job = mgr.submit_job(owner_id="user-a", code_project_id=seeded["code_project_id"], request=synthetic)
    assert job["status"] == "queued"
    assert job["dataset_version_id"] is None and job["dataset_split_id"] is None
    assert job["execution_provenance"]["execution_type"] == "synthetic"

    worker = ExecutionWorker(repository=repo, executor=executor, settings=PlatformSettings.from_env())
    finished = worker.run_once()
    assert finished["status"] == "succeeded"
    # The worker added the app's check script next to the verified code; no data was mounted.
    assert seen["command"] == ("python", f"/workspace/code/{SYNTHETIC_ENTRY_POINT}")
    assert seen["harness"] and "Synthetic runtime check provided by the app" in seen["harness"]
    assert seen["data_files"] == []
