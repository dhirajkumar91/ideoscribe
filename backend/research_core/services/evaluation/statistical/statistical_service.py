"""Orchestrates validated statistical significance testing, CIs, effect sizes, and corrections."""

from __future__ import annotations

import json
from typing import Any

from adapters.storage.local_stores import LocalExperimentArtifactStore
from research_core.config import PlatformSettings
from research_core.exceptions import AnalysisNotFoundError
from research_core.services.evaluation.schemas import StatisticalAnalysisInput
from research_core.services.evaluation.statistical.confidence_intervals import (
    bootstrap_confidence_interval,
    wilson_proportion_interval,
)
from research_core.services.evaluation.statistical.effect_sizes import compute_effect_sizes
from research_core.services.evaluation.statistical.hypothesis_tests import (
    independent_t_test,
    mann_whitney_u_test,
    mcnemar_test,
    paired_t_test,
    permutation_test,
    wilcoxon_signed_rank_test,
)
from research_core.services.evaluation.statistical.multiple_testing import adjust_p_values
from research_core.services.evaluation.statistical.statistical_validator import validate_statistical_comparison_inputs
from research_core.storage.base import ExperimentArtifactStore, StoredObjectRef


class StatisticalAnalysisService:
    def __init__(self, repository: Any, *, artifact_store: ExperimentArtifactStore | None = None) -> None:
        self._repo = repository
        self._artifact_store = artifact_store

    def _store(self) -> ExperimentArtifactStore:
        if self._artifact_store is not None:
            return self._artifact_store
        return LocalExperimentArtifactStore(PlatformSettings.from_env().storage.experiment_artifacts_dir)

    def _load_per_sample_json(self, owner_id: str, ev: dict[str, Any]) -> dict[str, Any]:
        uri = str(ev.get("per_sample_storage_uri") or "")
        if not uri.startswith("local://experiment_artifact/"):
            return {}
        rel = uri.replace("local://experiment_artifact/", "")
        parts = rel.split("/")
        if len(parts) != 4:
            return {}
        ref = StoredObjectRef(
            object_id=parts[2],
            kind="experiment_artifact",
            owner_id=owner_id,
            project_id=ev["project_id"],
            relative_path=rel,
            filename=parts[3],
            sha256=ev["per_sample_sha256"],
            size_bytes=1,
            storage_uri=uri,
        )
        return json.loads(self._store().get_artifact(ref).decode("utf-8"))

    def run_analysis(
        self,
        *,
        owner_id: str,
        candidate_evaluation_id: str,
        payload: StatisticalAnalysisInput,
    ) -> dict[str, Any]:
        cand_eval = self._repo.get_evaluation(owner_id, candidate_evaluation_id)
        if cand_eval is None:
            raise AnalysisNotFoundError(f"Evaluation '{candidate_evaluation_id}' not found.")
        base_eval = self._repo.get_evaluation(owner_id, payload.baseline_evaluation_id)
        if base_eval is None:
            raise AnalysisNotFoundError(f"Baseline evaluation '{payload.baseline_evaluation_id}' not found.")

        cand_samples = self._load_per_sample_json(owner_id, cand_eval)
        base_samples = self._load_per_sample_json(owner_id, base_eval)

        validated = validate_statistical_comparison_inputs(
            candidate_eval=cand_eval,
            baseline_eval=base_eval,
            cand_samples=cand_samples,
            base_samples=base_samples,
            metric_name=payload.metric_name.strip().lower(),
            requested_method=payload.test_method,
            requested_paired=payload.paired,
        )
        method = validated["method"]
        paired = validated["paired"]
        cand_scores = validated["cand_scores"]
        base_scores = validated["base_scores"]

        if method == "paired_t_test":
            test_res = paired_t_test(cand_scores, base_scores, alternative=payload.alternative)
        elif method == "independent_t_test":
            test_res = independent_t_test(cand_scores, base_scores, alternative=payload.alternative)
        elif method == "wilcoxon_signed_rank":
            test_res = wilcoxon_signed_rank_test(cand_scores, base_scores, alternative=payload.alternative)
        elif method == "mann_whitney_u":
            test_res = mann_whitney_u_test(cand_scores, base_scores, alternative=payload.alternative)
        elif method == "mcnemar":
            test_res = mcnemar_test([bool(x) for x in cand_scores], [bool(x) for x in base_scores])
        elif method == "permutation_test":
            test_res = permutation_test(
                cand_scores, base_scores, paired=paired, n_permutations=payload.n_permutations, seed=payload.seed, alternative=payload.alternative
            )
        else:
            # bootstrap_ci
            diffs = [c - b for c, b in zip(cand_scores, base_scores)] if paired else cand_scores
            ci = bootstrap_confidence_interval(diffs, alpha=payload.alpha, n_bootstrap=payload.n_bootstrap, seed=payload.seed)
            zero_outside = ci["lower"] > 0.0 or ci["upper"] < 0.0
            test_res = {"test": "bootstrap_ci", "statistic": ci["estimate"], "p_value": None, "ci_excludes_zero": zero_outside, "sample_count": len(diffs)}

        ci_diffs = [c - b for c, b in zip(cand_scores, base_scores)] if paired else None
        cand_ci = (
            wilson_proportion_interval(int(sum(cand_scores)), len(cand_scores))
            if all(v in (0.0, 1.0) for v in cand_scores)
            else bootstrap_confidence_interval(cand_scores, alpha=payload.alpha, n_bootstrap=payload.n_bootstrap, seed=payload.seed)
        )
        diff_ci = (
            bootstrap_confidence_interval(ci_diffs, alpha=payload.alpha, n_bootstrap=payload.n_bootstrap, seed=payload.seed)
            if ci_diffs is not None
            else None
        )
        effects = compute_effect_sizes(cand_scores, base_scores, paired=paired)

        raw_p = test_res.get("p_value")
        adjusted_p = raw_p
        if raw_p is not None and payload.family_p_values:
            family = [float(raw_p), *payload.family_p_values]
            adjusted_p = adjust_p_values(family, method=payload.multiple_testing_correction)[0]
        elif raw_p is not None and payload.multiple_testing_correction != "none":
            adjusted_p = adjust_p_values([float(raw_p)], method=payload.multiple_testing_correction)[0]

        stat_sig = bool(adjusted_p is not None and adjusted_p < payload.alpha)
        return self._repo.create_statistical_report({
            "owner_id": owner_id,
            "project_id": cand_eval["project_id"],
            "candidate_evaluation_id": cand_eval["id"],
            "baseline_evaluation_id": base_eval["id"],
            "metric_name": payload.metric_name.strip().lower(),
            "test_method": method,
            "null_hypothesis": f"No difference in {payload.metric_name} between candidate and baseline under equal '{cand_eval['split_name']}' conditions.",
            "alternative_hypothesis": f"Candidate {payload.metric_name} differs ({payload.alternative}) from baseline.",
            "alpha": payload.alpha,
            "paired": paired,
            "sample_count": int(test_res["sample_count"]),
            "degrees_of_freedom": test_res.get("degrees_of_freedom"),
            "test_statistic": test_res.get("statistic"),
            "p_value": raw_p,
            "adjusted_p_value": adjusted_p,
            "multiple_testing_correction": payload.multiple_testing_correction,
            "statistically_significant": stat_sig,
            "confidence_interval": diff_ci or cand_ci,
            "candidate_ci": cand_ci,
            "effect_size": effects,
            "assumptions": validated["assumptions"],
            "limitations": validated["limitations"],
        })

    def get_report(self, owner_id: str, analysis_id: str) -> dict[str, Any]:
        row = self._repo.get_statistical_report(owner_id, analysis_id)
        if row is None:
            raise AnalysisNotFoundError(f"Statistical analysis report '{analysis_id}' not found.")
        return row
