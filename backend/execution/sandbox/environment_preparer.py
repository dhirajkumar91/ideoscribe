"""Controlled, credential-free execution environment image preparation service."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from execution.sandbox.base import SandboxExecutor
from research_core.exceptions import ResearchInputValidationError
from research_core.frameworks import canonical_framework

# Strictly allowlisted reproducible base images (researchers cannot supply arbitrary images)
APPROVED_BASE_IMAGES: dict[str, dict[str, str]] = {
    "pytorch": {
        "cpu": "python:3.11-slim",
        "gpu": "pytorch/pytorch:2.4.1-cuda12.1-cudnn9-runtime",
    },
    "tensorflow": {
        "cpu": "python:3.11-slim",
        "gpu": "tensorflow/tensorflow:2.16.1-gpu",
    },
    "jax": {
        "cpu": "python:3.11-slim",
        "gpu": "python:3.11-slim",
    },
    "none": {
        "cpu": "python:3.11-slim",
        "gpu": "python:3.11-slim",
    },
}

_BLOCKED_REQUIREMENT_MARKERS = ("git+", "http://", "https://", "file://", "-e ", "--index-url", "--extra-index-url")


def resolve_approved_base_image(*, framework: str, gpu_requested: bool) -> str:
    fw = canonical_framework(framework or "pytorch")
    if fw not in APPROVED_BASE_IMAGES:
        raise ResearchInputValidationError(f"Unsupported execution framework '{framework}'.")
    tier = "gpu" if gpu_requested else "cpu"
    return APPROVED_BASE_IMAGES[fw][tier]


def parse_approved_requirements(
    requirements_txt: str,
    *,
    dependency_policy: str = "locked_approved_only",
) -> list[str]:
    """Screen requirements lines so unapproved VCS/URL/editable installs never reach image preparation."""
    approved: list[str] = []
    for raw_line in (requirements_txt or "").splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        lower = line.lower()
        if any(marker in lower for marker in _BLOCKED_REQUIREMENT_MARKERS):
            raise ResearchInputValidationError(
                f"Dependency line '{line}' is rejected by sandbox dependency policy."
            )
        if dependency_policy == "base_image_only":
            continue
        approved.append(line)
    return approved


def compute_environment_cache_key(
    *,
    environment_id: str,
    base_image: str,
    approved_packages: list[str],
) -> str:
    payload = json.dumps(
        {
            "environment_id": environment_id,
            "base_image": base_image,
            "packages": sorted(approved_packages),
        },
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def prepare_execution_environment(
    *,
    executor: SandboxExecutor,
    environment: dict[str, Any],
    framework: str,
    requirements_txt: str,
    dependency_policy: str,
    gpu_requested: bool,
    cached_image: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve approved image + dependencies cleanly, reusing cached builds when available."""
    fw_canon = canonical_framework(framework) or "pytorch"
    base_image = resolve_approved_base_image(framework=fw_canon, gpu_requested=gpu_requested)
    approved_deps = parse_approved_requirements(requirements_txt, dependency_policy=dependency_policy)
    dep_hash = compute_environment_cache_key(
        environment_id=str(environment["id"]),
        base_image=base_image,
        approved_packages=approved_deps,
    )
    if cached_image and cached_image.get("dependency_hash") == dep_hash and cached_image.get("image_tag"):
        return {
            "cache_hit": True,
            "base_image": base_image,
            "image_tag": cached_image["image_tag"],
            "image_digest": cached_image.get("image_digest") or "cached",
            "dependency_hash": dep_hash,
            "dependency_lock": approved_deps,
            "prep_log": f"Reused cached environment image {cached_image['image_tag']}.",
        }

    tag = f"topicdoc-exec-{fw_canon}:{dep_hash[:12]}"
    prepared = executor.prepare_environment(
        image_spec={
            "base_image": base_image,
            "image_tag": tag,
            "packages": approved_deps,
            "dependency_policy": dependency_policy,
        }
    )
    return {
        "cache_hit": False,
        "base_image": base_image,
        "image_tag": prepared.get("image_tag") or tag,
        "image_digest": prepared.get("image_digest") or "unverified",
        "dependency_hash": dep_hash,
        "dependency_lock": approved_deps,
        "prep_log": prepared.get("prep_log") or f"Prepared controlled image {tag}.",
    }
