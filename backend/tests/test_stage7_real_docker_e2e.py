"""Level 1-4 tests: .jsonl artifacts, Conv1d->LayerNorm transpose, download security, and REAL Docker E2E pipeline."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from adapters.storage.local_stores import LocalDatasetStore, LocalExperimentArtifactStore
from execution.code_workspace.workspace_manifest import build_workspace_manifest
from execution.jobs.job_manager import ExecutionJobManager
from execution.jobs.worker import ExecutionWorker
from execution.sandbox.artifact_collector import collect_sandbox_artifacts
from execution.sandbox.docker_executor import DockerSandboxExecutor
from research_core.config import PlatformSettings, StorageSettings
from research_core.exceptions import AnalysisNotFoundError
from research_core.services.code_generation.project_generator import assemble_code_project_files
from research_core.services.code_validation.architecture_consistency import validate_code_project
from research_core.services.evaluation.evaluation_service import EvaluationService
from research_core.services.evaluation.schemas import EvaluationCreateInput, StatisticalAnalysisInput
from research_core.services.evaluation.statistical.statistical_service import StatisticalAnalysisService
from research_core.services.experiment_tracking.experiment_comparison import compare_experiment_entries


def _docker_image_available(tag: str) -> bool:
    try:
        proc = subprocess.run(
            ["docker", "image", "inspect", tag],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return proc.returncode == 0
    except OSError:
        return False


def test_collect_sandbox_artifacts_supports_jsonl_and_manifest(tmp_path: Path) -> None:
    out_dir = tmp_path / "output"
    out_dir.mkdir()
    (out_dir / "predictions.jsonl").write_text(
        '{"sample_id":"s1","prediction":"control","ground_truth":"control","split_name":"validation"}\n',
        encoding="utf-8",
    )
    (out_dir / "execution_manifest.json").write_text('{"seed": 42}\n', encoding="utf-8")
    (out_dir / "training_summary.json").write_text('{"status": "succeeded"}\n', encoding="utf-8")
    ckpt_dir = out_dir / "checkpoints"
    ckpt_dir.mkdir()
    (ckpt_dir / "best_model.pt").write_bytes(b"fake-checkpoint-bytes")

    store = LocalExperimentArtifactStore(tmp_path / "store")
    arts = collect_sandbox_artifacts(
        output_dir=out_dir,
        owner_id="owner-1",
        project_id="proj-1",
        job_id="job-1",
        artifact_store=store,
    )
    by_rel = {a["relative_path"]: a for a in arts}
    assert by_rel["predictions.jsonl"]["artifact_type"] == "predictions"
    assert by_rel["predictions.jsonl"]["media_type"] == "application/x-ndjson"
    assert by_rel["execution_manifest.json"]["artifact_type"] == "manifest"
    assert by_rel["training_summary.json"]["artifact_type"] == "summary"
    assert by_rel["checkpoints/best_model.pt"]["artifact_type"] == "checkpoint"


def test_conv1d_to_layernorm_and_transformer_inserts_transpose() -> None:
    spec = {
        "model_name": "SpeechTransposeNet",
        "description": "Conv1d then LayerNorm and Transformer",
        "model_strategy": "custom_from_scratch",
        "framework": "pytorch",
        "input_specification": {"shape": ["batch", 80, "T"]},
        "output_specification": {"shape": ["batch", "T", 256]},
        "components": [
            {"component_id": "conv_1", "registry_key": "conv1d", "category": "convolution", "config": {"in_channels": 80, "out_channels": 256, "kernel_size": 7}},
            {"component_id": "norm_1", "registry_key": "layer_norm", "category": "normalization", "config": {"normalized_shape": 256}},
            {"component_id": "enc_1", "registry_key": "transformer_encoder_block", "category": "transformer_block", "config": {"d_model": 256, "num_heads": 8}},
        ],
        "loss_functions": ["cross_entropy"],
        "evaluation_metrics": ["accuracy"],
    }
    assembled = assemble_code_project_files(
        architecture_spec=spec,
        framework="pytorch",
        methodology={"id": "meth-1", "evaluation_metrics": ["accuracy"]},
        dataset_version=None,
        dataset_split=None,
    )
    model_src = assembled["files"]["src/models/model.py"]
    assert "transpose(1, 2)" in model_src
    report = validate_code_project(assembled["files"], architecture_spec=spec, framework="pytorch")
    assert report["valid"] is True, report["errors"]


class _InMemoryPipelineRepo:
    """Minimal in-memory repo conforming to worker, execution manager, evaluation, and stats contracts."""

    def __init__(self, *, code_project, code_version, dataset_version, dataset_split, environment, cached_image_tag: str):
        self.code_project = code_project
        self.code_version = code_version
        self.dataset_version = dataset_version
        self.dataset_split = dataset_split
        self.environment = environment
        self.cached_image_tag = cached_image_tag
        self.jobs: dict[str, dict[str, Any]] = {}
        self.artifacts: dict[str, dict[str, Any]] = {}
        self.logs: list[dict[str, Any]] = []
        self.samples: list[dict[str, Any]] = []
        self.experiments: dict[str, dict[str, Any]] = {}
        self.config_versions: dict[str, dict[str, Any]] = {}
        self.runs: dict[str, dict[str, Any]] = {}
        self.evaluations: dict[str, dict[str, Any]] = {}
        self.stat_reports: dict[str, dict[str, Any]] = {}

    # Execution worker methods
    def get_code_version(self, owner_id: str, cp_id: str, *, version_id: str | None = None, **_k):
        return self.code_version if owner_id == "owner-1" and cp_id == self.code_project["id"] else None

    def get_dataset_version(self, owner_id: str, dv_id: str):
        return self.dataset_version if owner_id == "owner-1" and dv_id == self.dataset_version["id"] else None

    def get_dataset_split(self, owner_id: str, sp_id: str):
        return self.dataset_split if owner_id == "owner-1" and sp_id == self.dataset_split["id"] else None

    def get_environment(self, owner_id: str, env_id: str):
        return self.environment if owner_id == "owner-1" and env_id == self.environment["id"] else None

    def get_cached_image(self, env_id: str, dep_hash: str):
        # Match prebuilt cached image tag so container runs fully offline (--network none)
        return {
            "environment_id": env_id,
            "dependency_hash": dep_hash,
            "image_tag": self.cached_image_tag,
            "image_digest": "local-cached",
        }

    def save_cached_image(self, record: dict[str, Any]):
        return record

    def get_job_internal(self, job_id: str):
        return self.jobs.get(job_id)

    def get_job(self, owner_id: str, job_id: str):
        j = self.jobs.get(job_id)
        return j if j and j["owner_id"] == owner_id else None

    def get_execution_job(self, owner_id: str, job_id: str):
        return self.get_job(owner_id, job_id)

    def transition_job(self, job_id: str, *, to_status: str, message: str = "", details=None, owner_id=None, fields=None):
        j = self.jobs[job_id]
        j["status"] = to_status
        if fields:
            j.update(fields)
        return j

    def heartbeat_job(self, job_id: str, worker_id: str):
        pass

    def append_log_entries(self, *, job_id, project_id, owner_id, entries):
        self.logs.extend(entries)

    def save_resource_samples(self, *, job_id, project_id, owner_id, samples):
        self.samples.extend(samples)

    def save_artifacts(self, artifacts: list[dict[str, Any]]):
        saved = []
        for a in artifacts:
            row = {**a, "created_at": "2027-01-01T00:00:00+00:00"}
            self.artifacts[row["id"]] = row
            saved.append(row)
        return saved

    def list_artifacts(self, owner_id: str, job_id: str):
        return [a for a in self.artifacts.values() if a["owner_id"] == owner_id and a["job_id"] == job_id]

    def list_artifacts_for_job(self, owner_id: str, job_id: str):
        return self.list_artifacts(owner_id, job_id)

    def get_artifact(self, owner_id: str, job_id_or_art_id: str, artifact_id: str | None = None):
        target = artifact_id if artifact_id is not None else job_id_or_art_id
        a = self.artifacts.get(target)
        if not a or a["owner_id"] != owner_id:
            return None
        if artifact_id is not None and a["job_id"] != job_id_or_art_id:
            return None
        return a

    # Evaluation / Stats methods
    def get_run(self, owner_id: str, run_id: str):
        r = self.runs.get(run_id)
        return r if r and r["owner_id"] == owner_id else None

    def get_experiment(self, owner_id: str, exp_id: str):
        e = self.experiments.get(exp_id)
        return e if e and e["owner_id"] == owner_id else None

    def get_config_version(self, owner_id: str, exp_id: str, cv_id: str):
        return self.config_versions.get(cv_id)

    def get_reproducibility_manifest(self, owner_id: str, run_id: str):
        return {"fingerprint_sha256": "test-fp"}

    def create_evaluation_with_metrics(self, *, evaluation_data: dict[str, Any], metrics: list[dict[str, Any]]):
        ev = {**evaluation_data, "metrics": metrics}
        self.evaluations[ev["id"]] = ev
        return ev

    def get_evaluation(self, owner_id: str, eval_id: str):
        ev = self.evaluations.get(eval_id)
        return ev if ev and ev["owner_id"] == owner_id else None

    def list_evaluations_for_run(self, owner_id: str, run_id: str):
        return [e for e in self.evaluations.values() if e["owner_id"] == owner_id and e["run_id"] == run_id]

    def create_statistical_report(self, record: dict[str, Any]):
        rep = {"id": str(uuid4()), **record}
        self.stat_reports[rep["id"]] = rep
        return rep


@pytest.mark.skipif(not _docker_image_available("topicdoc-exec-pytorch:9ecf29f0ed82"), reason="Cached PyTorch sandbox image unavailable")
def test_real_docker_end_to_end_training_prediction_evaluation_and_comparison(tmp_path: Path) -> None:
    """Level 4 E2E: real Docker container trains PyTorch model, emits predictions.jsonl, evaluates, compares & tests significance."""
    cached_tag = "topicdoc-exec-pytorch:9ecf29f0ed82"
    storage = StorageSettings(
        models_dir=tmp_path / "models",
        datasets_dir=tmp_path / "datasets",
        experiment_artifacts_dir=tmp_path / "artifacts",
    )
    from dataclasses import replace

    base_settings = PlatformSettings.from_env()
    settings = replace(
        base_settings,
        storage=storage,
        sandbox=replace(base_settings.sandbox, enabled=True),
    )
    ds_store = LocalDatasetStore(storage.datasets_dir)
    art_store = LocalExperimentArtifactStore(storage.experiment_artifacts_dir)

    # 1. Build a deterministic 2-class tabular classification dataset (strict train/val/test separation)
    csv_lines = ["id,f1,f2,f3,speaker_id,label"]
    # Class A around (+2, +2, +2), Class B around (-2, -2, -2)
    train_ids, val_ids, test_ids = [], [], []
    for i in range(1, 33):
        cls = "dysarthric" if i % 2 == 0 else "control"
        sign = 1.0 if cls == "dysarthric" else -1.0
        f1 = round(sign * (1.5 + (i % 5) * 0.2), 3)
        f2 = round(sign * (1.2 + (i % 4) * 0.25), 3)
        f3 = round(sign * (0.9 + (i % 3) * 0.3), 3)
        spk = f"spk{(i % 4) + 1:02d}"
        csv_lines.append(f"{i},{f1},{f2},{f3},{spk},{cls}")
        if i <= 16:
            train_ids.append(str(i))
        elif i <= 24:
            val_ids.append(str(i))
        else:
            test_ids.append(str(i))
    csv_bytes = ("\n".join(csv_lines) + "\n").encode("utf-8")
    ds_ref = ds_store.store_dataset_file(
        owner_id="owner-1",
        project_id="proj-1",
        dataset_id="ds-e2e__v1",
        filename="e2e_cls.csv",
        content=csv_bytes,
    )
    dver = {
        "id": "dv-e2e",
        "dataset_id": "ds-e2e",
        "version_number": 1,
        "owner_id": "owner-1",
        "project_id": "proj-1",
        "filename": "e2e_cls.csv",
        "relative_path": ds_ref.relative_path,
        "storage_uri": ds_ref.storage_uri,
        "sha256": ds_ref.sha256,
        "size_bytes": ds_ref.size_bytes,
        "is_locked": True,
        "manifest": {"object_id": ds_ref.object_id},
    }
    split = {
        "id": "sp-e2e",
        "version_id": "dv-e2e",
        "project_id": "proj-1",
        "owner_id": "owner-1",
        "strategy": "group",
        "random_seed": 42,
        "status": "approved",
        "leakage_check_passed": True,
        "split_assignments": {"train": train_ids, "validation": val_ids, "test": test_ids},
    }

    # 2. Generate and statically validate a real PyTorch classification project
    spec = {
        "model_name": "E2EClassifier",
        "description": "Lightweight deterministic PyTorch classifier",
        "model_strategy": "custom_from_scratch",
        "framework": "pytorch",
        "research_hypothesis_id": "hyp-1",
        "methodology_id": "meth-1",
        "input_specification": {"shape": ["batch", 3]},
        "output_specification": {"shape": ["batch", 2]},
        "components": [
            {"component_id": "fc_in", "registry_key": "linear_dense", "category": "dense", "config": {"in_features": 3, "out_features": 8}},
            {"component_id": "act_1", "registry_key": "activation_gelu", "category": "activation"},
            {"component_id": "cls_head", "registry_key": "classification_head", "category": "classification_head", "config": {"in_features": 8, "num_classes": 2}},
        ],
        "loss_functions": ["cross_entropy"],
        "evaluation_metrics": ["accuracy", "macro_f1"],
    }
    assembled = assemble_code_project_files(
        architecture_spec=spec,
        framework="pytorch",
        methodology={"id": "meth-1", "evaluation_metrics": ["accuracy", "macro_f1"], "hyperparameters": {"lr": 0.05, "epochs": 8, "batch_size": 8}},
        dataset_version=dver,
        dataset_split=split,
    )
    files = assembled["files"]
    val_report = validate_code_project(files, architecture_spec=spec, framework="pytorch", dataset_split=split)
    assert val_report["valid"] is True, val_report["errors"]

    manifest = build_workspace_manifest(
        code_project_id="cp-e2e",
        version_number=1,
        parent_version_number=None,
        owner_id="owner-1",
        project_id="proj-1",
        files_map=files,
    )
    cp = {"id": "cp-e2e", "owner_id": "owner-1", "project_id": "proj-1", "framework": "pytorch", "review_status": "approved"}
    cver = {"id": "cv-e2e", "version_number": 1, "is_approved": True, "status": "committed", "manifest": manifest, "files_snapshot": files, "validation_report": val_report}
    env = {"id": "env-e2e", "owner_id": "owner-1", "project_id": "proj-1", "framework": "torch", "is_active": True, "validation_status": "valid"}

    repo = _InMemoryPipelineRepo(code_project=cp, code_version=cver, dataset_version=dver, dataset_split=split, environment=env, cached_image_tag=cached_tag)
    repo.experiments["exp-1"] = {"id": "exp-1", "owner_id": "owner-1", "project_id": "proj-1", "name": "E2E Seed 42"}
    repo.config_versions["cfg-1"] = {"id": "cfg-1", "configuration_json": {"dataset_version_id": "dv-e2e", "dataset_split_id": "sp-e2e", "learning_rate": 0.05, "epochs": 8, "seed": 42}}

    executor = DockerSandboxExecutor(
        allowed_roots=[storage.models_dir, storage.datasets_dir, storage.experiment_artifacts_dir, storage.experiment_artifacts_dir / "_staging"]
    )
    worker = ExecutionWorker(repository=repo, executor=executor, settings=settings, dataset_store=ds_store, artifact_store=art_store)
    eval_svc = EvaluationService(repo, artifact_store=art_store)
    exec_mgr = ExecutionJobManager(repository=repo, executor=executor, settings=settings)

    def _run_seed(seed: int, lr: float, epochs: int) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        job_id = str(uuid4())
        run_id = str(uuid4())
        job = {
            "id": job_id,
            "owner_id": "owner-1",
            "project_id": "proj-1",
            "code_project_id": "cp-e2e",
            "code_generation_version_id": "cv-e2e",
            "dataset_version_id": "dv-e2e",
            "dataset_split_id": "sp-e2e",
            "environment_id": "env-e2e",
            "framework": "pytorch",
            "status": "preparing",
            "execution_config": {
                "environment_id": "env-e2e",
                "dataset_version_id": "dv-e2e",
                "dataset_split_id": "sp-e2e",
                "entry_point": "src/training/trainer.py",
                "training_config": {"execution_type": "training", "learning_rate": lr, "optimizer": "AdamW"},
                "batch_size": 8,
                "epoch_limit": epochs,
                "seed": seed,
                "cpu_cores": 1.0,
                "ram_mb": 1024,
                "timeout_seconds": 120,
            },
            "resource_policy": {
                "run_as_non_root": True,
                "uid": 65532,
                "gid": 65532,
                "network_mode": "none",
                "read_only_root_fs": True,
                "code_mount_read_only": True,
                "dataset_mount_read_only": True,
                "cap_drop": ["ALL"],
                "no_new_privileges": True,
                "pids_limit": 64,
                "cpu_cores": 1.0,
                "memory_mb": 1024,
                "tmpfs_size_mb": 128,
                "timeout_seconds": 120,
            },
        }
        repo.jobs[job_id] = job
        finished = worker.process_job(job)
        assert finished["status"] == "succeeded", (finished.get("error_summary"), repo.logs)

        run = {
            "id": run_id,
            "owner_id": "owner-1",
            "project_id": "proj-1",
            "experiment_id": "exp-1",
            "config_version_id": "cfg-1",
            "execution_job_id": job_id,
            "code_generation_version_id": "cv-e2e",
            "architecture_version_id": "av-e2e",
            "dataset_version_id": "dv-e2e",
            "dataset_split_id": "sp-e2e",
            "environment_id": "env-e2e",
            "status": finished["status"],
        }
        repo.runs[run_id] = run

        ev = eval_svc.evaluate_run(
            owner_id="owner-1",
            run_id=run_id,
            payload=EvaluationCreateInput(
                task_type="classification",
                split_name="validation",
                selected_metrics=["accuracy", "precision", "recall", "macro_f1", "confusion_matrix"],
                positive_label="dysarthric",
            ),
        )
        return finished, run, ev

    # 3. Execute TWO REAL Docker runs
    job1, run1, ev1 = _run_seed(seed=42, lr=0.05, epochs=10)
    job2, run2, ev2 = _run_seed(seed=7, lr=0.01, epochs=6)

    # 4. Verify all artifacts collected & SHA-256 verified
    arts1 = {a["relative_path"]: a for a in repo.list_artifacts("owner-1", job1["id"])}
    assert {"checkpoints/best_model.pt", "predictions.jsonl", "training_summary.json", "execution_manifest.json"} <= set(arts1)

    # Verify artifact download endpoint logic + owner isolation
    dl = exec_mgr.download_artifact("owner-1", job1["id"], arts1["predictions.jsonl"]["id"])
    assert hashlib.sha256(dl["content"]).hexdigest() == arts1["predictions.jsonl"]["sha256"]
    with pytest.raises(AnalysisNotFoundError):
        exec_mgr.download_artifact("other-user", job1["id"], arts1["predictions.jsonl"]["id"])

    # Verify manifest checksums match collected artifacts AND test IDs never leaked
    man_dl = exec_mgr.download_artifact("owner-1", job1["id"], arts1["execution_manifest.json"]["id"])
    man = json.loads(man_dl["content"].decode("utf-8"))
    assert man["artifact_checksums"]["predictions.jsonl"] == arts1["predictions.jsonl"]["sha256"]
    pred_rows = [json.loads(line) for line in dl["content"].decode("utf-8").splitlines() if line.strip()]
    pred_ids = {r["sample_id"] for r in pred_rows}
    assert pred_ids == set(val_ids)
    assert pred_ids.isdisjoint(set(test_ids))
    assert pred_ids.isdisjoint(set(train_ids))

    # 5. Verify real evaluation metrics & checksum verification
    m1 = {m["metric_name"]: m["metric_value"] for m in ev1["metrics"]}
    assert m1["accuracy"] >= 0.75
    assert "macro_f1" in m1 and "confusion_matrix" in m1
    assert eval_svc.verify_evaluation("owner-1", ev1["id"])["verified"] is True

    # 6. Compare runs & run real statistical significance test
    comp = compare_experiment_entries([
        {"experiment_id": "exp-1", "experiment_name": "E2E", "run_id": run1["id"], "run_number": 1, "status": "succeeded", "dataset_version_id": "dv-e2e", "dataset_split_id": "sp-e2e", "metrics": [{"metric_name": "accuracy", "metric_value": m1["accuracy"], "dataset_split": "validation"}]},
        {"experiment_id": "exp-1", "experiment_name": "E2E", "run_id": run2["id"], "run_number": 2, "status": "succeeded", "dataset_version_id": "dv-e2e", "dataset_split_id": "sp-e2e", "metrics": [{"metric_name": "accuracy", "metric_value": {m["metric_name"]: m["metric_value"] for m in ev2["metrics"]}["accuracy"], "dataset_split": "validation"}]},
    ])
    assert comp["comparable_conditions"] is True
    assert comp["target_count"] == 2

    stat_svc = StatisticalAnalysisService(repo, artifact_store=art_store)
    stat_res = stat_svc.run_analysis(
        owner_id="owner-1",
        candidate_evaluation_id=ev1["id"],
        payload=StatisticalAnalysisInput(baseline_evaluation_id=ev2["id"], metric_name="accuracy", n_bootstrap=200),
    )
    assert stat_res["sample_count"] == len(val_ids)
    assert stat_res["paired"] is True
