"""Reproducibility manifest construction, domain status breakdown, and honest verification."""

from __future__ import annotations

from typing import Any

from research_core.services.experiment_tracking.experiment_config import compute_canonical_sha256

_HONEST_REPRODUCIBILITY_LIMITATIONS = [
    "Fingerprint verifies identity of captured metadata and input checksums only.",
    "Hardware nondeterminism, floating-point kernel variance, external GPU driver differences, and OS scheduling are not guaranteed deterministic across machines.",
    "True runtime repeatability requires executing the recorded container image digest under matching hardware accelerators and software kernels.",
]


def build_reproducibility_manifest(
    *,
    experiment: dict[str, Any],
    config_version: dict[str, Any],
    run: dict[str, Any],
    execution_job: dict[str, Any],
    code_version: dict[str, Any] | None,
    dataset_version: dict[str, Any] | None,
    dataset_split: dict[str, Any] | None,
    environment: dict[str, Any] | None,
    artifacts: list[dict[str, Any]],
    metrics: list[dict[str, Any]],
) -> dict[str, Any]:
    cfg = config_version.get("configuration_json") or {}
    exec_prov = execution_job.get("execution_provenance") or {}
    out_manifest = execution_job.get("output_manifest") or {}

    code_manifest_files = ((code_version or {}).get("manifest") or {}).get("files") or {}
    source_checksums = {
        path: meta.get("sha256")
        for path, meta in sorted(code_manifest_files.items())
        if isinstance(meta, dict)
    }
    split_checksum = compute_canonical_sha256(
        {
            "split_id": (dataset_split or {}).get("id") or cfg.get("dataset_split_id"),
            "strategy": (dataset_split or {}).get("strategy"),
            "random_seed": (dataset_split or {}).get("random_seed"),
            "split_assignments": (dataset_split or {}).get("split_assignments") or {},
        }
    )

    research_prov = {
        "project_id": experiment["project_id"],
        "hypothesis_id": cfg.get("hypothesis_id"),
        "solution_design_id": cfg.get("solution_design_id"),
        "methodology_id": cfg.get("methodology_id"),
        "methodology_version": config_version.get("methodology_version"),
    }
    model_prov = {
        "model_design_id": cfg.get("model_design_id"),
        "architecture_version_id": cfg.get("architecture_version_id"),
        "framework": cfg.get("framework"),
        "code_project_id": cfg.get("code_project_id"),
        "code_generation_version_id": cfg.get("code_generation_version_id"),
        "manifest_sha256": ((code_version or {}).get("manifest") or {}).get("manifest_sha256"),
        "source_file_checksums": source_checksums,
    }
    dataset_prov = {
        "dataset_id": (dataset_version or {}).get("dataset_id"),
        "dataset_version_id": cfg.get("dataset_version_id"),
        "dataset_sha256": (dataset_version or {}).get("sha256"),
        "dataset_manifest_checksum": compute_canonical_sha256((dataset_version or {}).get("manifest") or {}),
        "dataset_split_id": cfg.get("dataset_split_id"),
        "split_manifest_checksum": split_checksum,
        "split_strategy": (dataset_split or {}).get("strategy"),
        "seed": (dataset_split or {}).get("random_seed"),
        "data_preprocessing_config": cfg.get("training_config", {}).get("preprocessing") or {},
    }
    env_prov = {
        "environment_id": cfg.get("environment_id"),
        "operating_system": (environment or {}).get("operating_system"),
        "python_version": (environment or {}).get("python_version"),
        "framework": (environment or {}).get("framework"),
        "framework_version": (environment or {}).get("framework_version"),
        "compute_provider": (environment or {}).get("compute_provider"),
        "device_type": (environment or {}).get("device_type"),
        "dependency_lock": exec_prov.get("approved_packages") or [],
        "container_image_tag": out_manifest.get("image_tag"),
        "container_image_digest": out_manifest.get("image_digest"),
        "runtime_capabilities": exec_prov.get("capabilities_snapshot") or {},
    }
    execution_prov = {
        "execution_job_id": execution_job["id"],
        "execution_config": execution_job.get("execution_config") or {},
        "random_seed": cfg.get("random_seed"),
        "resource_limits": execution_job.get("resource_policy") or {},
        "started_at": execution_job.get("started_at"),
        "finished_at": execution_job.get("finished_at"),
        "status": execution_job.get("status"),
        "exit_code": execution_job.get("exit_code"),
    }
    output_prov = {
        "artifact_ids": [a["id"] for a in artifacts],
        "artifact_checksums": {a["relative_path"]: a["sha256"] for a in artifacts},
        "metric_ids": [m["id"] for m in metrics],
        "metric_count": len(metrics),
        "log_reference": f"/api/executions/{execution_job['id']}/logs",
    }

    missing_fields: list[str] = []
    if not config_version.get("config_sha256"):
        missing_fields.append("configuration.config_sha256")
    if not source_checksums:
        missing_fields.append("model.source_file_checksums")
    if not dataset_prov["dataset_sha256"]:
        missing_fields.append("dataset.dataset_sha256")
    if not env_prov["python_version"]:
        missing_fields.append("environment.python_version")
    if not env_prov["container_image_digest"]:
        missing_fields.append("environment.container_image_digest")
    if execution_job.get("status") not in {"succeeded"}:
        missing_fields.append("execution.completed_run_status")

    reproducibility_dimensions = {
        "configuration_reproducibility": "captured" if bool(config_version.get("config_sha256")) else "incomplete",
        "code_reproducibility": "captured" if bool(source_checksums and model_prov["manifest_sha256"]) else "incomplete",
        "data_reproducibility": "captured" if bool(dataset_prov["dataset_sha256"] and dataset_prov["dataset_split_id"]) else "incomplete",
        "environment_reproducibility": (
            "captured_with_digest"
            if env_prov["container_image_digest"]
            else ("metadata_only_missing_image_digest" if env_prov["python_version"] else "incomplete")
        ),
        "execution_reproducibility": (
            "completed_with_recorded_seed"
            if execution_job.get("status") == "succeeded"
            else f"not_completed ({execution_job.get('status')})"
        ),
    }

    manifest_body = {
        "experiment_id": experiment["id"],
        "experiment_run_id": run["id"],
        "config_version_id": config_version["id"],
        "config_sha256": config_version["config_sha256"],
        "research_provenance": research_prov,
        "model_provenance": model_prov,
        "dataset_provenance": dataset_prov,
        "environment_provenance": env_prov,
        "execution_provenance": execution_prov,
        "output_provenance": output_prov,
    }
    fingerprint_sha256 = compute_canonical_sha256(manifest_body)

    return {
        "experiment_id": experiment["id"],
        "run_id": run["id"],
        "fingerprint_sha256": fingerprint_sha256,
        "manifest": manifest_body,
        "dimensions": reproducibility_dimensions,
        "missing_fields": missing_fields,
        "limitations": list(_HONEST_REPRODUCIBILITY_LIMITATIONS),
        "guarantees_bit_for_bit_determinism": False,
    }


