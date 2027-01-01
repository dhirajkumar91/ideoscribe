"""Comprehensive unit, security, split-leakage, AST validation, and REAL Docker E2E tests for Speech/Audio pipelines."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import subprocess
import types
import wave
import zipfile
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import uuid4

import numpy as np
import pytest
import yaml

from adapters.storage.local_stores import LocalDatasetStore, LocalExperimentArtifactStore
from execution.code_workspace.workspace_manifest import build_workspace_manifest
from execution.jobs.job_manager import ExecutionJobManager
from execution.jobs.worker import ExecutionWorker
from execution.sandbox.docker_executor import DockerSandboxExecutor
from research_core.config import PlatformSettings, StorageSettings
from research_core.exceptions import ResearchInputValidationError
from research_core.services.code_generation.audio_code_generator import generate_audio_features_source
from research_core.services.code_generation.project_generator import assemble_code_project_files
from research_core.services.code_validation.architecture_consistency import validate_code_project
from research_core.services.dataset_management.split_manager import create_reproducible_split
from research_core.services.evaluation.evaluation_service import EvaluationService
from research_core.services.evaluation.schemas import EvaluationCreateInput

REAL_SPEECH_ZIP = Path(
    r"C:\Users\Amit Kumar Paswan\AppData\Local\TopicDocFinder\Datasets"
    r"\480fc569-5074-44fe-be2d-ee1566e6719c"
    r"\1cf349ad-b663-41d8-aaea-6798b8405480"
    r"\0387501d-4ed5-49c4-aec4-624c2c18edd9__v1"
    r"\speech_dataset.zip"
)
CACHED_IMAGE = "topicdoc-exec-pytorch:9ecf29f0ed82"


def _load_audio_features_module() -> types.ModuleType:
    mod = types.ModuleType("generated_audio_features")
    exec(compile(generate_audio_features_source(), "src/data/audio_features.py", "exec"), mod.__dict__)
    return mod


def _make_wav_bytes(
    *,
    sample_rate: int = 16000,
    duration_s: float = 0.5,
    channels: int = 1,
    sample_width: int = 2,
    freq_hz: float = 440.0,
) -> bytes:
    n_frames = max(1, int(round(sample_rate * duration_s)))
    t = np.arange(n_frames, dtype=np.float64) / float(sample_rate)
    sig = 0.6 * np.sin(2.0 * math.pi * freq_hz * t)
    if channels > 1:
        sig = np.repeat(sig[:, None], channels, axis=1).reshape(-1)
    if sample_width == 1:
        pcm = np.clip((sig * 127.0) + 128.0, 0, 255).astype(np.uint8).tobytes()
    elif sample_width == 2:
        pcm = np.clip(sig * 32767.0, -32768, 32767).astype("<i2").tobytes()
    elif sample_width == 3:
        ints = np.clip(sig * 8388607.0, -8388608, 8388607).astype("<i4")
        raw = bytearray()
        for val in ints:
            raw.extend(int(val).to_bytes(4, "little", signed=True)[:3])
        pcm = bytes(raw)
    elif sample_width == 4:
        pcm = np.clip(sig * 2147483647.0, -2147483648, 2147483647).astype("<i4").tobytes()
    else:
        raise ValueError(f"Unsupported sample_width={sample_width}")
    bio = io.BytesIO()
    with wave.open(bio, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm)
    return bio.getvalue()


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


def _read_metadata_from_zip(zip_path: Path) -> list[dict[str, Any]]:
    with zipfile.ZipFile(zip_path, "r") as zf:
        txt = zf.read("metadata.csv").decode("utf-8-sig")
        return list(csv.DictReader(txt.splitlines()))


# ---- 1. Audio preprocessing unit tests ----


@pytest.mark.parametrize("sample_width", [1, 2, 3, 4])
def test_load_wav_mono_pcm_bit_depths_and_stereo_resampling(sample_width: int) -> None:
    af = _load_audio_features_module()
    raw = _make_wav_bytes(sample_rate=22050, duration_s=0.4, channels=2, sample_width=sample_width)
    wav, sr, meta = af.load_wav_mono(raw, target_sr=16000, normalize=True)
    assert sr == 16000
    assert wav.ndim == 1
    assert np.isfinite(wav).all()
    assert abs(float(np.max(np.abs(wav))) - 1.0) < 1e-4
    assert meta["orig_sample_rate"] == 22050
    assert meta["channels"] == 2
    assert meta["sample_width_bytes"] == sample_width
    assert meta["num_samples"] == int(round(int(round(22050 * 0.4)) * (16000 / 22050)))


def test_load_wav_duration_validation_rejects_too_short_and_too_long() -> None:
    af = _load_audio_features_module()
    short_wav = _make_wav_bytes(duration_s=0.01)
    with pytest.raises(ValueError, match="shorter than minimum"):
        af.load_wav_mono(short_wav, min_duration_s=0.05)

    long_wav = _make_wav_bytes(duration_s=2.0)
    with pytest.raises(ValueError, match="exceeds maximum"):
        af.load_wav_mono(long_wav, max_duration_s=1.0)


def test_pad_truncate_segment_log_mel_and_mfcc_deterministic() -> None:
    af = _load_audio_features_module()
    raw = _make_wav_bytes(sample_rate=16000, duration_s=0.6)
    wav, sr, _ = af.load_wav_mono(raw, target_sr=16000)

    padded = af.pad_or_truncate(wav, 16000)
    assert padded.shape == (16000,)
    assert np.allclose(padded[wav.shape[0]:], 0.0)

    truncated = af.pad_or_truncate(wav, 4000)
    assert truncated.shape == (4000,)

    segs = af.segment_waveform(padded, segment_samples=8000, hop_samples=4000)
    assert len(segs) == 3
    assert all(s.shape == (8000,) for s in segs)

    lm1 = af.extract_log_mel(padded, sample_rate=sr, n_mels=64)
    lm2 = af.extract_log_mel(padded, sample_rate=sr, n_mels=64)
    assert lm1.shape[0] == 64 and lm1.shape[1] > 50
    assert np.isfinite(lm1).all()
    assert np.array_equal(lm1, lm2)

    mfcc = af.extract_mfcc(padded, sample_rate=sr, n_mels=64, n_mfcc=26)
    assert mfcc.shape == (26, lm1.shape[1])
    assert np.isfinite(mfcc).all()


def test_load_audio_dataset_from_zip_security_and_validation(tmp_path: Path) -> None:
    af = _load_audio_features_module()

    # Path traversal rejected
    bad_zip = tmp_path / "traversal.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../evil.wav", b"nope")
        zf.writestr("metadata.csv", "id,filename,speaker_id,label\n1,../evil.wav,s1,a\n")
    with pytest.raises(ValueError, match="Unsafe archive member path"):
        af.load_audio_dataset_from_zip(bad_zip)

    # Missing metadata.csv rejected
    no_meta = tmp_path / "nometa.zip"
    with zipfile.ZipFile(no_meta, "w") as zf:
        zf.writestr("audio/a.wav", _make_wav_bytes())
    with pytest.raises(ValueError, match="missing metadata.csv"):
        af.load_audio_dataset_from_zip(no_meta)

    # Missing WAV referenced by metadata rejected
    missing_wav = tmp_path / "missingwav.zip"
    with zipfile.ZipFile(missing_wav, "w") as zf:
        zf.writestr("metadata.csv", "id,filename,speaker_id,label\n1,audio/missing.wav,s1,hello\n")
    with pytest.raises(ValueError, match="missing WAV file"):
        af.load_audio_dataset_from_zip(missing_wav)


# ---- 2. Speaker-independent split tests ----


def test_three_speaker_group_split_allocates_one_speaker_per_split_with_zero_leakage() -> None:
    records = [
        {"id": str(i * 7 + j + 1), "speaker_id": f"spk0{i+1}", "label": lbl}
        for i in range(3)
        for j, lbl in enumerate(["hello", "world", "new", "start", "stop", "yes", "no"])
    ]
    split = create_reproducible_split(
        dataset_id="ds-speech",
        version_id="dv-speech",
        records=records,
        strategy="group",
        random_seed=42,
        split_ratios={"train": 0.70, "validation": 0.15, "test": 0.15},
        grouping_column="speaker_id",
        stratification_column="label",
    )
    assert split["leakage_check_passed"] is True
    assert split["group_counts"] == {"train": 1, "validation": 1, "test": 1}
    assert split["record_counts"] == {"train": 7, "validation": 7, "test": 7}

    rec_by_id = {r["id"]: r for r in records}
    tr_spk = {rec_by_id[i]["speaker_id"] for i in split["split_assignments"]["train"]}
    va_spk = {rec_by_id[i]["speaker_id"] for i in split["split_assignments"]["validation"]}
    te_spk = {rec_by_id[i]["speaker_id"] for i in split["split_assignments"]["test"]}
    assert tr_spk.isdisjoint(va_spk)
    assert tr_spk.isdisjoint(te_spk)
    assert va_spk.isdisjoint(te_spk)

    assert split["class_distribution"]["overall"]["hello"] == 3
    assert split["class_distribution"]["validation"]["hello"] == 1


def test_impossible_group_split_rejected_with_actionable_error() -> None:
    records = [
        {"id": "1", "speaker_id": "spk01", "label": "hello"},
        {"id": "2", "speaker_id": "spk02", "label": "world"},
    ]
    with pytest.raises(ResearchInputValidationError, match="at least 3 distinct 'speaker_id' values"):
        create_reproducible_split(
            dataset_id="ds-tiny",
            version_id="dv-tiny",
            records=records,
            strategy="group",
            random_seed=42,
            split_ratios={"train": 0.70, "validation": 0.15, "test": 0.15},
            grouping_column="speaker_id",
        )


# ---- 3. Static AST & architecture consistency validation for both templates ----


@pytest.mark.parametrize("task_type", ["audio_classification", "speech_recognition"])
def test_audio_task_templates_generate_distinct_valid_projects(task_type: str) -> None:
    spec = {
        "model_name": f"Speech_{task_type}",
        "description": f"Test {task_type}",
        "model_strategy": "custom_from_scratch",
        "framework": "pytorch",
        "input_specification": {"shape": ["batch", 80, "T"]},
        "output_specification": {"shape": ["batch", 7]},
        "components": [
            {"component_id": "conv_1", "registry_key": "conv1d", "category": "convolution", "config": {"in_channels": 80, "out_channels": 64, "kernel_size": 3}},
            {"component_id": "head", "registry_key": "classification_head", "category": "classification_head", "config": {"in_features": 64, "num_classes": 7}},
        ],
        "loss_functions": ["cross_entropy" if task_type == "audio_classification" else "ctc_loss"],
        "evaluation_metrics": ["accuracy", "macro_f1"] if task_type == "audio_classification" else ["wer", "cer"],
    }
    assembled = assemble_code_project_files(
        architecture_spec=spec,
        framework="pytorch",
        methodology={"id": "meth-a", "hyperparameters": {"lr": 0.002, "epochs": 3, "batch_size": 4}},
        dataset_version={"id": "dv-a"},
        dataset_split={"id": "sp-a", "split_assignments": {"train": ["1"], "validation": ["2"], "test": ["3"]}},
        task_type=task_type,
    )
    files = assembled["files"]
    assert "src/data/audio_features.py" in files
    cfg = yaml.safe_load(files["config.yaml"])
    assert cfg["task_type"] == task_type
    trainer_src = files["src/training/trainer.py"]
    if task_type == "audio_classification":
        assert "SpeechLogMelCNN" in trainer_src
        assert "CrossEntropyLoss" in trainer_src
        assert "CTCLoss" not in trainer_src
    else:
        assert "SpeechCTCBiGRU" in trainer_src
        assert "CTCLoss" in trainer_src
        assert "CharTokenizer" in trainer_src
    report = validate_code_project(files, architecture_spec=spec, framework="pytorch")
    assert report["valid"] is True, report["errors"]


# ---- 4. In-memory repo for real Docker E2E execution ----


class _InMemoryAudioRepo:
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

    def get_code_version(self, owner_id: str, cp_id: str, **_k):
        return self.code_version if owner_id == "owner-1" and cp_id == self.code_project["id"] else None

    def get_dataset_version(self, owner_id: str, dv_id: str):
        return self.dataset_version if owner_id == "owner-1" and dv_id == self.dataset_version["id"] else None

    def get_dataset_split(self, owner_id: str, sp_id: str):
        return self.dataset_split if owner_id == "owner-1" and sp_id == self.dataset_split["id"] else None

    def get_environment(self, owner_id: str, env_id: str):
        return self.environment if owner_id == "owner-1" and env_id == self.environment["id"] else None

    def get_cached_image(self, env_id: str, dep_hash: str):
        return {"environment_id": env_id, "dependency_hash": dep_hash, "image_tag": self.cached_image_tag, "image_digest": "local-cached"}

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

    def get_run(self, owner_id: str, run_id: str):
        r = self.runs.get(run_id)
        return r if r and r["owner_id"] == owner_id else None

    def get_experiment(self, owner_id: str, exp_id: str):
        e = self.experiments.get(exp_id)
        return e if e and e["owner_id"] == owner_id else None

    def get_config_version(self, owner_id: str, exp_id: str, cv_id: str):
        return self.config_versions.get(cv_id)

    def get_reproducibility_manifest(self, owner_id: str, run_id: str):
        return {"fingerprint_sha256": "audio-e2e-fp"}

    def create_evaluation_with_metrics(self, *, evaluation_data: dict[str, Any], metrics: list[dict[str, Any]]):
        ev = {**evaluation_data, "metrics": metrics}
        self.evaluations[ev["id"]] = ev
        return ev

    def get_evaluation(self, owner_id: str, eval_id: str):
        ev = self.evaluations.get(eval_id)
        return ev if ev and ev["owner_id"] == owner_id else None

    def list_evaluations_for_run(self, owner_id: str, run_id: str):
        return [e for e in self.evaluations.values() if e["owner_id"] == owner_id and e["run_id"] == run_id]


def _execute_audio_docker_pipeline(
    *,
    tmp_path: Path,
    task_type: str,
    eval_task_type: str,
    metrics_list: list[str],
    epochs: int,
) -> dict[str, Any]:
    storage = StorageSettings(
        models_dir=tmp_path / "models",
        datasets_dir=tmp_path / "datasets",
        experiment_artifacts_dir=tmp_path / "artifacts",
    )
    base_settings = PlatformSettings.from_env()
    settings = replace(base_settings, storage=storage, sandbox=replace(base_settings.sandbox, enabled=True))
    ds_store = LocalDatasetStore(storage.datasets_dir)
    art_store = LocalExperimentArtifactStore(storage.experiment_artifacts_dir)

    zip_bytes = REAL_SPEECH_ZIP.read_bytes()
    ds_ref = ds_store.store_dataset_file(
        owner_id="owner-1",
        project_id="proj-1",
        dataset_id="ds-audio__v1",
        filename="speech_dataset.zip",
        content=zip_bytes,
    )
    dver = {
        "id": "dv-audio",
        "dataset_id": "ds-audio",
        "version_number": 1,
        "owner_id": "owner-1",
        "project_id": "proj-1",
        "filename": "speech_dataset.zip",
        "relative_path": ds_ref.relative_path,
        "storage_uri": ds_ref.storage_uri,
        "sha256": ds_ref.sha256,
        "size_bytes": ds_ref.size_bytes,
        "is_locked": True,
        "manifest": {"object_id": ds_ref.object_id},
    }
    records = _read_metadata_from_zip(REAL_SPEECH_ZIP)
    split_data = create_reproducible_split(
        dataset_id="ds-audio",
        version_id="dv-audio",
        records=records,
        strategy="group",
        random_seed=42,
        split_ratios={"train": 0.70, "validation": 0.15, "test": 0.15},
        grouping_column="speaker_id",
        stratification_column="label",
    )
    assert split_data["leakage_check_passed"] is True
    assert split_data["group_counts"] == {"train": 1, "validation": 1, "test": 1}
    split = {
        **split_data,
        "id": "sp-audio",
        "version_id": "dv-audio",
        "project_id": "proj-1",
        "owner_id": "owner-1",
        "status": "approved",
    }

    spec = {
        "model_name": f"AudioE2E_{task_type}",
        "description": f"Real Docker E2E {task_type}",
        "model_strategy": "custom_from_scratch",
        "framework": "pytorch",
        "input_specification": {"shape": ["batch", 80, "T"]},
        "output_specification": {"shape": ["batch", 7]},
        "components": [
            {"component_id": "conv_1", "registry_key": "conv1d", "category": "convolution", "config": {"in_channels": 80, "out_channels": 64, "kernel_size": 3}},
            {"component_id": "cls_head", "registry_key": "classification_head", "category": "classification_head", "config": {"in_features": 64, "num_classes": 7}},
        ],
        "loss_functions": ["cross_entropy" if task_type == "audio_classification" else "ctc_loss"],
        "evaluation_metrics": metrics_list,
    }
    assembled = assemble_code_project_files(
        architecture_spec=spec,
        framework="pytorch",
        methodology={"id": "meth-audio", "evaluation_metrics": metrics_list, "hyperparameters": {"lr": 0.005, "epochs": epochs, "batch_size": 4}},
        dataset_version=dver,
        dataset_split=split,
        task_type=task_type,
    )
    files = assembled["files"]
    val_report = validate_code_project(files, architecture_spec=spec, framework="pytorch", dataset_split=split)
    assert val_report["valid"] is True, val_report["errors"]

    manifest = build_workspace_manifest(
        code_project_id="cp-audio",
        version_number=1,
        parent_version_number=None,
        owner_id="owner-1",
        project_id="proj-1",
        files_map=files,
    )
    cp = {"id": "cp-audio", "owner_id": "owner-1", "project_id": "proj-1", "framework": "pytorch", "review_status": "approved"}
    cver = {"id": "cv-audio", "version_number": 1, "is_approved": True, "status": "committed", "manifest": manifest, "files_snapshot": files, "validation_report": val_report}
    env = {"id": "env-audio", "owner_id": "owner-1", "project_id": "proj-1", "framework": "torch", "is_active": True, "validation_status": "valid"}

    repo = _InMemoryAudioRepo(code_project=cp, code_version=cver, dataset_version=dver, dataset_split=split, environment=env, cached_image_tag=CACHED_IMAGE)
    repo.experiments["exp-audio"] = {"id": "exp-audio", "owner_id": "owner-1", "project_id": "proj-1", "name": f"Audio E2E {task_type}"}
    repo.config_versions["cfg-audio"] = {"id": "cfg-audio", "configuration_json": {"dataset_version_id": "dv-audio", "dataset_split_id": "sp-audio", "seed": 42}}

    executor = DockerSandboxExecutor(
        allowed_roots=[storage.models_dir, storage.datasets_dir, storage.experiment_artifacts_dir, storage.experiment_artifacts_dir / "_staging"]
    )
    worker = ExecutionWorker(repository=repo, executor=executor, settings=settings, dataset_store=ds_store, artifact_store=art_store)
    exec_mgr = ExecutionJobManager(repository=repo, executor=executor, settings=settings)
    eval_svc = EvaluationService(repo, artifact_store=art_store)

    job_id = str(uuid4())
    run_id = str(uuid4())
    job = {
        "id": job_id,
        "owner_id": "owner-1",
        "project_id": "proj-1",
        "code_project_id": "cp-audio",
        "code_generation_version_id": "cv-audio",
        "dataset_version_id": "dv-audio",
        "dataset_split_id": "sp-audio",
        "environment_id": "env-audio",
        "framework": "pytorch",
        "status": "preparing",
        "execution_config": {
            "environment_id": "env-audio",
            "dataset_version_id": "dv-audio",
            "dataset_split_id": "sp-audio",
            "entry_point": "src/training/trainer.py",
            "training_config": {"execution_type": "training", "learning_rate": 0.005, "optimizer": "AdamW"},
            "batch_size": 4,
            "epoch_limit": epochs,
            "seed": 42,
            "cpu_cores": 2.0,
            "ram_mb": 1536,
            "timeout_seconds": 180,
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
            "cpu_cores": 2.0,
            "memory_mb": 1536,
            "tmpfs_size_mb": 128,
            "timeout_seconds": 180,
        },
    }
    repo.jobs[job_id] = job
    finished = worker.process_job(job)
    assert finished["status"] == "succeeded", (finished.get("error_summary"), repo.logs[-15:])

    repo.runs[run_id] = {
        "id": run_id,
        "owner_id": "owner-1",
        "project_id": "proj-1",
        "experiment_id": "exp-audio",
        "config_version_id": "cfg-audio",
        "execution_job_id": job_id,
        "code_generation_version_id": "cv-audio",
        "architecture_version_id": "av-audio",
        "dataset_version_id": "dv-audio",
        "dataset_split_id": "sp-audio",
        "environment_id": "env-audio",
        "status": finished["status"],
    }
    arts = {a["relative_path"]: a for a in repo.list_artifacts("owner-1", job_id)}
    assert {"checkpoints/best_model.pt", "predictions.jsonl", "training_summary.json", "execution_manifest.json"} <= set(arts)

    pred_dl = exec_mgr.download_artifact("owner-1", job_id, arts["predictions.jsonl"]["id"])
    assert hashlib.sha256(pred_dl["content"]).hexdigest() == arts["predictions.jsonl"]["sha256"]
    pred_rows = [json.loads(line) for line in pred_dl["content"].decode("utf-8").splitlines() if line.strip()]
    man_dl = exec_mgr.download_artifact("owner-1", job_id, arts["execution_manifest.json"]["id"])
    man = json.loads(man_dl["content"].decode("utf-8"))
    sum_dl = exec_mgr.download_artifact("owner-1", job_id, arts["training_summary.json"]["id"])
    summary = json.loads(sum_dl["content"].decode("utf-8"))

    ev = eval_svc.evaluate_run(
        owner_id="owner-1",
        run_id=run_id,
        payload=EvaluationCreateInput(
            task_type=eval_task_type,
            split_name="validation",
            selected_metrics=metrics_list,
        ),
    )
    assert eval_svc.verify_evaluation("owner-1", ev["id"])["verified"] is True
    return {
        "split": split_data,
        "artifacts": arts,
        "predictions": pred_rows,
        "manifest": man,
        "summary": summary,
        "evaluation": ev,
        "metrics": {m["metric_name"]: m for m in ev["metrics"]},
    }


@pytest.mark.skipif(
    not REAL_SPEECH_ZIP.is_file() or not _docker_image_available(CACHED_IMAGE),
    reason="Real speech_dataset.zip or cached PyTorch Docker image unavailable",
)
def test_real_docker_audio_classification_e2e(tmp_path: Path) -> None:
    res = _execute_audio_docker_pipeline(
        tmp_path=tmp_path,
        task_type="audio_classification",
        eval_task_type="classification",
        metrics_list=["accuracy", "precision", "recall", "macro_f1", "weighted_f1", "confusion_matrix"],
        epochs=2,
    )
    val_ids = set(res["split"]["split_assignments"]["validation"])
    pred_ids = {r["sample_id"] for r in res["predictions"]}
    assert pred_ids == val_ids
    assert len(pred_ids) == 7
    assert pred_ids.isdisjoint(set(res["split"]["split_assignments"]["train"]))
    assert pred_ids.isdisjoint(set(res["split"]["split_assignments"]["test"]))
    assert all("speaker_id" in r and "probability_scores" in r and "confidence" in r for r in res["predictions"])
    assert res["manifest"]["artifact_checksums"]["predictions.jsonl"] == res["artifacts"]["predictions.jsonl"]["sha256"]
    assert {"accuracy", "precision", "recall", "macro_f1", "weighted_f1", "confusion_matrix"} <= set(res["metrics"])
    cm = res["metrics"]["confusion_matrix"]["details"]["matrix"]
    assert len(cm) == 7
    print("AUDIO_CLS_SUMMARY:", json.dumps({
        "group_counts": res["split"]["group_counts"],
        "accuracy": res["metrics"]["accuracy"]["metric_value"],
        "macro_f1": res["metrics"]["macro_f1"]["metric_value"],
        "weighted_f1": res["metrics"]["weighted_f1"]["metric_value"],
        "pred_sha256": res["artifacts"]["predictions.jsonl"]["sha256"][:16],
        "ckpt_bytes": res["artifacts"]["checkpoints/best_model.pt"]["size_bytes"],
    }))


@pytest.mark.skipif(
    not REAL_SPEECH_ZIP.is_file() or not _docker_image_available(CACHED_IMAGE),
    reason="Real speech_dataset.zip or cached PyTorch Docker image unavailable",
)
def test_real_docker_speech_recognition_ctc_e2e(tmp_path: Path) -> None:
    res = _execute_audio_docker_pipeline(
        tmp_path=tmp_path,
        task_type="speech_recognition",
        eval_task_type="speech_recognition",
        metrics_list=["wer", "cer", "substitution_count", "deletion_count", "insertion_count"],
        epochs=2,
    )
    val_ids = set(res["split"]["split_assignments"]["validation"])
    pred_ids = {r["sample_id"] for r in res["predictions"]}
    assert pred_ids == val_ids
    assert len(pred_ids) == 7
    assert pred_ids.isdisjoint(set(res["split"]["split_assignments"]["train"]))
    assert pred_ids.isdisjoint(set(res["split"]["split_assignments"]["test"]))
    assert all("speaker_id" in r and isinstance(r["prediction"], str) and isinstance(r["ground_truth"], str) for r in res["predictions"])
    assert res["manifest"]["artifact_checksums"]["predictions.jsonl"] == res["artifacts"]["predictions.jsonl"]["sha256"]
    assert {"wer", "cer", "substitution_count", "deletion_count", "insertion_count"} <= set(res["metrics"])
    assert 0.0 <= float(res["metrics"]["wer"]["metric_value"]) <= 5.0
    assert 0.0 <= float(res["metrics"]["cer"]["metric_value"]) <= 5.0
    print("AUDIO_ASR_SUMMARY:", json.dumps({
        "group_counts": res["split"]["group_counts"],
        "wer": res["metrics"]["wer"]["metric_value"],
        "cer": res["metrics"]["cer"]["metric_value"],
        "sub": res["metrics"]["substitution_count"]["metric_value"],
        "del": res["metrics"]["deletion_count"]["metric_value"],
        "ins": res["metrics"]["insertion_count"]["metric_value"],
        "pred_sha256": res["artifacts"]["predictions.jsonl"]["sha256"][:16],
        "ckpt_bytes": res["artifacts"]["checkpoints/best_model.pt"]["size_bytes"],
    }))
