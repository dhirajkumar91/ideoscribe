"""Centralized canonical ML framework normalization and compatibility checks."""

from __future__ import annotations

_FRAMEWORK_ALIASES: dict[str, str] = {
    "torch": "pytorch",
    "pytorch": "pytorch",
    "tf": "tensorflow",
    "tensorflow": "tensorflow",
    "jax": "jax",
    "none": "none",
    "all": "all",
}


def canonical_framework(name: str | None) -> str:
    """Return canonical framework identifier (e.g. 'torch' -> 'pytorch', 'tf' -> 'tensorflow')."""
    raw = str(name or "").strip().lower()
    if not raw:
        return ""
    return _FRAMEWORK_ALIASES.get(raw, raw)


def frameworks_compatible(env_framework: str | None, code_framework: str | None) -> bool:
    """Return True when an environment framework can execute a code project framework."""
    env_canon = canonical_framework(env_framework)
    code_canon = canonical_framework(code_framework)
    if not env_canon or env_canon in {"none", "all"}:
        return True
    if not code_canon:
        return False
    return env_canon == code_canon
