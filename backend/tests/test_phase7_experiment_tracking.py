"""Phase 7 unit tests for canonical config hashing, diffing, holdout metrics, reproducibility, lineage, and comparison."""

from __future__ import annotations

import pytest

from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.schemas.experiment_tracking import (
    ExperimentCompareInput,
    ExperimentConfigSnapshot,
    ExperimentLineageInput,
    ExperimentMetricInput,
)
from research_core.services.experiment_tracking import (
    ExperimentLineageService,
    canonical_config_json,
    compare_experiment_entries,
    compute_config_sha256,
    diff_configurations,
    verify_reproducibility_manifest,
)
from research_core.services.experiment_tracking.reproducibility_service import build_reproducibility_manifest


def _sample_cfg(**overrides) -> ExperimentConfigSnapshot:
    base = {
        "hypothesis_id": "hyp-1",
        "solution_design_id": "sol-1",
        "methodology_id": "meth-1",
        "methodology_version": 2,
        "model_design_id": "mod-1",
        "architecture_version_id": "arch-v1",
        "code_project_id": "cp-1",
        "code_generation_version_id": "cv-1",
        "dataset_version_id": "dv-1",
        "dataset_split_id": "sp-1",
        "environment_id": "env-1",
        "framework": "pytorch",
        "hyperparameters": {"dropout": 0.2, "hidden": 128},
        "learning_rate": 0.001,
        "batch_size": 32,
        "epoch_count": 15,
        "random_seed": 42,
    }
    base.update(overrides)
    return ExperimentConfigSnapshot(**base)


def test_canonical_config_hash_deterministic_and_diff() -> None:
    cfg_a = _sample_cfg(hyperparameters={"hidden": 128, "dropout": 0.2})
    cfg_b = _sample_cfg(hyperparameters={"dropout": 0.2, "hidden": 128})
    assert canonical_config_json(cfg_a) == canonical_config_json(cfg_b)
    assert compute_config_sha256(cfg_a) == compute_config_sha256(cfg_b)

    cfg_c = _sample_cfg(learning_rate=0.0005, hyperparameters={"dropout": 0.3, "hidden": 128})
    assert compute_config_sha256(cfg_c) != compute_config_sha256(cfg_a)

    diff = diff_configurations(cfg_a.model_dump(mode="json"), cfg_c.model_dump(mode="json"))
    assert diff["identical"] is False
    assert diff["change_count"] == 2
    fields = {c["field"] for c in diff["changes"]}
    assert fields == {"learning_rate", "hyperparameters.dropout"}


def test_metric_schema_enforces_test_holdout_and_provenance() -> None:
    # Reject training metrics logged on held-out test split
    with pytest.raises(ValueError, match="held-out test split"):
        ExperimentMetricInput(
            metric_name="loss",
            metric_value=0.1,
            dataset_split="test",
            evaluation_phase="training",
        )

    # Reject held-out test metrics marked as used for model selection/tuning
    with pytest.raises(ValueError, match="holdout policy"):
        ExperimentMetricInput(
            metric_name="accuracy",
            metric_value=0.95,
            dataset_split="test",
            evaluation_phase="evaluation",
            used_for_selection=True,
        )

    # Reject path traversal in source file
    with pytest.raises(ValueError, match="traversal"):
        ExperimentMetricInput(
            metric_name="wer",
            metric_value=0.08,
            source_file="../../secrets.json",
        )

    # Valid custom metric with unit & series
    valid = ExperimentMetricInput(
        metric_name="wer",
        metric_value=0.075,
        metric_unit="ratio",
        dataset_split="validation",
        evaluation_phase="validation",
        epoch=5,
        source_type="execution_generated",
        verification_status="validated",
        source_file="metrics.json",
        series_points=[{"epoch": 1, "value": 0.15}, {"epoch": 5, "value": 0.075}],
    )
    assert valid.metric_name == "wer"
    assert len(valid.series_points) == 2


