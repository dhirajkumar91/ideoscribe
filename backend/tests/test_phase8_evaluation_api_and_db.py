"""Phase 8 API, DB persistence, dysarthric speech scenario, LangGraph isolation, and Alembic tests."""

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


import api.routes.evaluation as eval_routes
from adapters.persistence.postgres_evaluation import PostgresEvaluationRepository
from adapters.persistence.postgres_execution import PostgresExecutionRepository
from adapters.storage.local_stores import LocalDatasetStore, LocalExperimentArtifactStore
from auth.dependencies import get_current_user
from database.models.analysis_report import AnalysisReport
from database.models.evaluation import (
    AblationStudy,
    AblationVariant,
    ErrorAnalysisReport,
    EvaluationMetricResult,
    EvaluationReport,
    ModelEvaluation,
    ModelOptimizationProposal,
    OptimizationStudy,
    OptimizationTrial,
    RobustnessEvaluation,
    StatisticalAnalysisReport,
)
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
from execution.jobs import ExecutionJobManager
from execution.sandbox.base import SandboxExecutor, SandboxRunResult, SandboxSpec
from main import app
from research_core.config import PlatformSettings
from research_core.providers.llm.base import LLMProvider, LLMResponse
from research_core.services.evaluation import EvaluationRegistry


class _FakeExecutor(SandboxExecutor):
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

    def prepare_environment(self, *, image_spec, timeout_seconds=120):
        return {"image_tag": image_spec["image_tag"], "image_digest": "sha256:fake", "prep_log": "ok"}

    def create_sandbox(self, spec: SandboxSpec) -> str:
        return "fake-ctr"

    def run_sandbox(self, **kw) -> SandboxRunResult:
        return SandboxRunResult(sandbox_id="fake-ctr", exit_code=0, status="succeeded")

    def poll_resources(self, sandbox_id: str, *, policy):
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
        ModelEvaluation.__table__,
        EvaluationMetricResult.__table__,
        StatisticalAnalysisReport.__table__,
        AblationStudy.__table__,
        AblationVariant.__table__,
        ErrorAnalysisReport.__table__,
        RobustnessEvaluation.__table__,
        OptimizationStudy.__table__,
        OptimizationTrial.__table__,
        ModelOptimizationProposal.__table__,
        EvaluationReport.__table__,
    ):
        tbl.create(bind=engine, checkfirst=True)
    return sessionmaker(bind=engine, expire_on_commit=False)


