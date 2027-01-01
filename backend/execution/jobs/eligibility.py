"""Pre-execution 17-point eligibility and provenance verification gate."""

from __future__ import annotations

import hashlib
from typing import Any

from adapters.persistence.postgres_execution import PostgresExecutionRepository
from execution.code_workspace.workspace_manifest import WorkspaceManifest
from execution.sandbox.base import SandboxExecutor
from execution.sandbox.docker_executor import SandboxRuntimeUnavailableError
from execution.sandbox.environment_preparer import parse_approved_requirements
from execution.sandbox.security_policy import build_security_policy
from execution.sandbox.synthetic_harness import is_synthetic_request
from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.frameworks import canonical_framework, frameworks_compatible
from research_core.schemas.execution import ExecutionRequestConfig


class ExecutionEligibilityError(ResearchInputValidationError):
    """Raised when an execution request violates any mandatory approval or integrity rule."""


def _verify_code_snapshot_integrity(code_version: dict[str, Any], entry_point: str | None) -> list[str]:
    """Check the snapshot against its manifest; entry_point None skips the entry check
    (the synthetic check runs the app's own script, which is not in the snapshot)."""
    manifest_raw = code_version.get("manifest") or {}
    files_snapshot = code_version.get("files_snapshot") or {}
    if not manifest_raw or not files_snapshot:
        raise ExecutionEligibilityError("Selected code generation version has no immutable snapshot or manifest.")

    try:
        manifest = WorkspaceManifest.model_validate(manifest_raw)
    except Exception as exc:
        raise ExecutionEligibilityError(f"Code generation version manifest is malformed: {exc}") from exc

    if not manifest.verify():
        raise ExecutionEligibilityError("Code generation version manifest SHA-256 verification failed.")

    if set(manifest.files.keys()) != set(files_snapshot.keys()):
        raise ExecutionEligibilityError("Code snapshot file list does not match immutable manifest entries.")

    for rel_path, content in files_snapshot.items():
        expected_sha = (manifest.files.get(rel_path) or {}).get("sha256")
        actual_sha = hashlib.sha256(str(content).encode("utf-8")).hexdigest()
        if not expected_sha or actual_sha != expected_sha:
            raise ExecutionEligibilityError(f"Checksum mismatch for snapshot file '{rel_path}'.")

    if entry_point is not None and entry_point not in files_snapshot:
        raise ExecutionEligibilityError(
            f"Requested entry_point '{entry_point}' does not exist in approved code version."
        )

    return sorted(files_snapshot.keys())


