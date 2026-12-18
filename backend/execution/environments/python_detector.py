"""Read-only Python interpreter, virtualenv, and package compatibility detection."""

from __future__ import annotations

import importlib.metadata
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from packaging.version import InvalidVersion, Version

_DEFAULT_INSPECTED_PACKAGES = (
    "numpy",
    "scipy",
    "pandas",
    "scikit-learn",
    "torch",
    "tensorflow",
    "jax",
    "pydantic",
    "sqlalchemy",
    "psutil",
    "langgraph",
)

_SAFE_VERSION_SCRIPT = (
    "import json, platform, sys; "
    "print(json.dumps({'executable': sys.executable, 'version': platform.python_version(), "
    "'is_virtualenv': sys.prefix != getattr(sys, 'base_prefix', sys.prefix)}))"
)


def _probe_interpreter(
    executable: str,
    run_fn: Callable[..., Any],
) -> dict[str, Any] | None:
    path = Path(executable)
    if not path.is_file():
        return None
    if os.path.normcase(str(path.resolve())) == os.path.normcase(str(Path(sys.executable).resolve())):
        return {
            "executable": str(path.resolve()),
            "version": platform.python_version(),
            "is_current": True,
            "is_virtualenv": sys.prefix != getattr(sys, "base_prefix", sys.prefix),
        }
    try:
        completed = run_fn(
            [str(path), "-c", _SAFE_VERSION_SCRIPT],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if completed.returncode != 0 or not completed.stdout.strip():
            return None
        info = json.loads(completed.stdout.strip().splitlines()[-1])
        return {
            "executable": info.get("executable") or str(path),
            "version": info.get("version") or "unknown",
            "is_current": False,
            "is_virtualenv": bool(info.get("is_virtualenv", False)),
        }
    except Exception:  # noqa: BLE001
        return None


def _installed_packages_map() -> dict[str, str]:
    packages: dict[str, str] = {}
    for dist in importlib.metadata.distributions():
        name = (dist.metadata.get("Name") or "").strip().lower()
        if name and name not in packages:
            packages[name] = str(dist.version)
    return packages


def check_package_compatibility(
    required_packages: dict[str, str] | list[str] | None,
    installed_packages: dict[str, str],
) -> dict[str, Any]:
    """Compare required package specs against installed distributions without modifying the env."""
    missing: list[str] = []
    incompatible: list[dict[str, str]] = []
    satisfied: list[dict[str, str]] = []

    if isinstance(required_packages, list):
        requirements = {pkg.strip().lower(): "" for pkg in required_packages if pkg and pkg.strip()}
    elif isinstance(required_packages, dict):
        requirements = {k.strip().lower(): str(v or "").strip() for k, v in required_packages.items() if k and k.strip()}
    else:
        requirements = {}

    for pkg_name, spec_str in requirements.items():
        installed_version = installed_packages.get(pkg_name)
        if not installed_version:
            missing.append(f"{pkg_name}{spec_str}" if spec_str else pkg_name)
            continue
        if spec_str:
            try:
                spec = SpecifierSet(spec_str)
                ver = Version(installed_version)
                if ver not in spec:
                    incompatible.append({
                        "package": pkg_name,
                        "installed": installed_version,
                        "required": spec_str,
                    })
                    continue
            except (InvalidSpecifier, InvalidVersion):
                pass
        satisfied.append({
            "package": pkg_name,
            "installed": installed_version,
            "required": spec_str or "*",
        })

    return {
        "satisfied": satisfied,
        "missing": missing,
        "incompatible": incompatible,
    }


def detect_python_environment(
    *,
    required_packages: dict[str, str] | list[str] | None = None,
    candidate_executables: list[str] | None = None,
    which_fn: Callable[[str], str | None] = shutil.which,
    run_fn: Callable[..., Any] = subprocess.run,
    packages_provider: Callable[[], dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Inspect Python interpreters, virtualenv state, key packages, and dependency compatibility."""
    installed = packages_provider() if packages_provider is not None else _installed_packages_map()

    raw_candidates = [sys.executable]
    for cmd in ("python", "python3", "python3.13", "python3.12", "python3.11"):
        found = which_fn(cmd)
        if found:
            raw_candidates.append(found)
    for extra in candidate_executables or []:
        if extra:
            raw_candidates.append(extra)

    seen_paths: set[str] = set()
    interpreters: list[dict[str, Any]] = []
    for candidate in raw_candidates:
        resolved = os.path.normcase(str(Path(candidate).expanduser()))
        if resolved in seen_paths:
            continue
        seen_paths.add(resolved)
        probed = _probe_interpreter(candidate, run_fn)
        if probed:
            interpreters.append(probed)

    is_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
    venv_name = Path(sys.prefix).name if is_venv else None

    key_packages = {
        pkg: installed[pkg]
        for pkg in _DEFAULT_INSPECTED_PACKAGES
        if pkg in installed
    }
    compatibility = check_package_compatibility(required_packages, installed)

    return {
        "current_executable": str(Path(sys.executable).resolve()),
        "current_version": platform.python_version(),
        "is_virtualenv": is_venv,
        "virtualenv_name": venv_name,
        "virtualenv_active_env": bool(os.getenv("VIRTUAL_ENV") or os.getenv("CONDA_PREFIX")),
        "interpreters": interpreters,
        "installed_package_count": len(installed),
        "key_packages": key_packages,
        "compatibility": compatibility,
    }
