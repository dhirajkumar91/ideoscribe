"""Read-only machine hardware and OS detection."""

from __future__ import annotations

import os
import platform
import shutil
import sys
from pathlib import Path
from typing import Any

import psutil


def _detect_cpu_model() -> str:
    processor = (platform.processor() or "").strip()
    if processor:
        return processor
    uname_proc = (platform.uname().processor or platform.uname().machine or "").strip()
    return uname_proc or "unknown"


def detect_machine(target_disk_path: str | Path | None = None) -> dict[str, Any]:
    """Return a read-only hardware and OS snapshot without assuming GPU hardware."""
    vm = psutil.virtual_memory()
    disk_target = Path(target_disk_path).expanduser() if target_disk_path else Path.cwd()
    if not disk_target.exists():
        # Walk up to an existing ancestor to inspect volume capacity safely without mutating the FS.
        for parent in [disk_target, *disk_target.parents]:
            if parent.exists():
                disk_target = parent
                break
        else:
            disk_target = Path.cwd()

    usage = shutil.disk_usage(disk_target)

    return {
        "os_name": platform.system(),
        "os_version": platform.version(),
        "os_release": platform.release(),
        "architecture": platform.machine(),
        "cpu_model": _detect_cpu_model(),
        "physical_cores": psutil.cpu_count(logical=False),
        "logical_cores": psutil.cpu_count(logical=True) or os.cpu_count() or 1,
        "total_ram_bytes": int(vm.total),
        "available_ram_bytes": int(vm.available),
        "disk_path_checked": str(disk_target.resolve()),
        "disk_total_bytes": int(usage.total),
        "disk_available_bytes": int(usage.free),
        "python_executable": sys.executable,
        "python_version": platform.python_version(),
    }
