"""Canonical JSON serialization and deterministic SHA-256 helpers for experiment configs."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from research_core.schemas.experiment_tracking import ExperimentConfigSnapshot


def canonical_config_json(payload: ExperimentConfigSnapshot | dict[str, Any]) -> str:
    data = payload.model_dump(mode="json") if isinstance(payload, ExperimentConfigSnapshot) else dict(payload)
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def compute_config_sha256(payload: ExperimentConfigSnapshot | dict[str, Any]) -> str:
    return hashlib.sha256(canonical_config_json(payload).encode("utf-8")).hexdigest()


def compute_canonical_sha256(data: Any) -> str:
    serialized = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
