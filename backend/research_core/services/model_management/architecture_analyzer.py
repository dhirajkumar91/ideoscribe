"""Static structural and research-alignment analysis for architecture candidates."""

from __future__ import annotations

from typing import Any


def analyze_architecture_structure(spec: dict[str, Any]) -> dict[str, Any]:
    """Summarize architectural properties strictly from declared topology (never fabricated scores)."""
    components = spec.get("components") or []
    connections = spec.get("component_connections") or []
    categories = [str(c.get("category") or "").lower() for c in components]

    has_attention = "attention" in categories or "transformer_block" in categories or bool(spec.get("attention_mechanisms"))
    has_norm = "normalization" in categories or bool(spec.get("normalization"))
    has_fusion = "feature_fusion" in categories or bool(spec.get("fusion_mechanisms"))

    return {
        "model_name": spec.get("model_name"),
        "strategy": spec.get("model_strategy"),
        "framework": spec.get("framework"),
        "component_count": len(components),
        "connection_count": len(connections),
        "uses_attention": has_attention,
        "uses_normalization": has_norm,
        "uses_feature_fusion": has_fusion,
        "ablation_axes": [
            comp.get("component_id")
            for comp in components
            if comp.get("category") in {"attention", "feature_fusion", "feature_extraction", "transformer_block", "recurrent"}
        ],
        "measured_performance": None,
        "note": "Structural analysis reflects design intent only; no empirical metrics have been executed.",
    }
