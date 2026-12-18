"""Read-only point-in-time system and GPU resource usage snapshot."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import psutil

from execution.environments.gpu_detector import detect_gpus


def snapshot_resources(disk_path: str | Path | None = None) -> dict[str, Any]:
    """Capture a single read-only resource usage snapshot without background polling."""
    vm = psutil.virtual_memory()
    disk_target = Path(disk_path).expanduser() if disk_path else Path.cwd()
    if not disk_target.exists():
        disk_target = Path.cwd()
    disk = shutil.disk_usage(disk_target)
    cpu_pct = float(psutil.cpu_percent(interval=None))

    gpu_report = detect_gpus()
    gpu_metrics = [
        {
            "index": gpu.get("index"),
            "model": gpu.get("model"),
            "utilization_percent": gpu.get("utilization_percent"),
            "used_vram_mb": gpu.get("used_vram_mb"),
            "total_vram_mb": gpu.get("total_vram_mb"),
        }
        for gpu in gpu_report.get("gpus") or []
    ]

    return {
        "cpu_usage_percent": cpu_pct,
        "ram_total_bytes": int(vm.total),
        "ram_used_bytes": int(vm.used),
        "ram_available_bytes": int(vm.available),
        "ram_usage_percent": float(vm.percent),
        "disk_path": str(disk_target.resolve()),
        "disk_total_bytes": int(disk.total),
        "disk_used_bytes": int(disk.used),
        "disk_free_bytes": int(disk.free),
        "disk_usage_percent": round((disk.used / disk.total) * 100.0, 2) if disk.total else 0.0,
        "gpu_available": bool(gpu_report.get("nvidia_gpu_detected")),
        "gpus": gpu_metrics,
    }
