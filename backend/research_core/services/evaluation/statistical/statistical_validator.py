"""Statistical assumption checks, sample-alignment validation, and method auto-selection."""

from __future__ import annotations

from typing import Any

from research_core.exceptions import ResearchInputValidationError


def validate_statistical_comparison_inputs(
    *,
    candidate_eval: dict[str, Any],
    baseline_eval: dict[str, Any],
    cand_samples: dict[str, Any],
    base_samples: dict[str, Any],
    metric_name: str,
    requested_method: str | None,
    requested_paired: bool | None,
) -> dict[str, Any]:
    """Validate comparability, sample size, pairing structure, and select valid statistical test."""
    if candidate_eval["id"] == baseline_eval["id"]:
        raise ResearchInputValidationError("Cannot run statistical significance test comparing an evaluation against itself.")
    if candidate_eval["dataset_version_id"] != baseline_eval["dataset_version_id"]:
        raise ResearchInputValidationError("Statistical testing requires both evaluations to use the same dataset version.")
    if candidate_eval["split_name"] != baseline_eval["split_name"]:
        raise ResearchInputValidationError("Statistical testing requires matching evaluation split names.")

    cand_scores = (cand_samples.get("per_sample_scores") or {}).get(metric_name)
    base_scores = (base_samples.get("per_sample_scores") or {}).get(metric_name)
    cand_ids = cand_samples.get("sample_ids") or []
    base_ids = base_samples.get("sample_ids") or []

    if not cand_scores or not base_scores or len(cand_scores) != len(cand_ids) or len(base_scores) != len(base_ids):
        raise ResearchInputValidationError(
            f"Sample-level scores for metric '{metric_name}' are missing on one or both evaluations; cannot fabricate statistical significance from aggregates alone."
        )

    is_paired = requested_paired if requested_paired is not None else (cand_ids == base_ids)
    if is_paired:
        base_map = dict(zip(base_ids, base_scores))
        common_ids = [sid for sid in cand_ids if sid in base_map]
        if len(common_ids) < 2:
            raise ResearchInputValidationError("Paired statistical tests require at least 2 overlapping sample IDs.")
        if len(common_ids) != len(cand_ids) or len(common_ids) != len(base_ids):
            if requested_paired is True:
                raise ResearchInputValidationError(
                    "Explicitly requested paired test cannot proceed because sample IDs do not match 1-to-1."
                )
            is_paired = False
        else:
            cand_map = dict(zip(cand_ids, cand_scores))
            cand_scores = [float(cand_map[sid]) for sid in common_ids]
            base_scores = [float(base_map[sid]) for sid in common_ids]

    if len(cand_scores) < 2 or len(base_scores) < 2:
        raise ResearchInputValidationError("Statistical significance tests require at least 2 observations per group.")

    chosen = requested_method
    binary_only = all(v in (0.0, 1.0) for v in cand_scores) and all(v in (0.0, 1.0) for v in base_scores)
    if chosen is None:
        if is_paired and binary_only:
            chosen = "mcnemar"
        elif is_paired:
            chosen = "wilcoxon_signed_rank" if len(cand_scores) < 30 else "paired_t_test"
        else:
            chosen = "mann_whitney_u" if len(cand_scores) < 30 else "independent_t_test"

    if chosen in {"paired_t_test", "wilcoxon_signed_rank", "mcnemar"} and not is_paired:
        raise ResearchInputValidationError(f"Statistical method '{chosen}' requires paired observations with matching sample_ids.")
    if chosen == "mcnemar" and not binary_only:
        raise ResearchInputValidationError("McNemar's test is valid only for binary paired correctness indicators (0/1).")

    assumptions = [
        f"Observations treated as {'paired' if is_paired else 'independent'} (n_cand={len(cand_scores)}, n_base={len(base_scores)}).",
        f"Both evaluations share dataset_version_id={candidate_eval['dataset_version_id']} and split='{candidate_eval['split_name']}'.",
    ]
    limitations = [
        "Statistical significance does not establish practical importance or causal mechanism.",
        "Observational differences remain subject to unmeasured confounding unless training seeds, splits, and preprocessing were held constant.",
    ]

    return {
        "method": chosen,
        "paired": is_paired,
        "cand_scores": [float(x) for x in cand_scores],
        "base_scores": [float(x) for x in base_scores],
        "assumptions": assumptions,
        "limitations": limitations,
    }