def test_reproducibility_manifest_completeness_limitations_and_tamper_detection() -> None:
    cfg = _sample_cfg().model_dump(mode="json")
    cfg_ver = {
        "id": "cfg-v1",
        "version_number": 1,
        "methodology_version": 2,
        "config_sha256": compute_config_sha256(cfg),
        "configuration_json": cfg,
    }
    code_ver = {
        "id": "cv-1",
        "manifest": {
            "manifest_sha256": "msha123",
            "files": {"src/training/trainer.py": {"sha256": "codehash1"}},
        },
    }
    dver = {"id": "dv-1", "dataset_id": "ds-1", "sha256": "dshash1", "manifest": {"file_count": 1}}
    split = {"id": "sp-1", "strategy": "stratified", "random_seed": 42, "split_assignments": {"train": [0], "val": [1]}}
    env = {"id": "env-1", "operating_system": "Linux", "python_version": "3.11.8", "framework": "pytorch", "framework_version": "2.4.1"}
    job = {
        "id": "job-1",
        "status": "succeeded",
        "exit_code": 0,
        "started_at": "2026-12-16T00:00:00Z",
        "finished_at": "2026-12-16T00:01:00Z",
        "execution_config": {"batch_size": 32},
        "resource_policy": {"cpu_cores": 2.0},
        "execution_provenance": {"approved_packages": ["torch==2.4.1"], "capabilities_snapshot": {"linux_containers_supported": True}},
        "output_manifest": {"image_tag": "topicdoc:abc", "image_digest": "sha256:digest999"},
    }
    artifacts = [{"id": "a1", "relative_path": "metrics.json", "sha256": "arthash1"}]
    metrics = [{"id": "m1"}]

    built = build_reproducibility_manifest(
        experiment={"id": "exp-1", "project_id": "proj-1"},
        config_version=cfg_ver,
        run={"id": "run-1"},
        execution_job=job,
        code_version=code_ver,
        dataset_version=dver,
        dataset_split=split,
        environment=env,
        artifacts=artifacts,
        metrics=metrics,
    )
    assert built["guarantees_bit_for_bit_determinism"] is False
    assert built["missing_fields"] == []
    assert any("kernel" in note.lower() or "nondeterminism" in note.lower() for note in built["limitations"])

    stored = {
        "fingerprint_sha256": built["fingerprint_sha256"],
        "manifest_json": built["manifest"],
        "missing_fields": built["missing_fields"],
    }
    ok = verify_reproducibility_manifest(
        stored_manifest_record=stored,
        live_config_version=cfg_ver,
        live_code_version=code_ver,
        live_dataset_version=dver,
        live_artifacts=artifacts,
    )
    assert ok["verified"] is True

    # Tampered dataset checksum triggers explicit mismatch
    tampered = verify_reproducibility_manifest(
        stored_manifest_record=stored,
        live_config_version=cfg_ver,
        live_code_version=code_ver,
        live_dataset_version={**dver, "sha256": "altered_hash"},
        live_artifacts=artifacts,
    )
    assert tampered["verified"] is False
    assert any(m["field"] == "dataset.dataset_sha256" for m in tampered["mismatches"])


def test_lineage_cycle_detection_and_cross_project_rejection() -> None:
    edges_db: list[dict] = []

    class _RepoStub:
        def __init__(self):
            self.exps = {
                "e1": {"id": "e1", "project_id": "p1"},
                "e2": {"id": "e2", "project_id": "p1"},
                "e3": {"id": "e3", "project_id": "p1"},
                "other": {"id": "other", "project_id": "p2"},
            }

        def get_experiment(self, _oid, eid):
            return self.exps.get(eid)

        def list_lineage_edges(self, _oid, pid):
            return [e for e in edges_db if e["project_id"] == pid]

        def create_lineage_edge(self, data):
            edge = {"id": f"edge-{len(edges_db) + 1}", **data}
            edges_db.append(edge)
            return edge

    svc = ExperimentLineageService(_RepoStub())
    svc.add_lineage_edge(owner_id="u1", child_experiment_id="e2", payload=ExperimentLineageInput(parent_experiment_id="e1", relationship_type="ablation"))
    svc.add_lineage_edge(owner_id="u1", child_experiment_id="e3", payload=ExperimentLineageInput(parent_experiment_id="e2", relationship_type="parameter_variation"))

    # Self loop rejected
    with pytest.raises(ResearchInputValidationError, match="self-cycle"):
        svc.add_lineage_edge(owner_id="u1", child_experiment_id="e1", payload=ExperimentLineageInput(parent_experiment_id="e1", relationship_type="derived"))

    # Indirect cycle e1 <- e3 rejected (since e1 -> e2 -> e3 already exists)
    with pytest.raises(ResearchInputValidationError, match="cycle"):
        svc.add_lineage_edge(owner_id="u1", child_experiment_id="e1", payload=ExperimentLineageInput(parent_experiment_id="e3", relationship_type="derived"))

    # Cross-project lineage rejected
    with pytest.raises(ResearchInputValidationError, match="Cross-project"):
        svc.add_lineage_edge(owner_id="u1", child_experiment_id="e2", payload=ExperimentLineageInput(parent_experiment_id="other", relationship_type="baseline"))


def test_comparison_flags_incompatible_splits_and_missing_metrics() -> None:
    res = compare_experiment_entries([
        {
            "experiment_id": "e1",
            "experiment_name": "Baseline MLP",
            "run_id": "r1",
            "run_number": 1,
            "status": "succeeded",
            "config_version_number": 1,
            "config_sha256": "hash1",
            "configuration": {"framework": "pytorch", "optimizer": "adam", "learning_rate": 0.001, "batch_size": 32, "epoch_count": 10, "random_seed": 42},
            "dataset_version_id": "dv-1",
            "dataset_split_id": "sp-1",
            "metrics": [{"metric_name": "accuracy", "metric_value": 0.88, "dataset_split": "validation", "verification_status": "validated", "source_type": "execution_generated"}],
        },
        {
            "experiment_id": "e2",
            "experiment_name": "Different Split Ablation",
            "run_id": "r2",
            "run_number": 1,
            "status": "succeeded",
            "config_version_number": 1,
            "config_sha256": "hash2",
            "configuration": {"framework": "pytorch", "optimizer": "adamw", "learning_rate": 0.0005, "batch_size": 64, "epoch_count": 10, "random_seed": 7},
            "dataset_version_id": "dv-1",
            "dataset_split_id": "sp-2",
            "metrics": [],
        },
    ])
    assert res["comparable_conditions"] is False
    assert any("split" in w.lower() for w in res["compatibility_warnings"])
    acc_row = next(r for r in res["metric_matrix"] if r["metric_name"] == "accuracy")
    assert acc_row["values_by_target"]["r1"]["value"] == 0.88
    assert acc_row["values_by_target"]["r2"] is None