def _seed_dysarthric_speech_scenario(factory, tmp_path: Path, *, owner_id: str = "user-a"):
    ds_store = LocalDatasetStore(tmp_path / "datasets")
    art_store = LocalExperimentArtifactStore(tmp_path / "artifacts")
    proj_id = uuid.uuid4()
    ds_id = uuid.uuid4()
    stored_ds = ds_store.store_dataset_file(owner_id=owner_id, project_id=str(proj_id), dataset_id=str(ds_id), filename="speech.csv", content=b"utt,ref,speaker\ns1,hello world,spk_01\n")

    # Two prediction sets on identical validation split: Baseline vs Deep Scattering Spectrum Custom Model + Noise Perturbation
    base_preds = [
        {"sample_id": "s1", "prediction": "helo dark word", "ground_truth": "hello dark world", "speaker_id": "spk_01", "confidence": 0.45, "split_name": "validation", "metadata": {"severity_group": "moderate"}},
        {"sample_id": "s2", "prediction": "cat mat", "ground_truth": "cat sat mat", "speaker_id": "spk_02", "confidence": 0.62, "split_name": "validation", "metadata": {"severity_group": "severe"}},
        {"sample_id": "s3", "prediction": "open door", "ground_truth": "open the door", "speaker_id": "spk_01", "confidence": 0.85, "split_name": "validation", "metadata": {"severity_group": "moderate"}},
        {"sample_id": "s4", "prediction": "red car", "ground_truth": "red blue car", "speaker_id": "spk_03", "confidence": 0.55, "split_name": "validation", "metadata": {"severity_group": "mild"}},
    ]
    dss_preds = [
        {"sample_id": "s1", "prediction": "hello dark world", "ground_truth": "hello dark world", "speaker_id": "spk_01", "confidence": 0.88, "split_name": "validation", "metadata": {"severity_group": "moderate"}},
        {"sample_id": "s2", "prediction": "cat sat mat", "ground_truth": "cat sat mat", "speaker_id": "spk_02", "confidence": 0.81, "split_name": "validation", "metadata": {"severity_group": "severe"}},
        {"sample_id": "s3", "prediction": "open the door", "ground_truth": "open the door", "speaker_id": "spk_01", "confidence": 0.92, "split_name": "validation", "metadata": {"severity_group": "moderate"}},
        {"sample_id": "s4", "prediction": "red blue car", "ground_truth": "red blue car", "speaker_id": "spk_03", "confidence": 0.84, "split_name": "validation", "metadata": {"severity_group": "mild"}},
    ]
    noisy_preds = [
        {"sample_id": "s1", "prediction": "hello dark", "ground_truth": "hello dark world", "speaker_id": "spk_01", "split_name": "validation"},
        {"sample_id": "s2", "prediction": "cat sat mat", "ground_truth": "cat sat mat", "speaker_id": "spk_02", "split_name": "validation"},
        {"sample_id": "s3", "prediction": "open the door", "ground_truth": "open the door", "speaker_id": "spk_01", "split_name": "validation"},
        {"sample_id": "s4", "prediction": "red blue car", "ground_truth": "red blue car", "speaker_id": "spk_03", "split_name": "validation"},
    ]

    with factory() as s, s.begin():
        proj = ResearchProject(id=proj_id, external_id=f"ext-{proj_id.hex[:6]}", owner_id=owner_id, name="Dysarthric Speech")
        s.add(proj)
        s.flush()
        hyp = ResearchHypothesis(id=uuid.uuid4(), project_id=proj_id, owner_id=owner_id, source_gap_id="g1", title="H_DSS", problem_statement="p", hypothesis_statement="h", expected_outcome="o", status="approved")
        env = ResearchEnvironment(id=uuid.uuid4(), owner_id=owner_id, project_id=proj_id, environment_name="SpeechCPU", operating_system="Linux", python_executable="/usr/bin/python3", python_version="3.11.8", framework="pytorch", framework_version="2.4.1", compute_provider="local_cpu", device_type="cpu", validation_status="valid", is_active=True)
        ds = ResearchDataset(id=ds_id, project_id=proj_id, owner_id=owner_id, name="TORGO", domain_id="speech", format_name="csv")
        for o in (hyp, env, ds):
            s.add(o)
        s.flush()
        sol = SolutionDesign(id=uuid.uuid4(), project_id=proj_id, owner_id=owner_id, hypothesis_id=hyp.id, title="DSS_Sol", model_strategy="custom_from_scratch", research_problem="p", proposed_approach="a", technical_reasoning="r", status="approved")
        dver = DatasetVersion(id=uuid.uuid4(), dataset_id=ds.id, project_id=proj_id, owner_id=owner_id, version_number=1, storage_uri=stored_ds.storage_uri, relative_path=stored_ds.relative_path, filename=stored_ds.filename, sha256=stored_ds.sha256, size_bytes=stored_ds.size_bytes, manifest={}, is_locked=True)
        for o in (sol, dver):
            s.add(o)
        s.flush()
        meth = ResearchMethodology(id=uuid.uuid4(), project_id=proj_id, owner_id=owner_id, solution_design_id=sol.id, title="M1", version=1, architecture_description="arch", dataset_split_strategy="group", proposed_method="dss", training_strategy="adamw")
        split = DatasetSplit(id=uuid.uuid4(), dataset_id=ds.id, version_id=dver.id, project_id=proj_id, owner_id=owner_id, name="spk-group-v1", strategy="group", random_seed=42, split_ratios={"train": 0.7, "validation": 0.3}, split_assignments={"validation": ["s1", "s2", "s3", "s4"]}, leakage_check_passed=True, status="approved")
        for o in (meth, split):
            s.add(o)
        s.flush()
        design = ModelDesign(id=uuid.uuid4(), project_id=proj_id, owner_id=owner_id, hypothesis_id=hyp.id, solution_design_id=sol.id, methodology_id=meth.id, dataset_version_id=dver.id, model_name="DSS_ASR", framework="pytorch", strategy="custom_from_scratch", architecture_spec={}, review_status="approved")
        s.add(design)
        s.flush()
        arch_full = ModelArchitectureVersion(id=uuid.uuid4(), model_design_id=design.id, project_id=proj_id, owner_id=owner_id, version_number=1, strategy="custom_from_scratch", framework="pytorch", architecture_spec={}, review_status="approved", is_locked=True)
        arch_ab = ModelArchitectureVersion(id=uuid.uuid4(), model_design_id=design.id, project_id=proj_id, owner_id=owner_id, version_number=2, strategy="custom_from_scratch", framework="pytorch", architecture_spec={}, review_status="approved", is_locked=True)
        for o in (arch_full, arch_ab):
            s.add(o)
        s.flush()

        cp_id = uuid.uuid4()
        files_map = {"src/training/trainer.py": "print('asr')\n", "requirements.txt": "numpy==2.0\n"}
        manifest = build_workspace_manifest(code_project_id=str(cp_id), version_number=1, parent_version_number=None, owner_id=owner_id, project_id=str(proj_id), files_map=files_map, change_summary="v1")
        cp = ResearchCodeProject(id=cp_id, project_id=proj_id, owner_id=owner_id, model_design_id=design.id, architecture_version_id=arch_full.id, dataset_version_id=dver.id, methodology_id=meth.id, name="ASRCode", framework="pytorch", storage_uri=f"local://code/{owner_id}/{proj_id}/{cp_id}", current_version_number=1, validation_status="valid", validation_report={"valid": True, "errors": []}, review_status="approved")
        s.add(cp)
        s.flush()
        cver = CodeGenerationVersion(id=uuid.uuid4(), code_project_id=cp.id, project_id=proj_id, owner_id=owner_id, version_number=1, status="approved", is_approved=True, manifest=manifest, files_snapshot=files_map, validation_report={"valid": True, "errors": []}, change_summary="v1")
        s.add(cver)
        s.flush()

        def _make_exp_and_run(name: str, arch_ver_id: uuid.UUID, preds: list[dict], job_status: str = "succeeded", extra_noisy: bool = False):
            exp = ResearchExperiment(id=uuid.uuid4(), owner_id=owner_id, project_id=proj_id, hypothesis_id=hyp.id, solution_design_id=sol.id, methodology_id=meth.id, model_design_id=design.id, dataset_version_id=dver.id, dataset_split_id=split.id, environment_id=env.id, name=name, research_objective=name, framework="pytorch", status="active", tags=[])
            s.add(exp)
            s.flush()
            cfg = ExperimentConfigVersion(
                id=uuid.uuid4(),
                experiment_id=exp.id,
                project_id=proj_id,
                owner_id=owner_id,
                version_number=1,
                architecture_version_id=arch_ver_id,
                code_generation_version_id=cver.id,
                dataset_version_id=dver.id,
                dataset_split_id=split.id,
                environment_id=env.id,
                methodology_version=1,
                configuration_json={
                    "hypothesis_id": str(hyp.id),
                    "solution_design_id": str(sol.id),
                    "methodology_id": str(meth.id),
                    "methodology_version": 1,
                    "model_design_id": str(design.id),
                    "architecture_version_id": str(arch_ver_id),
                    "code_project_id": str(cp.id),
                    "code_generation_version_id": str(cver.id),
                    "dataset_version_id": str(dver.id),
                    "dataset_split_id": str(split.id),
                    "environment_id": str(env.id),
                    "framework": "pytorch",
                    "optimizer": "adamw",
                    "learning_rate": 0.001,
                    "batch_size": 16,
                    "epoch_count": 10,
                    "random_seed": 42,
                },
                config_sha256="a" * 64,
                change_summary="init",
            )
            s.add(cfg)
            s.flush()
            exp.current_config_version_id = cfg.id
            job = ExecutionJob(
                id=uuid.uuid4(),
                owner_id=owner_id,
                project_id=proj_id,
                code_project_id=cp.id,
                code_generation_version_id=cver.id,
                architecture_version_id=arch_ver_id,
                dataset_version_id=dver.id,
                dataset_split_id=split.id,
                methodology_id=meth.id,
                environment_id=env.id,
                framework="pytorch",
                status=job_status,
                duration_seconds=1.25,
                execution_config={"environment_id": str(env.id), "dataset_split_id": str(split.id)},
                resource_policy={"cpu_cores": 2.0},
            )
            s.add(job)
            s.flush()
            run = ExperimentRun(
                id=uuid.uuid4(),
                experiment_id=exp.id,
                config_version_id=cfg.id,
                execution_job_id=job.id,
                project_id=proj_id,
                owner_id=owner_id,
                run_number=1,
                code_generation_version_id=cver.id,
                architecture_version_id=arch_ver_id,
                dataset_version_id=dver.id,
                dataset_split_id=split.id,
                environment_id=env.id,
                status=job_status,
                execution_config=job.execution_config,
            )
            s.add(run)
            s.flush()
            pred_bytes = ("\n".join(json.dumps(p) for p in preds) + "\n").encode("utf-8")
            ref = art_store.store_artifact(owner_id=owner_id, project_id=str(proj_id), experiment_id=f"job_{job.id}", filename="predictions.jsonl", content=pred_bytes, content_type="application/x-ndjson")
            art = ExecutionArtifact(id=uuid.uuid4(), job_id=job.id, project_id=proj_id, owner_id=owner_id, relative_path="predictions.jsonl", artifact_type="predictions", size_bytes=ref.size_bytes, sha256=ref.sha256, media_type="application/x-ndjson", storage_uri=ref.storage_uri)
            s.add(art)
            noisy_art_id = None
            if extra_noisy:
                nb = ("\n".join(json.dumps(p) for p in noisy_preds) + "\n").encode("utf-8")
                nref = art_store.store_artifact(owner_id=owner_id, project_id=str(proj_id), experiment_id=f"job_{job.id}", filename="noisy_predictions.jsonl", content=nb, content_type="application/x-ndjson")
                nart = ExecutionArtifact(id=uuid.uuid4(), job_id=job.id, project_id=proj_id, owner_id=owner_id, relative_path="noisy_predictions.jsonl", artifact_type="predictions", size_bytes=nref.size_bytes, sha256=nref.sha256, media_type="application/x-ndjson", storage_uri=nref.storage_uri)
                s.add(nart)
                noisy_art_id = str(nart.id)
            s.flush()
            return {"exp_id": str(exp.id), "run_id": str(run.id), "job_id": str(job.id), "arch_id": str(arch_ver_id), "pred_art_id": str(art.id), "noisy_art_id": noisy_art_id}

        base = _make_exp_and_run("Baseline ASR", arch_ab.id, base_preds)
        dss = _make_exp_and_run("DSS Custom ASR", arch_full.id, dss_preds, extra_noisy=True)
        failed = _make_exp_and_run("Failed ASR", arch_full.id, dss_preds, job_status="failed")

    return {"project_id": str(proj_id), "split_id": str(split.id), "base": base, "dss": dss, "failed": failed, "art_store": art_store}


