"""Read-only ML framework detection without installing or mutating packages."""

from __future__ import annotations

import importlib
import importlib.metadata
import importlib.util
from typing import Any, Callable


def _inspect_framework(
    package_name: str,
    *,
    find_spec_fn: Callable[[str], Any],
    import_fn: Callable[[str], Any],
    version_fn: Callable[[str], str],
    gpu_summary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    spec = find_spec_fn(package_name)
    if spec is None:
        return {
            "name": package_name,
            "installed": False,
            "status": "unavailable",
            "version": None,
            "python_compatible": True,
            "gpu_available": False,
            "cuda_available": False,
            "cuda_version": None,
            "devices": [],
            "notes": f"{package_name} is not installed in this Python environment.",
        }

    version: str | None = None
    try:
        version = version_fn(package_name)
    except importlib.metadata.PackageNotFoundError:
        version = None

    devices: list[str] = ["cpu"]
    gpu_ok = False
    cuda_ok = False
    cuda_ver: str | None = None
    note = "Available on CPU."

    try:
        mod = import_fn(package_name)
        version = version or getattr(mod, "__version__", None)
        if package_name == "torch":
            cuda_mod = getattr(mod, "cuda", None)
            cuda_ok = bool(cuda_mod and cuda_mod.is_available())
            cuda_ver = getattr(getattr(mod, "version", None), "cuda", None)
            if cuda_ok and cuda_mod:
                gpu_ok = True
                devices = [cuda_mod.get_device_name(i) for i in range(int(cuda_mod.device_count()))] + ["cpu"]
                note = "PyTorch CUDA acceleration available."
            elif gpu_summary and gpu_summary.get("nvidia_gpu_detected"):
                note = "PyTorch installed without active CUDA runtime; using CPU."
        elif package_name == "tensorflow":
            config_mod = getattr(mod, "config", None)
            gpus = config_mod.list_physical_devices("GPU") if config_mod else []
            gpu_ok = bool(gpus)
            cuda_ok = gpu_ok
            if gpu_ok:
                devices = [getattr(d, "name", "GPU") for d in gpus] + ["cpu"]
                note = "TensorFlow GPU device(s) detected."
        elif package_name == "jax":
            try:
                jax_devices = mod.devices()
            except Exception:  # noqa: BLE001
                jax_devices = []
            platforms = [str(getattr(d, "platform", "cpu")) for d in jax_devices]
            gpu_ok = any(p in {"gpu", "cuda"} for p in platforms)
            cuda_ok = gpu_ok
            if jax_devices:
                devices = [str(d) for d in jax_devices]
                if gpu_ok:
                    note = "JAX GPU device(s) detected."
    except Exception as exc:  # noqa: BLE001
        note = f"{package_name} metadata present, runtime import reported {type(exc).__name__}."

    return {
        "name": package_name,
        "installed": True,
        "status": "available",
        "version": str(version) if version else "unknown",
        "python_compatible": True,
        "gpu_available": gpu_ok,
        "cuda_available": cuda_ok,
        "cuda_version": str(cuda_ver) if cuda_ver else None,
        "devices": devices,
        "notes": note,
    }


def detect_frameworks(
    *,
    find_spec_fn: Callable[[str], Any] = importlib.util.find_spec,
    import_fn: Callable[[str], Any] = importlib.import_module,
    version_fn: Callable[[str], str] = importlib.metadata.version,
    gpu_summary: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any]]:
    """Inspect PyTorch, TensorFlow, and JAX without raising on missing frameworks."""
    return {
        name: _inspect_framework(
            name,
            find_spec_fn=find_spec_fn,
            import_fn=import_fn,
            version_fn=version_fn,
            gpu_summary=gpu_summary,
        )
        for name in ("torch", "tensorflow", "jax")
    }
