"""Reproducible, leakage-safe dataset splitting with researcher approval gates."""

from __future__ import annotations

import math
import random
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Literal

from research_core.exceptions import ResearchInputValidationError

SplitStrategy = Literal["random", "stratified", "group", "time", "custom"]


def _normalize_ratios(split_ratios: dict[str, float] | None) -> dict[str, float]:
    ratios = split_ratios or {"train": 0.7, "validation": 0.15, "test": 0.15}
    cleaned = {k: float(v) for k, v in ratios.items() if k in {"train", "validation", "test"} and float(v) >= 0.0}
    total = sum(cleaned.values())
    if total <= 0:
        raise ResearchInputValidationError("Split ratios must sum to a positive value.")
    return {
        "train": cleaned.get("train", 0.0) / total,
        "validation": cleaned.get("validation", 0.0) / total,
        "test": cleaned.get("test", 0.0) / total,
    }


def _allocate_counts(n: int, ratios: dict[str, float], *, ensure_nonzero: bool = False) -> dict[str, int]:
    if n == 0:
        return {"train": 0, "validation": 0, "test": 0}
    required_splits = [k for k in ("train", "validation", "test") if ratios.get(k, 0.0) > 0.0]
    if ensure_nonzero and n < len(required_splits):
        raise ResearchInputValidationError(
            f"Cannot allocate {n} distinct item(s)/group(s) across {len(required_splits)} non-zero splits "
            f"({', '.join(required_splits)}). Provide at least {len(required_splits)} distinct groups or adjust split ratios."
        )
    train_n = int(round(n * ratios["train"]))
    val_n = int(round(n * ratios["validation"]))
    if train_n + val_n > n:
        val_n = max(0, n - train_n)
    test_n = max(0, n - train_n - val_n)
    counts = {"train": train_n, "validation": val_n, "test": test_n}
    if ensure_nonzero:
        # Guarantee every requested split gets at least 1 group by borrowing from the largest split (>1).
        for split_name in required_splits:
            if counts[split_name] == 0:
                donor = max((k for k in required_splits if counts[k] > 1), key=lambda k: counts[k], default=None)
                if donor is None:
                    raise ResearchInputValidationError(
                        f"Insufficient groups ({n}) to populate all requested splits ({', '.join(required_splits)})."
                    )
                counts[donor] -= 1
                counts[split_name] += 1
    return counts


def _compute_class_distribution(
    records: list[dict[str, Any]],
    record_ids: list[str],
    assignments: dict[str, list[str]],
    label_column: str | None = None,
) -> dict[str, dict[str, int]]:
    if not records:
        return {}
    rec_by_id = dict(zip(record_ids, records))
    key = label_column
    if not key:
        sample_keys = {str(k).strip().lower(): k for k in records[0].keys()}
        for cand in ("label", "target", "class", "y", "ground_truth"):
            if cand in sample_keys:
                key = sample_keys[cand]
                break
    if not key:
        return {}
    out: dict[str, dict[str, int]] = {"overall": {}}
    for rec in records:
        lbl = str(rec.get(key) if rec.get(key) is not None else "<missing>").strip() or "<missing>"
        out["overall"][lbl] = out["overall"].get(lbl, 0) + 1
    for split_name in ("train", "validation", "test"):
        bucket: dict[str, int] = {}
        for rid in assignments.get(split_name) or []:
            rec = rec_by_id.get(rid)
            if rec is None:
                continue
            lbl = str(rec.get(key) if rec.get(key) is not None else "<missing>").strip() or "<missing>"
            bucket[lbl] = bucket.get(lbl, 0) + 1
        out[split_name] = dict(sorted(bucket.items()))
    out["overall"] = dict(sorted(out["overall"].items()))
    return out


def _record_identifier(record: dict[str, Any], index: int, id_column: str | None) -> str:
    if id_column and record.get(id_column) is not None and str(record.get(id_column)).strip():
        return str(record[id_column]).strip()
    if record.get("id") is not None and str(record.get("id")).strip():
        return str(record["id"]).strip()
    return f"rec_{index}"


