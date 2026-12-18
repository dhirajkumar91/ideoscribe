"""Environment validation returning structured passed checks, warnings, errors, and recommendations."""

from __future__ import annotations

from typing import Any

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version

from execution.environments.python_detector import check_package_compatibility

_BYTES_PER_GB = 1024 ** 3


def validate_environment_config(
    *,
    machine: dict[str, Any],
    python_env: dict[str, Any],
    frameworks: dict[str, dict[str, Any]],
    gpu: dict[str, Any],
    storage: dict[str, Any],
    requested_framework: str | None = None,
    requested_device: str = "cpu",
    min_disk_gb: float = 2.0,
    required_python_spec: str | None = None,
    required_packages: dict[str, str] | list[str] | None = None,
) -> dict[str, Any]:
    """Validate proposed compute, framework, Python, and storage setup without mutating state."""
    passed_checks: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    errors: list[dict[str, str]] = []
    recommendations: list[str] = []

    # 1. Python version check
    py_ver_str = str(python_env.get("current_version") or machine.get("python_version") or "0.0.0")
    if required_python_spec:
        try:
            spec = SpecifierSet(required_python_spec)
            if Version(py_ver_str) in spec:
                passed_checks.append({
                    "check": "python_version",
                    "detail": f"Python {py_ver_str} satisfies {required_python_spec}.",
                })
            else:
                errors.append({
                    "code": "python_version_incompatible",
                    "detail": f"Python {py_ver_str} does not satisfy required constraint '{required_python_spec}'.",
                })
                recommendations.append(f"Use a Python interpreter matching '{required_python_spec}'.")
        except (InvalidSpecifier, InvalidVersion):
            warnings.append({
                "code": "python_spec_unparseable",
                "detail": f"Could not parse Python version constraint '{required_python_spec}'.",
            })
    else:
        passed_checks.append({
            "check": "python_version",
            "detail": f"Detected Python {py_ver_str}.",
        })

    if not python_env.get("is_virtualenv"):
        warnings.append({
            "code": "system_python_active",
            "detail": "Running outside an isolated virtual environment.",
        })
        recommendations.append("Use a dedicated virtualenv or conda environment per research project.")
    else:
        passed_checks.append({
            "check": "virtualenv",
            "detail": f"Isolated virtual environment active ({python_env.get('virtualenv_name') or 'venv'}).",
        })

    # 2. Required dependencies check
    if required_packages:
        compat = python_env.get("compatibility")
        if compat is None:
            installed_map = {k.lower(): v for k, v in (python_env.get("key_packages") or {}).items()}
            compat = check_package_compatibility(required_packages, installed_map)
        missing = compat.get("missing") or []
        incompatible = compat.get("incompatible") or []
        if not missing and not incompatible:
            passed_checks.append({
                "check": "python_dependencies",
                "detail": "All requested Python package requirements are satisfied.",
            })
        if missing:
            errors.append({
                "code": "missing_dependencies",
                "detail": f"Missing required packages: {', '.join(missing)}.",
            })
            recommendations.append(f"Install required packages manually in your active environment: {', '.join(missing)}.")
        for mismatch in incompatible:
            errors.append({
                "code": "incompatible_dependency_version",
                "detail": (
                    f"Package '{mismatch['package']}' version {mismatch['installed']} "
                    f"does not match '{mismatch['required']}'."
                ),
            })

    # 3. Framework check
    req_fw = (requested_framework or "").strip().lower()
    fw_alias = {"pytorch": "torch", "torch": "torch", "tensorflow": "tensorflow", "tf": "tensorflow", "jax": "jax"}.get(req_fw, req_fw)
    if fw_alias and fw_alias not in {"none", "python", "numpy"}:
        fw_info = frameworks.get(fw_alias)
        if not fw_info or not fw_info.get("installed"):
            errors.append({
                "code": "framework_missing",
                "detail": f"Requested framework '{requested_framework}' is not installed.",
            })
            recommendations.append(f"Install '{fw_alias}' inside the target Python environment or switch framework.")
        else:
            passed_checks.append({
                "check": "framework_available",
                "detail": f"{fw_alias} {fw_info.get('version') or 'unknown'} is installed.",
            })
    else:
        installed_list = [name for name, info in frameworks.items() if info.get("installed")]
        if installed_list:
            passed_checks.append({
                "check": "frameworks_inspected",
                "detail": f"Available frameworks: {', '.join(installed_list)}.",
            })
        else:
            warnings.append({
                "code": "no_dl_framework_installed",
                "detail": "No deep-learning framework (PyTorch/TensorFlow/JAX) is installed; pure-Python/NumPy CPU execution remains usable.",
            })

    # 4. Compute device / GPU / CUDA check (CPU fallback is always valid when requested!)
    req_dev = (requested_device or "cpu").strip().lower()
    cuda_ok = bool(gpu.get("cuda_available"))
    nvidia_detected = bool(gpu.get("nvidia_gpu_detected"))

    if req_dev in {"cuda", "gpu", "auto"}:
        if cuda_ok:
            passed_checks.append({
                "check": "gpu_compute",
                "detail": f"CUDA GPU acceleration is available (CUDA {gpu.get('cuda_version') or 'detected'}).",
            })
        elif req_dev in {"cuda", "gpu"}:
            reason = (
                "NVIDIA GPU hardware was detected, but CUDA runtime / framework GPU support is unavailable."
                if nvidia_detected
                else "No compatible NVIDIA GPU / CUDA runtime is available on this machine."
            )
            errors.append({"code": "requested_gpu_unavailable", "detail": reason})
            recommendations.append("Switch compute device_type to 'cpu' or configure NVIDIA drivers and CUDA runtime.")
        else:
            warnings.append({
                "code": "cuda_unavailable_using_cpu",
                "detail": "GPU/CUDA unavailable; environment will fall back to CPU execution.",
            })
            passed_checks.append({
                "check": "cpu_fallback",
                "detail": f"CPU execution ready ({machine.get('logical_cores', 1)} logical cores).",
            })
    else:
        passed_checks.append({
            "check": "cpu_compute",
            "detail": f"CPU-only configuration validated ({machine.get('logical_cores', 1)} logical cores).",
        })
        if nvidia_detected and not cuda_ok:
            warnings.append({
                "code": "cuda_unavailable",
                "detail": "NVIDIA GPU detected without working CUDA runtime; CPU execution selected.",
            })

    # 5. Storage path safety, isolation, writability & disk space
    storage_paths = storage.get("paths") or {}
    if not storage.get("isolated", True):
        for issue in storage.get("isolation_issues") or []:
            errors.append({"code": "storage_isolation_violation", "detail": issue})

    unsafe_roles = [role for role, info in storage_paths.items() if not info.get("safe")]
    if unsafe_roles:
        errors.append({
            "code": "unsafe_storage_path",
            "detail": f"Unsafe or invalid storage path(s): {', '.join(unsafe_roles)}.",
        })
    else:
        passed_checks.append({
            "check": "storage_path_safety",
            "detail": "All configured storage paths pass traversal and system-root checks.",
        })

    non_writable = [
        role for role in ("dataset_storage", "checkpoints", "experiment_logs", "experiment_artifacts")
        if role in storage_paths and not storage_paths[role].get("writable")
    ]
    if non_writable:
        errors.append({
            "code": "storage_not_writable",
            "detail": f"Required storage directory is not writable: {', '.join(non_writable)}.",
        })
        recommendations.append("Configure writable project directories under the user storage root.")
    elif storage_paths:
        passed_checks.append({
            "check": "storage_permissions",
            "detail": "Required dataset, checkpoint, log, and artifact paths are writable.",
        })

    required_bytes = max(0.0, float(min_disk_gb)) * _BYTES_PER_GB
    dataset_free = (storage_paths.get("dataset_storage") or {}).get("available_bytes")
    disk_free = dataset_free if dataset_free is not None else int(machine.get("disk_available_bytes") or 0)
    if required_bytes > 0 and disk_free < required_bytes:
        free_gb = round(disk_free / _BYTES_PER_GB, 2)
        errors.append({
            "code": "insufficient_disk_space",
            "detail": f"Available disk space ({free_gb} GB) is below required minimum ({min_disk_gb} GB).",
        })
        recommendations.append("Free disk space or point dataset/checkpoint storage to a larger volume.")
    else:
        free_gb = round(disk_free / _BYTES_PER_GB, 2)
        passed_checks.append({
            "check": "disk_space",
            "detail": f"Available disk space ({free_gb} GB) meets threshold ({min_disk_gb} GB).",
        })

    valid = len(errors) == 0
    if not valid:
        status = "invalid"
    elif warnings:
        status = "valid_with_warnings"
    else:
        status = "valid"

    return {
        "valid": valid,
        "status": status,
        "passed_checks": passed_checks,
        "warnings": warnings,
        "errors": errors,
        "recommendations": list(dict.fromkeys(recommendations)),
    }
