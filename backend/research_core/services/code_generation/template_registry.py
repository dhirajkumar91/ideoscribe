"""Framework-aware component implementation templates and strict support validation."""

from __future__ import annotations

from typing import Any

from research_core.exceptions import ResearchInputValidationError
from research_core.services.model_management.component_registry import (
    ArchitectureComponentRegistry,
    create_default_component_registry,
)

FRAMEWORK_REQUIREMENTS = {
    "pytorch": ["torch>=2.2.0", "numpy>=1.26.0", "PyYAML>=6.0.0", "pytest>=8.0.0"],
    "tensorflow": ["tensorflow>=2.16.0", "numpy>=1.26.0", "PyYAML>=6.0.0", "pytest>=8.0.0"],
    "jax": ["jax>=0.4.25", "flax>=0.8.2", "optax>=0.2.1", "numpy>=1.26.0", "PyYAML>=6.0.0", "pytest>=8.0.0"],
}


def verify_components_supported_for_generation(
    architecture_spec: dict[str, Any],
    *,
    framework: str,
    registry: ArchitectureComponentRegistry | None = None,
) -> list[dict[str, Any]]:
    """Stop code generation cleanly if any architecture component is unsupported rather than dropping it."""
    reg = registry or create_default_component_registry()
    fw = str(framework or "pytorch").strip().lower()
    if fw not in FRAMEWORK_REQUIREMENTS:
        raise ResearchInputValidationError(f"Unsupported code generation framework: '{framework}'.")

    unsupported: list[str] = []
    resolved: list[dict[str, Any]] = []
    for comp in architecture_spec.get("components") or []:
        cid = str(comp.get("component_id") or "")
        key = str(comp.get("registry_key") or "")
        defn = reg.get(key)
        if defn is None or fw not in defn.supported_frameworks:
            unsupported.append(f"{cid} (registry_key='{key}')")
        else:
            resolved.append({
                **comp,
                "framework_class": defn.framework_mappings.get(fw, key),
            })

    if unsupported:
        raise ResearchInputValidationError(
            "Cannot generate code: unsupported architecture component(s) for "
            f"{framework}: {', '.join(unsupported)}. Revise the architecture specification first."
        )
    return resolved
