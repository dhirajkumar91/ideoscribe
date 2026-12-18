"""Phase 8 unit tests for prediction contracts, metric registry, statistical tests, ablation, errors, HPO & integrity."""

from __future__ import annotations

import json
import pytest

from research_core.exceptions import ResearchInputValidationError
from research_core.services.evaluation.ablation.ablation_comparator import detect_ablation_confounders
from research_core.services.evaluation.metrics import MetricCalculator, ComputedMetricResult, create_default_metric_registry
from research_core.services.evaluation.optimization.search_strategies import generate_candidate_trials
from research_core.services.evaluation.prediction_contract import iter_prediction_chunks
from research_core.services.evaluation.schemas import (
    EvaluationCreateInput,
    OptimizationStudyCreateInput,
    PredictionRecord,
    SearchParameterSpec,
)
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


def test_prediction_contract_validation_and_chunking() -> None:
    jsonl = "\n".join(
        json.dumps({"sample_id": f"s{i}", "prediction": i % 2, "ground_truth": i % 2, "split_name": "validation"})
        for i in range(5)
    ).encode("utf-8")
    chunks = list(iter_prediction_chunks(jsonl, expected_split_name="validation", chunk_size=2))
    assert [len(c) for c in chunks] == [2, 2, 1]

    # Duplicate sample_id rejected
    dup = b'{"sample_id": "s1", "prediction": 1, "ground_truth": 1}\n{"sample_id": "s1", "prediction": 0, "ground_truth": 1}\n'
    with pytest.raises(ResearchInputValidationError, match="Duplicate"):
        list(iter_prediction_chunks(dup, expected_split_name="validation"))

    # Wrong split membership rejected
    wrong_split = b'[{"sample_id": "s1", "prediction": 1, "ground_truth": 1, "split_name": "test"}]'
    with pytest.raises(ResearchInputValidationError, match="split"):
        list(iter_prediction_chunks(wrong_split, expected_split_name="validation"))

    # Out-of-split sample ID rejected
    with pytest.raises(ResearchInputValidationError, match="membership"):
        list(iter_prediction_chunks(jsonl, expected_split_name="validation", authorized_sample_ids={"s0", "s1"}))


def test_metric_registry_classification_regression_speech_nlp_and_custom() -> None:
    reg = create_default_metric_registry()

    cls_recs = [
        PredictionRecord(sample_id="1", prediction=1, ground_truth=1, probability_scores=[0.1, 0.9]),
        PredictionRecord(sample_id="2", prediction=0, ground_truth=0, probability_scores=[0.8, 0.2]),
        PredictionRecord(sample_id="3", prediction=1, ground_truth=0, probability_scores=[0.4, 0.6]),
        PredictionRecord(sample_id="4", prediction=1, ground_truth=1, probability_scores=[0.2, 0.8]),
    ]
    cls_res = {r.name: r for r in reg.compute_selected(["accuracy", "macro_f1", "roc_auc", "pr_auc", "confusion_matrix"], cls_recs)}
    assert cls_res["accuracy"].value == pytest.approx(0.75)
    assert cls_res["roc_auc"].value == pytest.approx(1.0)
    assert cls_res["confusion_matrix"].details["matrix"] == [[1, 1], [0, 2]]

    # ROC-AUC without probabilities rejected
    with pytest.raises(ResearchInputValidationError, match="probability_scores"):
        reg.get("roc_auc").compute([PredictionRecord(sample_id="x", prediction=1, ground_truth=1)])

    # Regression metrics + zero-target MAPE handling
    reg_recs = [
        PredictionRecord(sample_id="1", prediction=2.0, ground_truth=2.0),
        PredictionRecord(sample_id="2", prediction=3.0, ground_truth=5.0),
        PredictionRecord(sample_id="3", prediction=1.0, ground_truth=0.0),
    ]
    r_res = {r.name: r for r in reg.compute_selected(["mae", "rmse", "mape"], reg_recs)}
    assert r_res["mae"].value == pytest.approx(1.0)
    assert r_res["mape"].details["zero_targets_excluded"] == 1

    # Speech WER/CER + edit counts
    sp_recs = [
        PredictionRecord(sample_id="u1", prediction="hello ducks world", ground_truth="hello dark world"),
        PredictionRecord(sample_id="u2", prediction="cat", ground_truth="the cat sat"),
    ]
    sp_res = {r.name: r for r in reg.compute_selected(["wer", "cer", "substitution_count", "deletion_count", "insertion_count"], sp_recs)}
    assert sp_res["substitution_count"].value == pytest.approx(1.0)
    assert sp_res["deletion_count"].value == pytest.approx(2.0)
    assert sp_res["wer"].value == pytest.approx(3.0 / 6.0)

    # NLP & Custom plugin registration
    nlp_recs = [PredictionRecord(sample_id="n1", prediction="a b c", ground_truth="a b d")]
    nlp_res = {r.name: r for r in reg.compute_selected(["exact_match", "rouge", "bleu"], nlp_recs)}
    assert nlp_res["exact_match"].value == pytest.approx(0.0)
    assert 0.5 < nlp_res["rouge"].value < 0.8

    class _CustomMetric(MetricCalculator):
        name = "balanced_custom"
        definition_version = "custom.v1"
        higher_is_better = True

        def compute(self, records, *, config=None):
            return ComputedMetricResult(name=self.name, value=0.5, sample_count=len(records))

    reg.register(_CustomMetric())
    assert reg.get("balanced_custom").compute(cls_recs).value == 0.5