def validate_execution_eligibility(
    *,
    repo: PostgresExecutionRepository,
    owner_id: str,
    code_project_id: str,
    request: ExecutionRequestConfig,
    executor: SandboxExecutor,
    capabilities: dict[str, Any] | None = None,
    expected_project_id: str | None = None,
) -> dict[str, Any]:
    """Enforce all mandatory Phase 6 execution prerequisites; never silently substitute versions."""
    code_project = repo.get_code_project(owner_id, code_project_id)
    if code_project is None:
        raise AnalysisNotFoundError(f"Code project '{code_project_id}' not found.")

    project_id = code_project["project_id"]
    if expected_project_id and project_id != expected_project_id:
        raise ExecutionEligibilityError("Code project does not belong to the specified research project.")

    if code_project.get("review_status") != "approved":
        raise ExecutionEligibilityError("Code project must have review_status == 'approved' before execution.")

    code_version = repo.get_code_version(
        owner_id,
        code_project_id,
        version_id=request.code_generation_version_id,
        version_number=None if request.code_generation_version_id else code_project.get("current_version_number"),
    )
    if code_version is None:
        raise ExecutionEligibilityError("Selected code generation version does not exist or is not accessible.")
    if code_version.get("status") == "proposed" or not code_version.get("is_approved"):
        raise ExecutionEligibilityError("Selected code generation version is not approved for execution.")

    synthetic = is_synthetic_request(request)
    verified_files = _verify_code_snapshot_integrity(code_version, None if synthetic else request.entry_point)

    validation_report = code_version.get("validation_report") or {}
    if not validation_report.get("valid") or validation_report.get("errors"):
        raise ExecutionEligibilityError("Selected code generation version failed static validation.")

    model_design = repo.get_model_design(owner_id, code_project["model_design_id"])
    if model_design is None or model_design.get("review_status") != "approved":
        raise ExecutionEligibilityError("Associated model design must exist and be approved.")

    arch_ver_id = request.architecture_version_id or code_project.get("architecture_version_id")
    if not arch_ver_id:
        raise ExecutionEligibilityError("Approved architecture specification version is required.")
    arch_version = repo.get_architecture_version(owner_id, arch_ver_id)
    if arch_version is None or not arch_version.get("is_locked") or arch_version.get("review_status") != "approved":
        raise ExecutionEligibilityError("Architecture version must exist, be locked, and be approved.")

    # The synthetic check feeds the model random input, so it needs no dataset.
    # Every other run must name a locked dataset version and an approved split.
    dataset_version: dict[str, Any] | None = None
    dataset_split: dict[str, Any] | None = None
    if synthetic:
        if request.dataset_version_id:
            dataset_version = repo.get_dataset_version(owner_id, request.dataset_version_id)
            if dataset_version is None or dataset_version.get("project_id") != project_id:
                raise ExecutionEligibilityError("Dataset version not found or belongs to a different research project.")
            if not dataset_version.get("is_locked"):
                raise ExecutionEligibilityError("Selected dataset version must be immutable (is_locked=True).")
        if request.dataset_split_id:
            dataset_split = repo.get_dataset_split(owner_id, request.dataset_split_id)
            if dataset_split is None or dataset_split.get("project_id") != project_id:
                raise ExecutionEligibilityError("Dataset split not found or belongs to a different project.")
            if dataset_version and dataset_split.get("version_id") != dataset_version["id"]:
                raise ExecutionEligibilityError("Dataset split does not match the selected dataset version.")
            if dataset_split.get("status") != "approved" or not dataset_split.get("leakage_check_passed", True):
                raise ExecutionEligibilityError("Dataset split must be approved and pass leakage validation.")
    else:
        dataset_ver_id = request.dataset_version_id or code_project.get("dataset_version_id")
        if not dataset_ver_id:
            raise ExecutionEligibilityError(
                "This run needs your dataset. Upload it and create a split in step 5, then lock the plan."
            )
        dataset_version = repo.get_dataset_version(owner_id, dataset_ver_id)
        if dataset_version is None or dataset_version.get("project_id") != project_id:
            raise ExecutionEligibilityError("Dataset version not found or belongs to a different research project.")
        if not dataset_version.get("is_locked"):
            raise ExecutionEligibilityError("Selected dataset version must be immutable (is_locked=True).")

        if not request.dataset_split_id:
            raise ExecutionEligibilityError("Explicit approved dataset_split_id is required before execution.")
        dataset_split = repo.get_dataset_split(owner_id, request.dataset_split_id)
        if dataset_split is None or dataset_split.get("project_id") != project_id:
            raise ExecutionEligibilityError("Dataset split not found or belongs to a different project.")
        if dataset_split.get("version_id") != dataset_version["id"]:
            raise ExecutionEligibilityError("Dataset split does not match the selected dataset version.")
        if dataset_split.get("status") != "approved" or not dataset_split.get("leakage_check_passed", True):
            raise ExecutionEligibilityError("Dataset split must be approved and pass leakage validation.")

    methodology = repo.get_methodology(owner_id, code_project["methodology_id"])
    if methodology is None or methodology.get("project_id") != project_id:
        raise ExecutionEligibilityError("Associated research methodology must exist within the same project.")

    environment = repo.get_environment(owner_id, request.environment_id)
    if environment is None:
        raise ExecutionEligibilityError(f"Research environment '{request.environment_id}' not found.")
    if environment.get("project_id") and environment["project_id"] != project_id:
        raise ExecutionEligibilityError("Research environment belongs to a different research project.")
    if not environment.get("is_active"):
        raise ExecutionEligibilityError("Selected research environment has been deactivated.")
    if environment.get("validation_status") not in {"valid", "valid_with_warnings"}:
        raise ExecutionEligibilityError("Selected research environment has not passed validation.")

    cp_fw_raw = str(code_project.get("framework") or "").strip().lower()
    env_fw_raw = str(environment.get("framework") or "").strip().lower()
    cp_fw = canonical_framework(cp_fw_raw)
    env_fw = canonical_framework(env_fw_raw)
    if not frameworks_compatible(env_fw, cp_fw):
        raise ExecutionEligibilityError(
            f"Environment framework '{env_fw_raw}' ({env_fw}) is incompatible with code project framework '{cp_fw_raw}' ({cp_fw})."
        )

    req_txt = str((code_version.get("files_snapshot") or {}).get("requirements.txt") or "")
    approved_packages = parse_approved_requirements(
        req_txt,
        dependency_policy=request.dependency_policy,
    )

    policy = build_security_policy(request)

    if request.gpu_requested and not request.gpu_confirmed:
        raise ExecutionEligibilityError(
            "GPU execution requires explicit gpu_confirmed=True confirmation."
        )

    caps = capabilities if capabilities is not None else executor.detect_capabilities()
    if caps.get("sandbox_enabled_in_config") is False:
        raise SandboxRuntimeUnavailableError(
            "Sandbox execution is disabled by configuration (SANDBOX_EXECUTION_ENABLED=false). "
            "Enable it on the backend host before submitting execution jobs."
        )
    if not caps.get("overall_available"):
        reasons = "; ".join(caps.get("missing_requirements") or ["Sandbox container runtime unavailable."])
        raise SandboxRuntimeUnavailableError(f"Execution rejected: {reasons}")
    if request.gpu_requested and not caps.get("gpu_container_supported"):
        raise SandboxRuntimeUnavailableError(
            "GPU container passthrough is unavailable; refusing to silently fall back to CPU."
        )

    provenance = {
        "code_project_id": code_project["id"],
        "code_generation_version_id": code_version["id"],
        "code_version_number": code_version["version_number"],
        "manifest_sha256": (code_version.get("manifest") or {}).get("manifest_sha256"),
        "verified_file_count": len(verified_files),
        "execution_type": "synthetic" if synthetic else "training",
        "architecture_version_id": arch_version["id"],
        "dataset_version_id": dataset_version["id"] if dataset_version else None,
        "dataset_sha256": dataset_version["sha256"] if dataset_version else None,
        "dataset_split_id": dataset_split["id"] if dataset_split else None,
        "methodology_id": methodology["id"],
        "methodology_version": methodology.get("version"),
        "environment_id": environment["id"],
        "framework": cp_fw,
        "approved_packages": approved_packages,
        "capabilities_snapshot": {
            "runtime_version": caps.get("runtime_version"),
            "linux_containers_supported": caps.get("linux_containers_supported"),
            "gpu_container_supported": caps.get("gpu_container_supported"),
        },
    }

    return {
        "code_project": code_project,
        "code_version": code_version,
        "model_design": model_design,
        "architecture_version": arch_version,
        "dataset_version": dataset_version,
        "dataset_split": dataset_split,
        "methodology": methodology,
        "environment": environment,
        "security_policy": policy,
        "capabilities": caps,
        "provenance": provenance,
    }
