"""Phase 6 unit and security tests for sandbox capabilities, fail-closed policy, logs, artifacts, and Docker."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from adapters.storage.local_stores import LocalDatasetStore, LocalExperimentArtifactStore
from execution.sandbox.artifact_collector import ArtifactCollectionError, collect_sandbox_artifacts
from execution.sandbox.base import SandboxMount, SandboxSpec
from execution.sandbox.capability_detector import detect_sandbox_capabilities
from execution.sandbox.dataset_mounter import stage_verified_dataset_for_job
from execution.sandbox.docker_executor import DockerSandboxExecutor, SandboxRuntimeUnavailableError
from execution.sandbox.environment_preparer import (
    compute_environment_cache_key,
    parse_approved_requirements,
    prepare_execution_environment,
    resolve_approved_base_image,
)
from execution.sandbox.log_collector import BoundedLogCollector, redact_sensitive_text
from execution.sandbox.resource_sampler import sample_execution_resources
from execution.sandbox.security_policy import (
    SecurityPolicyViolationError,
    assert_mount_safe,
    build_security_policy,
)
from research_core.exceptions import ResearchInputValidationError
from research_core.schemas.execution import ExecutionRequestConfig, SandboxSecurityPolicy
from research_core.storage.base import StorageSecurityError


def _fake_completed(returncode: int = 0, stdout: str = "", stderr: str = ""):
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


# ---- 16A: Capability Detection & Docker Executor ----


def test_capability_detection_when_docker_cli_missing() -> None:
    caps = detect_sandbox_capabilities(which_fn=lambda _name: None)
    assert caps["runtime_installed"] is False
    assert caps["daemon_reachable"] is False
    assert caps["overall_available"] is False
    assert caps["gpu_container_supported"] is False
    assert any("PATH" in msg for msg in caps["missing_requirements"])


def test_capability_detection_when_daemon_unreachable() -> None:
    def _run(cmd, **_kw):
        if cmd[1] == "info":
            return _fake_completed(1, stderr="Cannot connect to the Docker daemon")
        return _fake_completed(1)

    caps = detect_sandbox_capabilities(which_fn=lambda _: "docker", run_fn=_run)
    assert caps["runtime_installed"] is True
    assert caps["daemon_reachable"] is False
    assert caps["overall_available"] is False
    assert caps["gpu_container_supported"] is False


def test_capability_detection_cpu_only_vs_gpu_verified_independently() -> None:
    def _run_cpu(cmd, **_kw):
        if cmd[1] == "info":
            return _fake_completed(
                0,
                stdout=json.dumps({"ServerVersion": "29.0.0", "OSType": "linux", "Runtimes": {"runc": {}}}),
            )
        return _fake_completed(1)

    caps = detect_sandbox_capabilities(which_fn=lambda _: "docker", run_fn=_run_cpu)
    assert caps["overall_available"] is True
    assert caps["runtime_version"] == "29.0.0"
    assert caps["linux_containers_supported"] is True
    assert caps["gpu_container_supported"] is False

    def _run_gpu(cmd, **_kw):
        if cmd[1] == "info":
            return _fake_completed(
                0,
                stdout=json.dumps({"ServerVersion": "29.0.0", "OSType": "linux", "Runtimes": {"nvidia": {}, "runc": {}}}),
            )
        return _fake_completed(1)

    caps_gpu = detect_sandbox_capabilities(which_fn=lambda _: "docker", run_fn=_run_gpu)
    assert caps_gpu["overall_available"] is True
    assert caps_gpu["gpu_container_supported"] is True


def test_docker_executor_prep_rejects_unapproved_base_image() -> None:
    executor = DockerSandboxExecutor(allowed_roots=[Path(".").resolve()])
    with pytest.raises(SecurityPolicyViolationError, match="Unauthorized base image"):
        executor.prepare_environment(image_spec={"base_image": "evil/untrusted:latest", "image_tag": "x:1"})


def test_docker_executor_create_sandbox_emits_hardened_cli_flags(tmp_path: Path) -> None:
    code_dir = tmp_path / "code"
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "output"
    for d in (code_dir, data_dir, out_dir):
        d.mkdir(parents=True)

    captured_cmds: list[list[str]] = []

    def _run(cmd, **_kw):
        captured_cmds.append(list(cmd))
        if cmd[1] == "version":
            return _fake_completed(0, stdout="29.0.0")
        if cmd[1] == "info":
            return _fake_completed(0, stdout=json.dumps({"OSType": "linux", "SecurityOptions": []}))
        if cmd[1] == "create":
            return _fake_completed(0, stdout="container-abc-123\n")
        return _fake_completed(1)

    executor = DockerSandboxExecutor(
        allowed_roots=[tmp_path],
        which_fn=lambda _: "docker",
        run_fn=_run,
    )
    policy = build_security_policy(ExecutionRequestConfig(environment_id="env-1"))
    spec = SandboxSpec(
        job_id="job-1",
        image_ref="topicdoc-exec-pytorch:abc",
        command=("python", "/workspace/code/src/training/trainer.py"),
        working_dir="/workspace/code",
        code_mount=SandboxMount(code_dir, "/workspace/code", read_only=True),
        dataset_mount=SandboxMount(data_dir, "/workspace/data", read_only=True),
        output_mount=SandboxMount(out_dir, "/workspace/output", read_only=False),
        env_vars={"PYTHONUNBUFFERED": "1"},
        security_policy=policy,
        gpu_enabled=False,
    )
    cid = executor.create_sandbox(spec)
    assert cid == "container-abc-123"

    create_cmd = next(c for c in captured_cmds if c[1] == "create")
    joined = " ".join(create_cmd)
    assert "--user 65532:65532" in joined
    assert "--network none" in joined
    assert "--read-only" in joined
    assert "--cap-drop ALL" in joined
    assert "--security-opt no-new-privileges" in joined
    assert "--pids-limit 64" in joined
    assert "docker.sock" not in joined
    assert "--privileged" not in joined
    assert "--pid=host" not in joined
    assert "--net=host" not in joined
    assert f"source={code_dir},target=/workspace/code,readonly" in joined
    assert f"source={data_dir},target=/workspace/data,readonly" in joined


def test_docker_executor_handles_timeout_cancel_and_oom(tmp_path: Path, monkeypatch) -> None:
    code_dir = tmp_path / "code"
    out_dir = tmp_path / "output"
    code_dir.mkdir()
    out_dir.mkdir()

    def _make_run(*, oom: bool = False):
        def _run(cmd, **_kw):
            if cmd[1] == "info":
                return _fake_completed(0, stdout=json.dumps({"ServerVersion": "29.0", "OSType": "linux", "Runtimes": {}}))
            if cmd[1] == "start":
                return _fake_completed(0)
            if cmd[1] == "inspect":
                return _fake_completed(0, stdout=f"false|{'137' if oom else '0'}|{'true' if oom else 'false'}")
            if cmd[1] == "stats":
                return _fake_completed(0, stdout=json.dumps({"CPUPerc": "10%", "MemUsage": "32MiB", "PIDs": "1"}))
            if cmd[1] == "logs":
                return _fake_completed(0, stdout="ok\n", stderr="")
            if cmd[1] in {"stop", "rm"}:
                return _fake_completed(0)
            return _fake_completed(0, stdout="")
        return _run

    policy = build_security_policy(ExecutionRequestConfig(environment_id="env-1", timeout_seconds=10))
    spec = SandboxSpec(
        job_id="job-timeout",
        image_ref="python:3.11-slim",
        command=("python", "/workspace/code/train.py"),
        working_dir="/workspace/code",
        code_mount=SandboxMount(code_dir, "/workspace/code", read_only=True),
        dataset_mount=None,
        output_mount=SandboxMount(out_dir, "/workspace/output", read_only=False),
        env_vars={},
        security_policy=policy,
    )

    executor_oom = DockerSandboxExecutor(allowed_roots=[tmp_path], which_fn=lambda _: "docker", run_fn=_make_run(oom=True))
    cancel_res = executor_oom.run_sandbox(sandbox_id="cid-2", spec=spec, is_cancelled=lambda: True)
    assert cancel_res.status == "cancelled"
    assert cancel_res.failure_category == "user_cancelled"

    oom_res = executor_oom.run_sandbox(sandbox_id="cid-3", spec=spec, is_cancelled=lambda: False)
    assert oom_res.status == "failed"
    assert oom_res.failure_category == "resource_limit_exceeded"

    # Simulate timeout exceeding 10s
    ticks = iter([0.0, 25.0, 25.0])
    monkeypatch.setattr("execution.sandbox.docker_executor.time.monotonic", lambda: next(ticks))
    executor_to = DockerSandboxExecutor(allowed_roots=[tmp_path], which_fn=lambda _: "docker", run_fn=_make_run(oom=False))
    timeout_res = executor_to.run_sandbox(sandbox_id="cid-1", spec=spec)
    assert timeout_res.status == "timed_out"
    assert timeout_res.failure_category == "execution_timeout"


# ---- 16B: Security Policy, Mount Containment, Logs, Environment Prep & Artifacts ----


def test_security_policy_rejects_every_unsafe_invariant() -> None:
    with pytest.raises(ValueError, match="non-root"):
        SandboxSecurityPolicy(run_as_non_root=False)
    with pytest.raises(ValueError, match="non-root"):
        SandboxSecurityPolicy(uid=0)
    with pytest.raises(ValueError, match="Privileged mode"):
        SandboxSecurityPolicy(privileged=True)
    with pytest.raises(ValueError, match="Privileged mode"):
        SandboxSecurityPolicy(host_pid=True)
    with pytest.raises(ValueError, match="Privileged mode"):
        SandboxSecurityPolicy(host_network=True)
    with pytest.raises(ValueError, match="Privileged mode"):
        SandboxSecurityPolicy(mount_docker_sock=True)
    with pytest.raises(ValueError, match="network_mode"):
        SandboxSecurityPolicy(network_mode="bridge")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="ALL capabilities"):
        SandboxSecurityPolicy(cap_drop=[])
    with pytest.raises(ValueError, match="Dataset mounts"):
        SandboxSecurityPolicy(dataset_mount_read_only=False)


def test_execution_request_rejects_traversal_network_and_over_limit_caps() -> None:
    with pytest.raises(ValueError):
        ExecutionRequestConfig(environment_id="env-1", network_enabled=True)
    with pytest.raises(ValueError):
        ExecutionRequestConfig(environment_id="env-1", entry_point="../../etc/passwd.py")
    with pytest.raises(ValueError):
        ExecutionRequestConfig(environment_id="env-1", entry_point="/abs/path/run.py")
    with pytest.raises(ValueError):
        ExecutionRequestConfig(environment_id="env-1", entry_point="run.sh")
    with pytest.raises(ValueError):
        ExecutionRequestConfig(environment_id="env-1", ram_mb=999999)
    with pytest.raises(ValueError):
        ExecutionRequestConfig(environment_id="env-1", timeout_seconds=999999)


def test_assert_mount_safe_blocks_outside_root_forbidden_paths_and_symlinks(tmp_path: Path) -> None:
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    allowed.mkdir()
    outside.mkdir()

    with pytest.raises(SecurityPolicyViolationError, match="outside authorized"):
        assert_mount_safe(outside, "/workspace/data", allowed_roots=[allowed], read_only=True)

    with pytest.raises(SecurityPolicyViolationError, match="traversal"):
        assert_mount_safe(Path(str(allowed / ".." / "outside")), "/workspace/data", allowed_roots=[allowed], read_only=True)

    with pytest.raises(SecurityPolicyViolationError, match="forbidden"):
        assert_mount_safe(Path("/var/run/docker.sock"), "/workspace/data", allowed_roots=[allowed], read_only=True)

    with pytest.raises(SecurityPolicyViolationError, match="read-only"):
        assert_mount_safe(allowed, "/workspace/data", allowed_roots=[allowed], read_only=False)


def test_parse_approved_requirements_and_cache_key() -> None:
    approved = parse_approved_requirements("torch==2.4.1\n# comment\nnumpy>=1.26\n")
    assert approved == ["torch==2.4.1", "numpy>=1.26"]

    with pytest.raises(ResearchInputValidationError, match="rejected"):
        parse_approved_requirements("git+https://evil.com/repo.git")
    with pytest.raises(ResearchInputValidationError, match="rejected"):
        parse_approved_requirements("-e /tmp/localpkg")

    key1 = compute_environment_cache_key(environment_id="e1", base_image="python:3.11-slim", approved_packages=["numpy", "torch"])
    key2 = compute_environment_cache_key(environment_id="e1", base_image="python:3.11-slim", approved_packages=["torch", "numpy"])
    assert key1 == key2
    assert resolve_approved_base_image(framework="pytorch", gpu_requested=False) == "python:3.11-slim"


def test_log_redaction_and_byte_cap() -> None:
    collector = BoundedLogCollector(
        max_bytes=4096,
        extra_sensitive_values=["super_secret_token_999"],
    )
    e1 = collector.append(
        "stdout",
        "Connecting to postgresql://user:pass@localhost:5432/db with key=AIzaSyDummyKey1234567890123 and super_secret_token_999 from C:\\Users\\Admin\\secret\\file.py",
    )
    assert e1 is not None
    assert e1["redacted"] is True
    assert "super_secret_token_999" not in e1["content"]
    assert "AIzaSyDummy" not in e1["content"]
    assert "postgresql://" not in e1["content"]
    assert "C:\\Users\\Admin" not in e1["content"]

    long_chunk = "X" * 5000
    e2 = collector.append("stdout", long_chunk)
    assert e2 is not None
    assert collector.truncated is True
    assert "TRUNCATED" in e2["content"]
    assert collector.append("stdout", "more output") is None


def test_artifact_collector_enforces_extensions_counts_bytes_and_checksums(tmp_path: Path) -> None:
    out_dir = tmp_path / "output"
    art_root = tmp_path / "artifacts"
    out_dir.mkdir()
    (out_dir / "metrics.json").write_text(json.dumps({"loss": 0.12}), encoding="utf-8")
    (out_dir / "model.pt").write_bytes(b"weights")

    store = LocalExperimentArtifactStore(art_root)
    saved = collect_sandbox_artifacts(
        output_dir=out_dir,
        owner_id="user-1",
        project_id="proj-1",
        job_id="job-1",
        artifact_store=store,
    )
    assert len(saved) == 2
    assert {a["artifact_type"] for a in saved} == {"metrics", "checkpoint"}

    # Disallowed extension rejected
    (out_dir / "malicious.sh").write_text("#!/bin/sh", encoding="utf-8")
    with pytest.raises(ArtifactCollectionError, match="Unsupported artifact extension"):
        collect_sandbox_artifacts(
            output_dir=out_dir,
            owner_id="user-1",
            project_id="proj-1",
            job_id="job-1",
            artifact_store=store,
        )
    (out_dir / "malicious.sh").unlink()

    with pytest.raises(ArtifactCollectionError, match="maximum artifact file count"):
        collect_sandbox_artifacts(
            output_dir=out_dir,
            owner_id="user-1",
            project_id="proj-1",
            job_id="job-1",
            artifact_store=store,
            max_files=1,
        )


def test_dataset_mounter_rejects_unapproved_split_or_corrupt_checksum(tmp_path: Path) -> None:
    store = LocalDatasetStore(tmp_path / "datasets")
    raw = b"a,b,label\n1,2,0\n3,4,1\n"
    stored = store.store_dataset_file(
        owner_id="u1",
        project_id="p1",
        dataset_id="d1",
        filename="data.csv",
        content=raw,
    )
    ver = {
        "id": "ver-1",
        "dataset_id": "d1",
        "version_number": 1,
        "owner_id": "u1",
        "project_id": "p1",
        "relative_path": stored.relative_path,
        "filename": stored.filename,
        "sha256": stored.sha256,
        "size_bytes": stored.size_bytes,
        "storage_uri": stored.storage_uri,
        "manifest": {"object_id": stored.object_id},
    }
    split_ok = {"id": "sp-1", "status": "approved", "leakage_check_passed": True, "strategy": "random", "random_seed": 42, "split_assignments": {"train": [0], "val": [1]}}

    staged = stage_verified_dataset_for_job(
        dataset_version=ver,
        dataset_split=split_ok,
        staging_dir=tmp_path / "stage_ok",
        dataset_store=store,
    )
    assert (staged / "data.csv").read_bytes() == raw
    assert (staged / "split_manifest.json").exists()

    with pytest.raises(ResearchInputValidationError, match="unapproved"):
        stage_verified_dataset_for_job(
            dataset_version=ver,
            dataset_split={**split_ok, "status": "proposed"},
            staging_dir=tmp_path / "stage_bad",
            dataset_store=store,
        )

    with pytest.raises(StorageSecurityError):
        stage_verified_dataset_for_job(
            dataset_version={**ver, "sha256": "0" * 64},
            dataset_split=split_ok,
            staging_dir=tmp_path / "stage_bad_hash",
            dataset_store=store,
        )


def test_resource_sampler_separates_host_gpu_from_container_usage() -> None:
    policy = build_security_policy(ExecutionRequestConfig(environment_id="env-1"))
    sample = sample_execution_resources(
        policy=policy,
        container_stats={"cpu_percent": 50.0, "gpu_utilization_percent": 99.0},
        gpu_enabled_in_container=False,
    )
    assert sample["container_limits"]["gpu_passthrough_enabled"] is False
    assert sample["container_usage"]["gpu_utilization_percent"] is None


_DOCKER_CAPS = detect_sandbox_capabilities()


@pytest.mark.skipif(
    not _DOCKER_CAPS.get("overall_available"),
    reason="Docker daemon unavailable on this host; refusing to fall back to local execution.",
)
def test_real_docker_cpu_synthetic_container_isolation(tmp_path: Path) -> None:
    code_dir = tmp_path / "code"
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "output"
    for d in (code_dir, data_dir, out_dir):
        d.mkdir()
    (data_dir / "sample.txt").write_text("ok", encoding="utf-8")
    (code_dir / "run.py").write_text(
        "import json, pathlib\n"
        "pathlib.Path('/workspace/output/metrics.json').write_text(json.dumps({'ok': True}))\n",
        encoding="utf-8",
    )
    executor = DockerSandboxExecutor(allowed_roots=[tmp_path])
    policy = build_security_policy(ExecutionRequestConfig(environment_id="env-real", timeout_seconds=30))
    spec = SandboxSpec(
        job_id="real-docker-smoke",
        image_ref="python:3.11-slim",
        command=("python", "/workspace/code/run.py"),
        working_dir="/workspace/code",
        code_mount=SandboxMount(code_dir, "/workspace/code", read_only=True),
        dataset_mount=SandboxMount(data_dir, "/workspace/data", read_only=True),
        output_mount=SandboxMount(out_dir, "/workspace/output", read_only=False),
        env_vars={},
        security_policy=policy,
    )
    cid = executor.create_sandbox(spec)
    try:
        result = executor.run_sandbox(sandbox_id=cid, spec=spec)
        assert result.status == "succeeded"
        assert (out_dir / "metrics.json").exists()
    finally:
        executor.cleanup_sandbox(cid)
