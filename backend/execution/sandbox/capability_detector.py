"""Docker/container runtime capability detector independent of host GPU presence."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, Callable

from research_core.config import PlatformSettings


def detect_sandbox_capabilities(
    *,
    which_fn: Callable[[str], str | None] = shutil.which,
    run_fn: Callable[..., Any] = subprocess.run,
) -> dict[str, Any]:
    """Detect runtime CLI, daemon reachability, Linux containers, security support, and GPU runtime."""
    settings = PlatformSettings.from_env()
    docker_exe = which_fn("docker")
    missing_requirements: list[str] = []

    try:
        storage_root = settings.storage.experiment_artifacts_dir
        check_target = storage_root if storage_root.exists() else Path.cwd()
        available_storage_bytes = int(shutil.disk_usage(check_target).free)
    except OSError:
        available_storage_bytes = 0

    if not docker_exe:
        missing_requirements.append("Docker CLI ('docker') is not installed or not on PATH.")
        return {
            "runtime_name": "docker",
            "runtime_installed": False,
            "daemon_reachable": False,
            "runtime_version": None,
            "linux_containers_supported": False,
            "gpu_container_supported": False,
            "supported_isolation_features": [],
            "available_storage_bytes": available_storage_bytes,
            "sandbox_enabled_in_config": settings.sandbox.enabled,
            "missing_requirements": missing_requirements,
            "overall_available": False,
        }

    daemon_reachable = False
    runtime_version: str | None = None
    os_type = ""
    gpu_container_supported = False
    isolation_features: list[str] = []

    try:
        info_proc = run_fn(
            [docker_exe, "info", "--format", "{{json .}}"],
            capture_output=True,
            text=True,
            # Docker Desktop can take well over 5 s to answer when busy.
            timeout=30,
            check=False,
        )
        if info_proc.returncode == 0 and info_proc.stdout.strip():
            daemon_reachable = True
            info = json.loads(info_proc.stdout.strip())
            runtime_version = str(info.get("ServerVersion") or "").strip() or None
            os_type = str(info.get("OSType") or "").strip().lower()
            runtimes = info.get("Runtimes") or {}
            gpu_container_supported = bool(isinstance(runtimes, dict) and "nvidia" in runtimes)
            if os_type == "linux":
                isolation_features.extend([
                    "non_root_user",
                    "network_none",
                    "cap_drop_all",
                    "no_new_privileges",
                    "read_only_root_fs",
                    "pids_limit",
                    "memory_limit",
                    "cpu_limit",
                ])
        else:
            err_hint = (info_proc.stderr or info_proc.stdout or "daemon unreachable").strip().splitlines()[0]
            missing_requirements.append(f"Docker daemon unreachable: {err_hint[:200]}")
    except Exception as exc:  # noqa: BLE001
        missing_requirements.append(f"Failed inspecting Docker daemon: {type(exc).__name__}")

    linux_ok = bool(daemon_reachable and os_type == "linux")
    if daemon_reachable and not linux_ok:
        missing_requirements.append(
            f"Docker daemon OSType is '{os_type or 'unknown'}'; Linux containers are required for security isolation."
        )

    return {
        "runtime_name": "docker",
        "runtime_installed": True,
        "daemon_reachable": daemon_reachable,
        "runtime_version": runtime_version,
        "linux_containers_supported": linux_ok,
        "gpu_container_supported": gpu_container_supported,
        "supported_isolation_features": isolation_features,
        "available_storage_bytes": available_storage_bytes,
        "sandbox_enabled_in_config": settings.sandbox.enabled,
        "missing_requirements": missing_requirements,
        "overall_available": bool(daemon_reachable and linux_ok),
    }