def verify_reproducibility_manifest(
    *,
    stored_manifest_record: dict[str, Any],
    live_config_version: dict[str, Any] | None,
    live_code_version: dict[str, Any] | None,
    live_dataset_version: dict[str, Any] | None,
    live_artifacts: list[dict[str, Any]],
) -> dict[str, Any]:
    """Verify stored reproducibility manifest against live DB snapshots & file/artifact checksums."""
    mismatches: list[dict[str, Any]] = []
    manifest_body = stored_manifest_record.get("manifest_json") or {}
    recomputed_fingerprint = compute_canonical_sha256(manifest_body)
    stored_fp = stored_manifest_record.get("fingerprint_sha256")
    if recomputed_fingerprint != stored_fp:
        mismatches.append({
            "field": "fingerprint_sha256",
            "expected": stored_fp,
            "actual": recomputed_fingerprint,
            "reason": "Stored reproducibility manifest fails canonical SHA-256 integrity verification.",
        })

    if live_config_version is None:
        mismatches.append({"field": "config_version", "reason": "Referenced configuration version no longer exists."})
    elif live_config_version.get("config_sha256") != manifest_body.get("config_sha256"):
        mismatches.append({
            "field": "config_sha256",
            "expected": manifest_body.get("config_sha256"),
            "actual": live_config_version.get("config_sha256"),
            "reason": "Configuration snapshot checksum changed.",
        })

    model_prov = manifest_body.get("model_provenance") or {}
    recorded_files = model_prov.get("source_file_checksums") or {}
    live_files = ((live_code_version or {}).get("manifest") or {}).get("files") or {}
    if live_code_version is None:
        mismatches.append({"field": "code_version", "reason": "Referenced code generation version no longer exists."})
    else:
        for path, expected_sha in recorded_files.items():
            actual_sha = (live_files.get(path) or {}).get("sha256")
            if actual_sha != expected_sha:
                mismatches.append({
                    "field": f"model.source_file_checksums.{path}",
                    "expected": expected_sha,
                    "actual": actual_sha,
                    "reason": "Source code checksum mismatch.",
                })

    ds_prov = manifest_body.get("dataset_provenance") or {}
    if live_dataset_version is None:
        mismatches.append({"field": "dataset_version", "reason": "Referenced dataset version no longer exists."})
    elif live_dataset_version.get("sha256") != ds_prov.get("dataset_sha256"):
        mismatches.append({
            "field": "dataset.dataset_sha256",
            "expected": ds_prov.get("dataset_sha256"),
            "actual": live_dataset_version.get("sha256"),
            "reason": "Dataset checksum mismatch.",
        })

    out_prov = manifest_body.get("output_provenance") or {}
    recorded_artifacts = out_prov.get("artifact_checksums") or {}
    live_art_map = {a["relative_path"]: a["sha256"] for a in live_artifacts}
    for rel, expected_art_sha in recorded_artifacts.items():
        actual_art_sha = live_art_map.get(rel)
        if actual_art_sha != expected_art_sha:
            mismatches.append({
                "field": f"output.artifact_checksums.{rel}",
                "expected": expected_art_sha,
                "actual": actual_art_sha,
                "reason": "Execution artifact checksum missing or altered.",
            })

    verified = len(mismatches) == 0
    return {
        "verified": verified,
        "stored_fingerprint_sha256": stored_fp,
        "recomputed_fingerprint_sha256": recomputed_fingerprint,
        "mismatch_count": len(mismatches),
        "mismatches": mismatches,
        "missing_fields": stored_manifest_record.get("missing_fields") or [],
        "limitations": list(_HONEST_REPRODUCIBILITY_LIMITATIONS),
        "guarantees_bit_for_bit_determinism": False,
    }