def test_statistical_tests_intervals_effects_corrections_and_invalid_pairing() -> None:
    cand = [0.90, 0.88, 0.92, 0.91, 0.89, 0.93, 0.90, 0.91]
    base = [0.75, 0.72, 0.74, 0.76, 0.73, 0.77, 0.74, 0.75]

    pt = paired_t_test(cand, base)
    assert pt["p_value"] < 0.001
    it = independent_t_test(cand, base)
    assert it["p_value"] < 0.001
    wx = wilcoxon_signed_rank_test(cand, base)
    assert wx["p_value"] < 0.05
    mw = mann_whitney_u_test(cand, base)
    assert mw["p_value"] < 0.01
    perm = permutation_test(cand, base, paired=True, n_permutations=300, seed=42)
    assert perm["p_value"] < 0.05

    mc = mcnemar_test([True, True, True, True, True, True, False], [False, False, False, False, False, False, True])
    assert mc["method"] == "exact_binomial"
    assert mc["discordant_cand_better"] == 6

    ci = bootstrap_confidence_interval([c - b for c, b in zip(cand, base)], seed=42)
    assert ci["lower"] > 0.0
    wilson = wilson_proportion_interval(18, 20)
    assert 0.6 < wilson["lower"] < wilson["upper"] <= 1.0

    eff = compute_effect_sizes(cand, base, paired=True)
    assert eff["cohens_d"] > 1.0
    assert eff["cliffs_delta"] == pytest.approx(1.0)

    holm = adjust_p_values([0.005, 0.03, 0.2], method="holm")
    bh = adjust_p_values([0.005, 0.03, 0.2], method="benjamini_hochberg")
    assert holm[0] == pytest.approx(0.015)
    assert bh[1] <= holm[1] + 1e-12

    # Invalid pairing rejection (incompatible sample IDs when paired explicitly requested)
    with pytest.raises(ResearchInputValidationError, match="overlapping sample IDs"):
        validate_statistical_comparison_inputs(
            candidate_eval={"id": "e1", "dataset_version_id": "dv1", "split_name": "validation"},
            baseline_eval={"id": "e2", "dataset_version_id": "dv1", "split_name": "validation"},
            cand_samples={"sample_ids": ["s1", "s2"], "per_sample_scores": {"accuracy": [1.0, 0.0]}},
            base_samples={"sample_ids": ["s3", "s4"], "per_sample_scores": {"accuracy": [1.0, 1.0]}},
            metric_name="accuracy",
            requested_method="paired_t_test",
            requested_paired=True,
        )


def test_ablation_confounders_hpo_strategies_and_holdout_guards() -> None:
    confounders = detect_ablation_confounders(
        baseline_cfg={"learning_rate": 0.001, "random_seed": 42, "optimizer": "adamw", "batch_size": 32, "epoch_count": 10, "framework": "pytorch"},
        variant_cfg={"learning_rate": 0.0005, "random_seed": 7, "optimizer": "adamw", "batch_size": 32, "epoch_count": 10, "framework": "pytorch"},
        baseline_dataset_version_id="dv-1",
        variant_dataset_version_id="dv-1",
        baseline_split_id="sp-1",
        variant_split_id="sp-1",
    )
    assert any("learning_rate" in c for c in confounders)
    assert any("random_seed" in c for c in confounders)

    # Test-set holdout guards on Evaluation and HPO
    with pytest.raises(ValueError, match="allow_final_test_evaluation"):
        EvaluationCreateInput(split_name="test", allow_final_test_evaluation=False)

    with pytest.raises(ValueError, match="Held-out test split"):
        OptimizationStudyCreateInput(
            name="IllegalTestHPO",
            objective_metric="accuracy",
            evaluation_split="test",
            search_space=[SearchParameterSpec(name="learning_rate", param_type="float", low=0.0001, high=0.01)],
        )

    # Invalid parameter bounds rejected
    with pytest.raises(ValueError, match="low < high"):
        SearchParameterSpec(name="learning_rate", param_type="float", low=0.1, high=0.01)

    space = [
        SearchParameterSpec(name="learning_rate", param_type="float", low=1e-4, high=1e-2, log_scale=True),
        SearchParameterSpec(name="optimizer", param_type="categorical", choices=["adamw", "sgd"]),
    ]
    for strat in ("grid_search", "random_search", "bayesian_optimization", "successive_halving", "hyperband"):
        trials = generate_candidate_trials(
            strategy=strat,
            search_space=space,
            budget=4,
            prior_trials=[{"params": {"learning_rate": 0.001, "optimizer": "adamw"}, "objective_value": 0.85}],
            base_epochs=12,
            seed=42,
        )
        assert 1 <= len(trials) <= 4
