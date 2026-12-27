"""Fail-closed Docker sandbox executor (importable when Docker is absent; never runs code locally)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from execution.sandbox.base import SandboxExecutor, SandboxRunResult, SandboxSpec
from execution.sandbox.capability_detector import detect_sandbox_capabilities
from execution.sandbox.environment_preparer import APPROVED_BASE_IMAGES
from execution.sandbox.resource_sampler import sample_execution_resources
from execution.sandbox.security_policy import (
    SecurityPolicyViolationError,
    validate_sandbox_runtime_inputs,
)
from research_core.exceptions import ResearchCoreError

# On the plain Python (CPU) image, "pip install torch" fetches the CUDA build with
# ~2.5 GB of NVIDIA libraries that a CPU container cannot use. The CPU-only wheels
# (~200 MB) come from PyTorch's own index; their "+cpu" versions rank above the
# same PyPI versions, so pip picks them while other packages still come from PyPI.
_CPU_IMAGES = {tiers["cpu"] for tiers in APPROVED_BASE_IMAGES.values()}
_TORCH_CPU_INDEX = "--index-url https://download.pytorch.org/whl/cpu --extra-index-url https://pypi.org/simple"


def _build_timeout_seconds() -> int:
    """How long the one-time image build may take: it downloads the framework."""
    try:
        return max(120, int(os.getenv("EXECUTION_IMAGE_BUILD_TIMEOUT_SECONDS", "1800")))
    except ValueError:
        return 1800


class SandboxRuntimeUnavailableError(ResearchCoreError):
    """Raised when Docker/Linux container runtime or requested GPU passthrough is unavailable."""


def _allowed_base_images_flat() -> set[str]:
    return {img for tier_map in APPROVED_BASE_IMAGES.values() for img in tier_map.values()}


class DockerSandboxExecutor(SandboxExecutor):
    """Subprocess CLI driver for strictly hardened non-root Linux containers."""

    def __init__(
        self,
        *,
        allowed_roots: list[Path],
        which_fn: Callable[[str], str | None] = shutil.which,
        run_fn: Callable[..., Any] = subprocess.run,
    ) -> None:
        self._allowed_roots = [Path(r).expanduser().resolve() for r in allowed_roots]
        self._which = which_fn
        self._run = run_fn

    def detect_capabilities(self) -> dict[str, Any]:
        return detect_sandbox_capabilities(which_fn=self._which, run_fn=self._run)

    def _require_docker_exe(self) -> str:
        caps = self.detect_capabilities()
        if not caps.get("overall_available"):
            reasons = "; ".join(caps.get("missing_requirements") or ["Docker Linux runtime unavailable."])
            raise SandboxRuntimeUnavailableError(f"Sandbox runtime unavailable: {reasons}")
        exe = self._which("docker")
        if not exe:
            raise SandboxRuntimeUnavailableError("Docker CLI not found on PATH.")
        return exe

    def prepare_environment(
        self,
        *,
        image_spec: dict[str, Any],
        timeout_seconds: int | None = None,
    ) -> dict[str, Any]:
        base_image = str(image_spec.get("base_image") or "").strip()
        if base_image not in _allowed_base_images_flat():
            raise SecurityPolicyViolationError(f"Unauthorized base image rejected: '{base_image}'.")
        exe = self._require_docker_exe()
        tag = str(image_spec.get("image_tag") or "").strip()
        packages = list(image_spec.get("packages") or [])
        uses_torch_cpu = base_image in _CPU_IMAGES and any(
            str(pkg).strip().lower().startswith("torch") for pkg in packages
        )

        with tempfile.TemporaryDirectory(prefix="td_env_build_") as build_dir:
            df_lines = [f"FROM {base_image}", "WORKDIR /workspace"]
            if packages:
                req_path = Path(build_dir) / "requirements.lock.txt"
                req_path.write_text("\n".join(packages) + "\n", encoding="utf-8")
                df_lines.extend([
                    "COPY requirements.lock.txt /tmp/requirements.lock.txt",
                    "RUN pip install --no-cache-dir "
                    + (f"{_TORCH_CPU_INDEX} " if uses_torch_cpu else "")
                    + "-r /tmp/requirements.lock.txt && rm -f /tmp/requirements.lock.txt",
                ])
            (Path(build_dir) / "Dockerfile").write_text("\n".join(df_lines) + "\n", encoding="utf-8")

            build_proc = self._run(
                [exe, "build", "--no-cache", "-t", tag, str(build_dir)],
                capture_output=True,
                text=True,
                timeout=timeout_seconds or _build_timeout_seconds(),
                check=False,
            )
            if build_proc.returncode != 0:
                raise ResearchCoreError(f"Environment image build failed: {(build_proc.stderr or build_proc.stdout)[:300]}")

        inspect_proc = self._run(
            [exe, "image", "inspect", "--format", "{{.Id}}", tag],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        digest = (inspect_proc.stdout or "").strip() if inspect_proc.returncode == 0 else "built"
        return {"image_tag": tag, "image_digest": digest, "prep_log": f"Built image {tag} ({digest[:24]})."}

    def build_create_argv(self, docker_exe: str, spec: SandboxSpec) -> list[str]:
        """Construct fixed-argv `docker create` command cleanly from validated policy & mounts."""
        mounts = [
            (spec.code_mount.host_path, spec.code_mount.container_path, spec.code_mount.read_only),
            (spec.output_mount.host_path, spec.output_mount.container_path, spec.output_mount.read_only),
        ]
        if spec.dataset_mount is not None:
            mounts.append((spec.dataset_mount.host_path, spec.dataset_mount.container_path, spec.dataset_mount.read_only))

        validate_sandbox_runtime_inputs(
            policy=spec.security_policy,
            mounts=mounts,
            allowed_roots=self._allowed_roots,
            env_vars=spec.env_vars,
        )

        p = spec.security_policy
        argv = [
            docker_exe,
            "create",
            "--user",
            f"{p.uid}:{p.gid}",
            "--network",
            "none",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--pids-limit",
            str(p.pids_limit),
            "--cpus",
            f"{p.cpu_cores:.2f}",
            "--memory",
            f"{p.memory_mb}m",
            "--memory-swap",
            f"{p.memory_mb}m",
            "--workdir",
            spec.working_dir,
        ]
        if p.read_only_root_fs:
            argv.append("--read-only")
            argv.extend(["--tmpfs", f"/tmp:rw,noexec,nosuid,size={p.tmpfs_size_mb}m"])

        if spec.gpu_enabled:
            argv.extend(["--gpus", "all"])

        for host_path, cont_path, ro in mounts:
            bind_spec = f"type=bind,source={host_path},target={cont_path}"
            if ro:
                bind_spec += ",readonly"
            argv.extend(["--mount", bind_spec])

        for env_key, env_val in sorted(spec.env_vars.items()):
            argv.extend(["-e", f"{env_key}={env_val}"])

        argv.append(spec.image_ref)
        argv.extend(spec.command)
        return argv

    def create_sandbox(self, spec: SandboxSpec) -> str:
        caps = self.detect_capabilities()
        if not caps.get("overall_available"):
            reasons = "; ".join(caps.get("missing_requirements") or ["Docker Linux runtime unavailable."])
            raise SandboxRuntimeUnavailableError(f"Sandbox runtime unavailable: {reasons}")
        if spec.gpu_enabled and not caps.get("gpu_container_supported"):
            raise SandboxRuntimeUnavailableError("GPU container passthrough requested but Docker NVIDIA runtime is unavailable.")
        docker_exe = self._which("docker")
        if not docker_exe:
            raise SandboxRuntimeUnavailableError("Docker CLI not found.")

        argv = self.build_create_argv(docker_exe, spec)
        proc = self._run(argv, capture_output=True, text=True, timeout=30, check=False)
        if proc.returncode != 0 or not proc.stdout.strip():
            raise ResearchCoreError(f"Sandbox container creation failed: {(proc.stderr or proc.stdout)[:300]}")
        return proc.stdout.strip().splitlines()[-1].strip()

    def poll_resources(self, sandbox_id: str, *, policy: Any) -> dict[str, Any]:
        docker_exe = self._which("docker")
        usage: dict[str, Any] = {}
        if docker_exe and sandbox_id:
            try:
                proc = self._run(
                    [docker_exe, "stats", "--no-stream", "--format", "{{json .}}", sandbox_id],
                    capture_output=True,
                    text=True,
                    timeout=5,
                    check=False,
                )
                if proc.returncode == 0 and proc.stdout.strip():
                    raw = json.loads(proc.stdout.strip().splitlines()[0])
                    usage["cpu_percent"] = raw.get("CPUPerc")
                    usage["memory_used_mb"] = raw.get("MemUsage")
                    usage["pids"] = raw.get("PIDs")
            except Exception:  # noqa: BLE001
                pass
        return sample_execution_resources(policy=policy, container_stats=usage)

    def run_sandbox(
        self,
        *,
        sandbox_id: str,
        spec: SandboxSpec,
        is_cancelled: Callable[[], bool] | None = None,
        on_log_chunk: Callable[[str, str], None] | None = None,
        on_resource_sample: Callable[[dict[str, Any]], None] | None = None,
    ) -> SandboxRunResult:
        docker_exe = self._require_docker_exe()
        started = time.monotonic()
        start_proc = self._run([docker_exe, "start", sandbox_id], capture_output=True, text=True, timeout=15, check=False)
        if start_proc.returncode != 0:
            return SandboxRunResult(
                sandbox_id=sandbox_id,
                exit_code=start_proc.returncode,
                status="failed",
                failure_category="sandbox_creation_failed",
                error_summary=(start_proc.stderr or start_proc.stdout or "Failed to start container.")[:400],
            )

        samples: list[dict[str, Any]] = []
        status_out = "running"
        failure_cat: str | None = None
        err_msg: str | None = None
        exit_code: int | None = None

        while True:
            if is_cancelled and is_cancelled():
                self.cancel_sandbox(sandbox_id)
                status_out = "cancelled"
                failure_cat = "user_cancelled"
                err_msg = "Execution cancelled by user."
                break
            elapsed = time.monotonic() - started
            if elapsed > spec.security_policy.timeout_seconds:
                self.cancel_sandbox(sandbox_id)
                status_out = "timed_out"
                failure_cat = "execution_timeout"
                err_msg = f"Execution exceeded timeout of {spec.security_policy.timeout_seconds}s."
                break

            insp = self._run(
                [docker_exe, "inspect", "--format", "{{.State.Running}}|{{.State.ExitCode}}|{{.State.OOMKilled}}", sandbox_id],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            sample = self.poll_resources(sandbox_id, policy=spec.security_policy)
            samples.append(sample)
            if on_resource_sample:
                on_resource_sample(sample)

            if insp.returncode == 0 and "|" in insp.stdout:
                parts = insp.stdout.strip().split("|")
                running = parts[0].strip().lower() == "true"
                exit_code = int(parts[1]) if len(parts) > 1 and parts[1].strip().lstrip("-").isdigit() else None
                oom = len(parts) > 2 and parts[2].strip().lower() == "true"
                if not running:
                    if oom:
                        status_out = "failed"
                        failure_cat = "resource_limit_exceeded"
                        err_msg = "Container exceeded configured memory limit (OOMKilled)."
                    elif exit_code == 0:
                        status_out = "succeeded"
                    else:
                        status_out = "failed"
                        failure_cat = "process_failed"
                        err_msg = f"Workload exited with non-zero code {exit_code}."
                    break
            time.sleep(0.25)

        logs_proc = self._run([docker_exe, "logs", sandbox_id], capture_output=True, text=True, timeout=15, check=False)
        stdout_text = logs_proc.stdout or ""
        stderr_text = logs_proc.stderr or ""
        if on_log_chunk:
            if stdout_text:
                on_log_chunk("stdout", stdout_text)
            if stderr_text:
                on_log_chunk("stderr", stderr_text)

        return SandboxRunResult(
            sandbox_id=sandbox_id,
            exit_code=exit_code,
            status=status_out,
            failure_category=failure_cat,
            error_summary=err_msg,
            duration_seconds=round(time.monotonic() - started, 3),
            stdout=stdout_text,
            stderr=stderr_text,
            resource_samples=samples,
        )

    def cancel_sandbox(self, sandbox_id: str) -> bool:
        docker_exe = self._which("docker")
        if not docker_exe or not sandbox_id:
            return False
        proc = self._run([docker_exe, "stop", "-t", "2", sandbox_id], capture_output=True, text=True, timeout=10, check=False)
        return proc.returncode == 0

    def cleanup_sandbox(self, sandbox_id: str | None) -> None:
        docker_exe = self._which("docker")
        if not docker_exe or not sandbox_id:
            return
        self._run([docker_exe, "rm", "-f", sandbox_id], capture_output=True, text=True, timeout=10, check=False)
