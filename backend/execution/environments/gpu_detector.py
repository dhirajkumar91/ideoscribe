"""Read-only GPU and CUDA detection independent of PyTorch."""

from __future__ import annotations

import importlib
import importlib.util
import shutil
import subprocess
from typing import Any, Callable


def _probe_nvidia_smi(
    *,
    which_fn: Callable[[str], str | None],
    run_fn: Callable[..., Any],
) -> tuple[list[dict[str, Any]], str | None]:
    exe = which_fn("nvidia-smi")
    if not exe:
        return [], None
    try:
        proc = run_fn(
            [
                exe,
                "--query-gpu=index,name,memory.total,memory.free,memory.used,utilization.gpu,driver_version",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return [], None
    except Exception:  # noqa: BLE001
        return [], None

    gpus: list[dict[str, Any]] = []
    driver_version: str | None = None
    for line in proc.stdout.strip().splitlines():
        parts = [part.strip() for part in line.split(",")]
        if len(parts) < 5:
            continue
        idx_raw, model, total_mb_raw, free_mb_raw, used_mb_raw = parts[:5]
        util_raw = parts[5] if len(parts) > 5 else None
        drv = parts[6] if len(parts) > 6 else None
        if drv:
            driver_version = drv

        def _num(val: str | None) -> float | None:
            if not val or val.upper() in {"N/A", "[N/A]", "[NOT SUPPORTED]"}:
                return None
            try:
                return float(val)
            except ValueError:
                return None

        total_mb = _num(total_mb_raw)
        free_mb = _num(free_mb_raw)
        used_mb = _num(used_mb_raw)
        util_pct = _num(util_raw)
        gpus.append({
            "index": int(idx_raw) if idx_raw.isdigit() else len(gpus),
            "model": model,
            "total_vram_mb": total_mb,
            "available_vram_mb": free_mb,
            "used_vram_mb": used_mb,
            "utilization_percent": util_pct,
            "driver_version": drv,
        })
    return gpus, driver_version


def _probe_cuda_runtime(
    *,
    which_fn: Callable[[str], str | None],
    run_fn: Callable[..., Any],
) -> str | None:
    nvcc = which_fn("nvcc")
    if not nvcc:
        return None
    try:
        proc = run_fn([nvcc, "--version"], capture_output=True, text=True, timeout=5, check=False)
        if proc.returncode != 0:
            return None
        for token in proc.stdout.split():
            if token.startswith("V") and any(ch.isdigit() for ch in token):
                return token.lstrip("V").rstrip(",")
    except Exception:  # noqa: BLE001
        return None
    return None


def _probe_torch_cuda(find_spec_fn: Callable[[str], Any]) -> dict[str, Any]:
    if find_spec_fn("torch") is None:
        return {
            "torch_installed": False,
            "cuda_available": False,
            "cuda_version": None,
            "device_count": 0,
            "devices": [],
        }
    try:
        torch = importlib.import_module("torch")
        cuda_mod = getattr(torch, "cuda", None)
        cuda_ok = bool(cuda_mod and cuda_mod.is_available())
        cuda_ver = getattr(getattr(torch, "version", None), "cuda", None)
        count = int(cuda_mod.device_count()) if (cuda_ok and cuda_mod) else 0
        devices = [cuda_mod.get_device_name(i) for i in range(count)] if (cuda_ok and cuda_mod) else []
        return {
            "torch_installed": True,
            "cuda_available": cuda_ok,
            "cuda_version": str(cuda_ver) if cuda_ver else None,
            "device_count": count,
            "devices": devices,
        }
    except Exception:  # noqa: BLE001
        return {
            "torch_installed": True,
            "cuda_available": False,
            "cuda_version": None,
            "device_count": 0,
            "devices": [],
        }


def detect_gpus(
    *,
    which_fn: Callable[[str], str | None] = shutil.which,
    run_fn: Callable[..., Any] = subprocess.run,
    find_spec_fn: Callable[[str], Any] = importlib.util.find_spec,
    torch_probe_fn: Callable[[], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Detect NVIDIA hardware, CUDA runtime availability, and CPU fallback state."""
    nvidia_gpus, driver_version = _probe_nvidia_smi(which_fn=which_fn, run_fn=run_fn)
    nvcc_version = _probe_cuda_runtime(which_fn=which_fn, run_fn=run_fn)
    torch_cuda = torch_probe_fn() if torch_probe_fn is not None else _probe_torch_cuda(find_spec_fn)

    cuda_runtime_available = bool(nvcc_version or torch_cuda.get("cuda_available"))
    cuda_version = torch_cuda.get("cuda_version") or nvcc_version

    # Do not assume CUDA is usable merely because an NVIDIA GPU is present.
    usable_gpu = bool(nvidia_gpus and cuda_runtime_available) or bool(torch_cuda.get("cuda_available"))

    return {
        "nvidia_gpu_detected": bool(nvidia_gpus),
        "gpu_count": len(nvidia_gpus),
        "gpus": nvidia_gpus,
        "driver_version": driver_version,
        "cuda_runtime_version": nvcc_version,
        "cuda_version": cuda_version,
        "cuda_available": usable_gpu,
        "pytorch_cuda": torch_cuda,
        "cpu_fallback_available": True,
        "recommended_device": "cuda" if usable_gpu else "cpu",
    }
