"""Side-by-side qualitative & resource comparison of architecture candidates."""

from __future__ import annotations

from typing import Any

from research_core.exceptions import ResearchInputValidationError
from research_core.services.model_management.architecture_analyzer import analyze_architecture_structure


def compare_architectures(designs: list[dict[str, Any]]) -> dict[str, Any]:
    """Compare 2+ architecture candidates cleanly without inventing measured benchmark scores."""
    if len(designs) < 2:
        raise ResearchInputValidationError("Architecture comparison requires at least two model designs.")

    entries: list[dict[str, Any]] = []
    for item in designs:
        spec = item.get("architecture_spec") or {}
        val = item.get("validation_report") or {}
        est = item.get("estimated_resources") or val.get("estimated_resources") or {}
        struct_summary = analyze_architecture_structure(spec)

        params = est.get("estimated_parameters")
        if params is None:
            param_complexity = "unknown (missing explicit dimensions)"
        elif params < 1_000_000:
            param_complexity = f"lightweight (~{params:,} params, approximate)"
        elif params < 25_000_000:
            param_complexity = f"moderate (~{params:,} params, approximate)"
        else:
            param_complexity = f"heavy (~{params:,} params, approximate)"

        entries.append({
            "model_design_id": item.get("id"),
            "model_name": item.get("model_name") or spec.get("model_name"),
            "strategy": item.get("strategy") or spec.get("model_strategy"),
            "framework": item.get("framework") or spec.get("framework"),
            "review_status": item.get("review_status"),
            "validation_status": val.get("status", "unvalidated"),
            "research_gap_alignment": item.get("gap_alignment_summary") or spec.get("description", ""),
            "hypothesis_alignment": item.get("hypothesis_alignment_summary") or f"Targets hypothesis {item.get('hypothesis_id')}",
            "dataset_compatibility": {
                "dataset_version_id": item.get("dataset_version_id") or spec.get("dataset_version_id"),
                "validation_compatible": not any(
                    err.get("code") in {"dataset_modality_mismatch", "dataset_invalid"}
                    for err in (val.get("errors") or [])
                ),
            },
            "compute_feasibility": {
                "batch_size_feasible": est.get("batch_size_feasible"),
                "estimated_training_memory_mb": est.get("estimated_training_memory_mb"),
                "is_approximate": True,
            },
            "parameter_complexity": param_complexity,
            "computational_complexity": spec.get("computational_complexity_estimates") or {"status": "approximate_only"},
            "implementation_complexity": (
                "high"
                if len(spec.get("components") or []) >= 6 or spec.get("model_strategy") == "custom_from_scratch"
                else "medium"
            ),
            "expected_advantages": spec.get("assumptions") or [],
            "risks": spec.get("limitations") or [],
            "ablation_feasibility": {
                "ablation_axes": struct_summary.get("ablation_axes") or [],
                "is_ablatable": bool(struct_summary.get("ablation_axes")),
            },
            "measured_performance": None,
        })

    return {
        "candidate_count": len(entries),
        "candidates": entries,
        "qualitative_summary": (
            "Comparison contrasts structural complexity, approximate memory bounds, dataset/methodology compatibility, "
            "and risk profiles. No empirical performance scores exist until experiments run in later phases."
        ),
        "measured_performance_available": False,
    }