def create_reproducible_split(
    *,
    dataset_id: str,
    version_id: str,
    records: list[dict[str, Any]],
    strategy: SplitStrategy = "random",
    random_seed: int = 42,
    split_ratios: dict[str, float] | None = None,
    grouping_column: str | None = None,
    stratification_column: str | None = None,
    time_column: str | None = None,
    id_column: str | None = None,
    custom_assignments: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    """Generate deterministic train/validation/test assignments with zero group leakage."""
    if not records and strategy != "custom":
        raise ResearchInputValidationError("Cannot create splits for an empty dataset version.")

    ratios = _normalize_ratios(split_ratios)
    rng = random.Random(int(random_seed))

    record_ids = [_record_identifier(rec, idx, id_column) for idx, rec in enumerate(records)]
    assignments: dict[str, list[str]] = {"train": [], "validation": [], "test": []}

    if strategy == "custom":
        if not custom_assignments:
            raise ResearchInputValidationError("Custom split requires explicit custom_assignments.")
        for split_name in ("train", "validation", "test"):
            assignments[split_name] = [str(item) for item in (custom_assignments.get(split_name) or [])]
        if record_ids:
            all_assigned = assignments["train"] + assignments["validation"] + assignments["test"]
            if len(all_assigned) != len(set(all_assigned)):
                raise ResearchInputValidationError("Record identifiers cannot appear in multiple splits.")

    elif strategy == "group":
        if not grouping_column:
            raise ResearchInputValidationError("Group-based split requires a grouping_column.")
        groups: dict[str, list[str]] = defaultdict(list)
        for rec, rid in zip(records, record_ids):
            gval = rec.get(grouping_column)
            if gval is None or not str(gval).strip():
                raise ResearchInputValidationError(f"Missing grouping_column '{grouping_column}' value on record {rid}.")
            groups[str(gval).strip()].append(rid)

        group_keys = sorted(groups.keys())
        rng.shuffle(group_keys)
        required_splits = [k for k in ("train", "validation", "test") if ratios.get(k, 0.0) > 0.0]
        if len(group_keys) < len(required_splits):
            raise ResearchInputValidationError(
                f"Group split requires at least {len(required_splits)} distinct '{grouping_column}' values for "
                f"splits ({', '.join(required_splits)}), but only {len(group_keys)} found "
                f"({group_keys}). Add more speakers/groups or adjust split ratios (e.g., validation=0.0)."
            )
        counts = _allocate_counts(len(group_keys), ratios, ensure_nonzero=True)
        train_groups = set(group_keys[:counts["train"]])
        val_groups = set(group_keys[counts["train"]:counts["train"] + counts["validation"]])
        test_groups = set(group_keys[counts["train"] + counts["validation"]:])

        for g in train_groups:
            assignments["train"].extend(groups[g])
        for g in val_groups:
            assignments["validation"].extend(groups[g])
        for g in test_groups:
            assignments["test"].extend(groups[g])

    elif strategy == "stratified":
        if not stratification_column:
            raise ResearchInputValidationError("Stratified split requires a stratification_column.")
        strata: dict[str, list[str]] = defaultdict(list)
        for rec, rid in zip(records, record_ids):
            sval = rec.get(stratification_column)
            if sval is None or not str(sval).strip():
                raise ResearchInputValidationError(
                    f"Missing stratification_column '{stratification_column}' value on record {rid}."
                )
            strata[str(sval).strip()].append(rid)

        for label in sorted(strata.keys()):
            bucket = list(strata[label])
            rng.shuffle(bucket)
            counts = _allocate_counts(len(bucket), ratios)
            assignments["train"].extend(bucket[:counts["train"]])
            assignments["validation"].extend(bucket[counts["train"]:counts["train"] + counts["validation"]])
            assignments["test"].extend(bucket[counts["train"] + counts["validation"]:])

    elif strategy == "time":
        if not time_column:
            raise ResearchInputValidationError("Time-based split requires a time_column.")
        paired: list[tuple[str, str]] = []
        for rec, rid in zip(records, record_ids):
            tval = rec.get(time_column)
            if tval is None or not str(tval).strip():
                raise ResearchInputValidationError(f"Missing time_column '{time_column}' value on record {rid}.")
            paired.append((str(tval).strip(), rid))
        paired.sort(key=lambda item: (item[0], item[1]))
        ordered_ids = [rid for _t, rid in paired]
        counts = _allocate_counts(len(ordered_ids), ratios)
        assignments["train"] = ordered_ids[:counts["train"]]
        assignments["validation"] = ordered_ids[counts["train"]:counts["train"] + counts["validation"]]
        assignments["test"] = ordered_ids[counts["train"] + counts["validation"]:]

    else:
        shuffled = list(record_ids)
        rng.shuffle(shuffled)
        counts = _allocate_counts(len(shuffled), ratios)
        assignments["train"] = shuffled[:counts["train"]]
        assignments["validation"] = shuffled[counts["train"]:counts["train"] + counts["validation"]]
        assignments["test"] = shuffled[counts["train"] + counts["validation"]:]

    # Leakage verification across splits
    split_sets = {k: set(v) for k, v in assignments.items()}
    overlap_pairs = [
        ("train", "validation", split_sets["train"] & split_sets["validation"]),
        ("train", "test", split_sets["train"] & split_sets["test"]),
        ("validation", "test", split_sets["validation"] & split_sets["test"]),
    ]
    overlap_detected = any(bool(inter) for _a, _b, inter in overlap_pairs)
    group_leakage = False
    if grouping_column and records:
        rec_by_id = dict(zip(record_ids, records))
        groups_per_split = {
            split_name: {str(rec_by_id[rid].get(grouping_column)) for rid in rids if rid in rec_by_id}
            for split_name, rids in assignments.items()
        }
        if (
            (groups_per_split["train"] & groups_per_split["validation"])
            or (groups_per_split["train"] & groups_per_split["test"])
            or (groups_per_split["validation"] & groups_per_split["test"])
        ):
            group_leakage = True

    leakage_passed = (not overlap_detected) and (not group_leakage)
    group_counts: dict[str, int] = {}
    if grouping_column and records:
        rec_by_id = dict(zip(record_ids, records))
        group_counts = {
            split_name: len({str(rec_by_id[rid].get(grouping_column)) for rid in rids if rid in rec_by_id})
            for split_name, rids in assignments.items()
        }
    class_distribution = _compute_class_distribution(records, record_ids, assignments, label_column=stratification_column)
    return {
        "dataset_id": dataset_id,
        "version_id": version_id,
        "strategy": strategy,
        "random_seed": int(random_seed),
        "split_ratios": ratios,
        "grouping_column": grouping_column,
        "stratification_column": stratification_column,
        "record_counts": {k: len(v) for k, v in assignments.items()},
        "group_counts": group_counts,
        "class_distribution": class_distribution,
        "split_assignments": assignments,
        "leakage_check_passed": leakage_passed,
        "test_holdout_policy": "Test split is reserved for final evaluation only; never use test split for iterative model selection.",
        "status": "proposed",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
