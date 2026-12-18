"""Domain-agnostic and plugin-backed dataset quality & security validation."""

from __future__ import annotations

from typing import Any

from research_core.domains.builtin import create_default_domain_registry
from research_core.ownership import (
    OwnershipContext,
    OwnershipViolationError,
    ResourceOwnershipRecord,
    authorize_resource_access,
)


def validate_dataset(
    *,
    inspection: dict[str, Any],
    profile: dict[str, Any],
    domain_id: str = "general",
    metadata: dict[str, Any] | None = None,
    target_column: str | None = None,
    sha256: str = "",
    existing_project_checksums: set[str] | None = None,
    max_bytes: int = 500 * 1024 * 1024,
    storage_safe: bool = True,
    ownership_context: OwnershipContext | None = None,
    owner_id: str = "",
    project_id: str = "",
    dataset_id: str = "dataset",
) -> dict[str, Any]:
    """Validate integrity, format, duplicates, missingness, imbalance, security, and domain rules."""
    passed: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    errors: list[dict[str, str]] = []
    recommendations: list[str] = []

    meta = dict(metadata or {})
    meta.setdefault("format", inspection.get("detected_format"))

    # 1. Ownership & scope boundary
    if ownership_context is not None:
        try:
            authorize_resource_access(
                ownership_context,
                ResourceOwnershipRecord(
                    resource_id=dataset_id,
                    resource_type="dataset",
                    owner_id=owner_id,
                    project_id=project_id,
                ),
            )
            passed.append({"check": "ownership", "detail": "Dataset ownership and project boundary verified."})
        except OwnershipViolationError as exc:
            errors.append({"code": "ownership_violation", "detail": str(exc)})

    # 2. Storage safety & upload size limits
    size_bytes = int(inspection.get("size_bytes") or 0)
    if not storage_safe:
        errors.append({"code": "unsafe_storage_path", "detail": "Dataset storage path failed safety verification."})
    else:
        passed.append({"check": "storage_safety", "detail": "Storage path and container isolation checks passed."})

    if size_bytes <= 0:
        errors.append({"code": "empty_dataset_payload", "detail": "Dataset file payload is empty (0 bytes)."})
    elif size_bytes > max_bytes:
        errors.append({"code": "size_limit_exceeded", "detail": f"Dataset size ({size_bytes} bytes) exceeds limit ({max_bytes})."})
    else:
        passed.append({"check": "size_limit", "detail": f"Dataset size ({size_bytes} bytes) is within configured limit."})

    # 3. Supported format & integrity errors
    if not inspection.get("supported", True):
        errors.append({"code": "unsupported_format", "detail": f"Unsupported format: {inspection.get('detected_format')}."})
    else:
        passed.append({"check": "format_supported", "detail": f"Format '{inspection.get('detected_format')}' supported."})

    for err_msg in inspection.get("errors") or []:
        errors.append({"code": "file_integrity_error", "detail": str(err_msg)})

    # 4. Duplicate file checksum detection in project
    if sha256 and existing_project_checksums and sha256 in existing_project_checksums:
        warnings.append({
            "code": "duplicate_file_checksum",
            "detail": "Identical dataset payload (matching SHA-256) already exists in this project.",
        })
        recommendations.append("Reuse the existing immutable dataset version instead of uploading duplicate bytes.")

    # 5. Modality-specific quality facts (missing data, empty samples, invalid labels, class imbalance)
    facts = profile.get("measured_facts") or {}
    modality = facts.get("modality")

    if modality == "tabular":
        row_count = int(facts.get("row_count") or 0)
        if row_count == 0:
            errors.append({"code": "empty_samples", "detail": "Tabular dataset contains zero data rows."})
        missing_pct = float(facts.get("overall_missing_percent") or 0.0)
        if missing_pct > 0:
            severity_bucket = warnings if missing_pct <= 40.0 else errors
            severity_bucket.append({
                "code": "missing_values",
                "detail": f"Measured {missing_pct:.2f}% missing values across dataset cells.",
            })
        if int(facts.get("duplicate_rows") or 0) > 0:
            warnings.append({
                "code": "duplicate_rows",
                "detail": f"Measured {facts['duplicate_rows']} exact duplicate row(s).",
            })
        if target_column and target_column not in (facts.get("columns") or []):
            errors.append({"code": "invalid_target_column", "detail": f"Target column '{target_column}' was not found."})

    elif modality == "text":
        doc_count = int(facts.get("document_count") or 0)
        if doc_count == 0:
            errors.append({"code": "empty_samples", "detail": "Text dataset contains zero documents."})
        empty_docs = int(facts.get("empty_documents") or 0)
        if empty_docs > 0:
            warnings.append({"code": "empty_text_samples", "detail": f"Found {empty_docs} empty document(s)."})

    elif modality == "audio":
        if int(facts.get("valid_file_count") or 0) == 0:
            errors.append({"code": "no_valid_audio", "detail": "Audio dataset contains zero valid WAV files."})
        if facts.get("corrupted_files"):
            errors.append({"code": "corrupted_audio", "detail": f"Corrupted WAV file(s): {facts['corrupted_files']}."})

    elif modality == "image":
        if int(facts.get("valid_image_count") or 0) == 0:
            errors.append({"code": "no_valid_images", "detail": "Image dataset contains zero valid images."})
        if facts.get("corrupted_files"):
            errors.append({"code": "corrupted_images", "detail": f"Corrupted image file(s): {facts['corrupted_files']}."})

    class_dist = facts.get("class_distribution") or facts.get("label_distribution")
    if isinstance(class_dist, dict) and class_dist:
        invalid_labels = [lbl for lbl in class_dist if not lbl or lbl.lower() in {"?", "invalid", "unknown_error"}]
        if invalid_labels:
            warnings.append({"code": "questionable_labels", "detail": f"Potentially invalid label values: {invalid_labels}."})
        counts = [v for v in class_dist.values() if isinstance(v, int) and v > 0]
        if len(counts) >= 2:
            ratio = max(counts) / float(min(counts))
            if ratio >= 5.0:
                warnings.append({
                    "code": "class_imbalance",
                    "detail": f"Significant class imbalance detected (majority/minority ratio {ratio:.2f}:1).",
                })
                recommendations.append("Use stratified splitting and report Macro-F1 / PR-AUC alongside accuracy.")

    # 6. Domain plugin checks
    registry = create_default_domain_registry()
    plugin = registry.get(domain_id) or registry.require("general")
    plugin_report = plugin.inspect_dataset(profile, meta)
    for msg in plugin_report.get("metadata_issues") or []:
        warnings.append({"code": "domain_metadata_mismatch", "detail": str(msg)})
    for qc in plugin_report.get("quality_checks") or []:
        if qc.get("severity") == "error":
            errors.append({"code": qc["code"], "detail": qc["detail"]})
        else:
            warnings.append({"code": qc["code"], "detail": qc["detail"]})
    recommendations.extend(plugin_report.get("preprocessing_recommendations") or [])

    valid = len(errors) == 0
    status = "invalid" if not valid else ("valid_with_warnings" if warnings else "valid")
    return {
        "valid": valid,
        "status": status,
        "domain_id": plugin.domain_id,
        "passed_checks": passed,
        "warnings": warnings,
        "errors": errors,
        "recommendations": list(dict.fromkeys(recommendations)),
    }