def test_phase8_end_to_end_dysarthric_speech_api_and_ownership(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    factory = _sqlite_session_factory()
    eval_repo = PostgresEvaluationRepository(session_factory=factory)
    exec_repo = PostgresExecutionRepository(session_factory=factory)
    seeded = _seed_dysarthric_speech_scenario(factory, tmp_path, owner_id="user-a")
    fake_exec = _FakeExecutor()

    current_user = {"id": "user-a", "role": "researcher"}
    app.dependency_overrides[get_current_user] = lambda: current_user
    monkeypatch.setattr(
        eval_routes,
        "_registry",
        lambda: EvaluationRegistry(
            eval_repo,
            execution_manager=ExecutionJobManager(repository=exec_repo, executor=fake_exec, settings=PlatformSettings.from_env()),
            artifact_store=seeded["art_store"],
        ),
    )

    try:
        client = TestClient(app)

        # Failed run evaluation rejected cleanly (422)
        bad_eval = client.post(
            f"/api/experiment-runs/{seeded['failed']['run_id']}/evaluations",
            json={"task_type": "speech_recognition", "domain_id": "speech", "split_name": "validation"},
        )
        assert bad_eval.status_code == 422

        # Evaluate Baseline ASR and DSS Custom ASR on validation split
        ev_base = client.post(
            f"/api/experiment-runs/{seeded['base']['run_id']}/evaluations",
            json={"task_type": "speech_recognition", "domain_id": "speech", "split_name": "validation", "selected_metrics": ["wer", "cer", "substitution_count", "deletion_count", "insertion_count"]},
        )
        assert ev_base.status_code == 200, ev_base.text
        ev_base_id = ev_base.json()["id"]

        ev_dss = client.post(
            f"/api/experiment-runs/{seeded['dss']['run_id']}/evaluations",
            json={"task_type": "speech_recognition", "domain_id": "speech", "split_name": "validation", "selected_metrics": ["wer", "cer", "substitution_count", "deletion_count", "insertion_count"]},
        )
        assert ev_dss.status_code == 200, ev_dss.text
        ev_dss_id = ev_dss.json()["id"]
        dss_wer = next(m["metric_value"] for m in ev_dss.json()["metrics"] if m["metric_name"] == "wer")
        base_wer = next(m["metric_value"] for m in ev_base.json()["metrics"] if m["metric_name"] == "wer")
        assert dss_wer == pytest.approx(0.0)
        assert base_wer > 0.3

        # Verify checksum integrity endpoint
        assert client.post(f"/api/evaluations/{ev_dss_id}/verify").json()["verified"] is True

        # Baseline + external published paper comparison
        cmp_res = client.post(
            "/api/evaluations/compare",
            json={
                "evaluation_ids": [ev_base_id, ev_dss_id],
                "published_baselines": [{"label": "Literature Wav2Vec2", "doi": "10.1109/taslp.2024.1", "dataset_name": "TORGO", "split_name": "test", "metrics": {"wer": 0.14}}],
            },
        )
        assert cmp_res.status_code == 200
        assert cmp_res.json()["comparable_conditions"] is False  # flags external literature comparison honestly

        # Paired statistical analysis on sample-level WER
        stat_res = client.post(
            f"/api/evaluations/{ev_dss_id}/statistical-analysis",
            json={"baseline_evaluation_id": ev_base_id, "metric_name": "wer", "test_method": "paired_t_test"},
        )
        assert stat_res.status_code == 200, stat_res.text
        assert stat_res.json()["paired"] is True
        assert stat_res.json()["p_value"] < 0.05

        # Controlled ablation study removing DSS feature extractor
        abl_res = client.post(
            f"/api/experiments/{seeded['dss']['exp_id']}/ablation-studies",
            json={
                "name": "DSS Feature Extractor Ablation",
                "baseline_run_id": seeded["dss"]["run_id"],
                "baseline_evaluation_id": ev_dss_id,
                "target_metric": "wer",
                "variants": [{
                    "variant_name": "Without DSS Extractor",
                    "experiment_id": seeded["base"]["exp_id"],
                    "run_id": seeded["base"]["run_id"],
                    "evaluation_id": ev_base_id,
                    "architecture_version_id": seeded["base"]["arch_id"],
                    "removed_components": ["deep_scattering_spectrum_extractor"],
                }],
            },
        )
        assert abl_res.status_code == 200, abl_res.text
        assert abl_res.json()["controlled_conditions"] is True
        assert abl_res.json()["variants"][0]["delta_vs_baseline"] > 0.0

        # Error analysis preserving pseudonymous speakers (spk_01..03) and real WER breakdowns
        err_res = client.post(
            f"/api/evaluations/{ev_base_id}/error-analysis",
            json={"group_by_field": "severity_group"},
        )
        assert err_res.status_code == 200, err_res.text
        assert err_res.json()["summary_json"]["speech_error_breakdown"]["substitutions"] >= 1
        assert "moderate" in err_res.json()["summary_json"]["group_breakdown"]

        # Robustness stress test (additive acoustic SNR noise without mutating TORGO dataset)
        rb_res = client.post(
            f"/api/experiment-runs/{seeded['dss']['run_id']}/robustness-evaluations",
            json={
                "evaluation_id": ev_dss_id,
                "domain_id": "speech",
                "transformation_id": "additive_snr_noise",
                "transformation_parameters": {"snr_db": 10},
                "severity_level": 0.3,
                "random_seed": 42,
                "perturbed_predictions_artifact_id": seeded["dss"]["noisy_art_id"],
            },
        )
        assert rb_res.status_code == 200, rb_res.text
        assert rb_res.json()["original_dataset_mutated"] is False
        assert rb_res.json()["perturbed_metrics"]["wer"] > 0.0

        # HPO study plan -> approve queues trial run -> cancel cleanly
        hpo_res = client.post(
            f"/api/experiments/{seeded['dss']['exp_id']}/optimization-studies",
            json={
                "name": "DSS LR Search",
                "strategy": "bayesian_optimization",
                "objective_metric": "wer",
                "direction": "minimize",
                "evaluation_split": "validation",
                "trial_budget": 2,
                "search_space": [{"name": "learning_rate", "param_type": "float", "low": 0.0001, "high": 0.01, "log_scale": True}],
            },
        )
        assert hpo_res.status_code == 200, hpo_res.text
        study_id = hpo_res.json()["id"]
        assert hpo_res.json()["status"] == "awaiting_approval"

        app_res = client.post(
            f"/api/optimization-studies/{study_id}/approve",
            json={"approved_for_execution": True, "max_trials_to_submit": 1},
        )
        assert app_res.status_code == 200, app_res.text
        assert app_res.json()["trials"][0]["status"] == "queued"

        can_res = client.post(f"/api/optimization-studies/{study_id}/cancel")
        assert can_res.status_code == 200
        assert can_res.json()["status"] == "cancelled"

        # Optimization Proposal create & approve (appends new immutable config version!)
        prop = client.post(
            f"/api/evaluations/{ev_base_id}/optimization-proposals",
            json={
                "category": "learning_rate_adjustment",
                "title": "Reduce baseline learning rate",
                "proposed_change": {"learning_rate": 0.0005},
                "expected_effect_hypothesis": "Lower LR may stabilize CTC alignment on severe dysarthria.",
                "reasoning": "High insertion/deletion instability observed on severe group.",
                "validation_plan": "Run single controlled ablation on identical spk-group-v1 validation split.",
            },
        ).json()
        app_prop = client.post(f"/api/optimization-proposals/{prop['id']}/approve", json={"notes": "Approved for v2", "create_new_experiment_config": True})
        assert app_prop.status_code == 200
        assert app_prop.json()["approval_status"] == "approved"
        assert app_prop.json()["resulting_config_version_id"] is not None

        # Structured evaluation report + export
        exp_rep = client.post(f"/api/evaluations/{ev_dss_id}/report/export", json={"format": "markdown"})
        assert exp_rep.status_code == 200
        assert "# Evaluation Report" in exp_rep.json()["content_text"]

        # Ownership enforcement (user-b with forged X-Client-Id rejected with 404)
        current_user["id"] = "user-b"
        assert client.get(f"/api/evaluations/{ev_dss_id}", headers={"X-Client-Id": "user-a"}).status_code == 404
        assert client.get(f"/api/statistical-analyses/{stat_res.json()['id']}", headers={"X-Client-Id": "user-a"}).status_code == 404
        assert client.get(f"/api/optimization-studies/{study_id}", headers={"X-Client-Id": "user-a"}).status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_phase8_langgraph_tools_and_general_scope_isolation(monkeypatch: pytest.MonkeyPatch) -> None:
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

    phase8_tools = {
        "evaluate_experiment_run",
        "get_evaluation_results",
        "compare_model_evaluations",
        "run_statistical_analysis",
        "create_ablation_study",
        "get_error_analysis",
        "create_robustness_evaluation",
        "propose_optimization",
        "create_optimization_study",
        "get_optimization_status",
        "generate_evaluation_report",
    }
    assert seen_tools["general"].isdisjoint(phase8_tools)
    assert phase8_tools.issubset(seen_tools["project"])


def test_phase8_alembic_heads_and_sql() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    heads = subprocess.run([sys.executable, "-m", "alembic", "heads"], cwd=str(backend_dir), capture_output=True, text=True, check=True)
    lines = [ln.strip() for ln in heads.stdout.splitlines() if ln.strip()]
    assert len(lines) == 1
    history = subprocess.run([sys.executable, "-m", "alembic", "history"], cwd=str(backend_dir), capture_output=True, text=True, check=True)
    assert "e9f2c4a17b08" in history.stdout

    sql = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head", "--sql"], cwd=str(backend_dir), capture_output=True, text=True, check=True)
    for table in (
        "model_evaluations",
        "evaluation_metric_results",
        "statistical_analysis_reports",
        "ablation_studies",
        "ablation_variants",
        "error_analysis_reports",
        "robustness_evaluations",
        "optimization_studies",
        "optimization_trials",
        "model_optimization_proposals",
        "evaluation_reports",
    ):
        assert f"CREATE TABLE {table}" in sql.stdout
