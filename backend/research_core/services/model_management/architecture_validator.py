"""Pre-implementation architecture validator checking registry, shapes, dataset, methodology, and compute."""

from __future__ import annotations

from typing import Any

from research_core.domains.builtin import create_default_domain_registry
from research_core.services.model_management.component_registry import (
    ArchitectureComponentRegistry,
    create_default_component_registry,
)
from research_core.services.model_management.model_estimator import estimate_model_resources
from research_core.utils.frameworks import normalize_framework


def _in_dim(comp: dict[str, Any]) -> int | None:
    cfg = comp.get("config") or {}
    for k in ("in_features", "in_channels", "input_size", "embed_dim", "d_model", "normalized_shape"):
        v = cfg.get(k)
        if isinstance(v, int) and not isinstance(v, bool) and v > 0:
            return v
        if isinstance(v, list) and v and isinstance(v[-1], int) and not isinstance(v[-1], bool) and v[-1] > 0:
            return v[-1]
    return None


def _out_dim(comp: dict[str, Any]) -> int | None:
    cfg = comp.get("config") or {}
    for k in ("out_features", "out_channels", "hidden_size", "embedding_dim", "num_classes", "output_dim", "embed_dim", "d_model", "normalized_shape"):
        v = cfg.get(k)
        if isinstance(v, int) and not isinstance(v, bool) and v > 0:
            return v
        if isinstance(v, list) and v and isinstance(v[-1], int) and not isinstance(v[-1], bool) and v[-1] > 0:
            return v[-1]
    return None


def validate_architecture_specification(
    spec: dict[str, Any],
    *,
    registry: ArchitectureComponentRegistry | None = None,
    dataset_inspection: dict[str, Any] | None = None,
    methodology: dict[str, Any] | None = None,
    environment: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate architecture spec statically; validity does NOT guarantee execution correctness."""
    reg = registry or create_default_component_registry()
    domain_registry = create_default_domain_registry()

    passed: list[dict[str, str]] = []
    warnings: list[dict[str, str]] = []
    errors: list[dict[str, str]] = []
    recommendations: list[str] = []

    framework = str(spec.get("framework") or "pytorch").strip().lower()
    components = spec.get("components") or []
    connections = spec.get("component_connections") or []

    # 1. Input/Output specifications
    if not spec.get("input_specification") or not spec.get("output_specification"):
        errors.append({
            "code": "missing_io_specification",
            "detail": "Both input_specification and output_specification must be defined.",
        })
    else:
        passed.append({"check": "io_specification", "detail": "Input and output tensor contracts provided."})

    # 2. Component existence, framework support, required config & parameter validity
    comp_map: dict[str, dict[str, Any]] = {}
    for comp in components:
        cid = str(comp.get("component_id") or "")
        if not cid or cid in comp_map:
            errors.append({"code": "duplicate_or_empty_component_id", "detail": f"Invalid or duplicate component_id '{cid}'."})
            continue
        comp_map[cid] = comp

        reg_entry = reg.get(str(comp.get("registry_key") or ""))
        if reg_entry is None:
            errors.append({
                "code": "unknown_component_registry_key",
                "detail": f"Component '{cid}' references unregistered registry_key '{comp.get('registry_key')}'.",
            })
            continue

        if framework != "other" and framework not in reg_entry.supported_frameworks:
            errors.append({
                "code": "unsupported_framework_for_component",
                "detail": f"Component '{reg_entry.key}' does not support framework '{framework}'.",
            })

        cfg = comp.get("config") or {}
        for req_key in reg_entry.required_config_keys:
            if req_key not in cfg or cfg[req_key] is None:
                errors.append({
                    "code": "missing_component_configuration",
                    "detail": f"Component '{cid}' ({reg_entry.key}) missing required config '{req_key}'.",
                })

        # Numeric parameter range checks
        for pkey, pschema in reg_entry.config_schema.items():
            if pkey in cfg and cfg[pkey] is not None:
                val = cfg[pkey]
                if pschema.get("type") == "integer":
                    if not isinstance(val, int) or isinstance(val, bool) or val < pschema.get("min", 0):
                        errors.append({
                            "code": "invalid_layer_parameter",
                            "detail": f"Component '{cid}' has invalid integer parameter '{pkey}={val}'.",
                        })
                elif pschema.get("type") == "integer_or_int_list":
                    min_val = pschema.get("min", 0)
                    valid_int = isinstance(val, int) and not isinstance(val, bool) and val >= min_val
                    valid_list = (
                        isinstance(val, list)
                        and len(val) > 0
                        and all(isinstance(x, int) and not isinstance(x, bool) and x >= min_val for x in val)
                    )
                    if not (valid_int or valid_list):
                        errors.append({
                            "code": "invalid_layer_parameter",
                            "detail": f"Component '{cid}' has invalid integer/shape parameter '{pkey}={val}'.",
                        })
                elif pschema.get("type") == "number":
                    if not isinstance(val, (int, float)) or isinstance(val, bool) or val < pschema.get("min", 0.0) or val > pschema.get("max", 1e9):
                        errors.append({
                            "code": "invalid_layer_parameter",
                            "detail": f"Component '{cid}' has out-of-range parameter '{pkey}={val}'.",
                        })

        # Rank constraint checks when component input_shape is declared
        in_shape = comp.get("input_shape")
        if in_shape and reg_entry.input_rank_constraints and len(in_shape) not in reg_entry.input_rank_constraints:
            errors.append({
                "code": "tensor_rank_mismatch",
                "detail": f"Component '{cid}' ({reg_entry.key}) expects rank {reg_entry.input_rank_constraints}, got shape {in_shape}.",
            })

    if not errors:
        passed.append({"check": "component_registry_and_framework", "detail": f"All {len(comp_map)} components exist in registry for {framework}."})

    # 3. Connection and computable tensor shape compatibility checks
    for edge in connections:
        src = str(edge.get("source") or "")
        dst = str(edge.get("target") or "")
        if src not in comp_map or dst not in comp_map:
            errors.append({
                "code": "invalid_component_connection",
                "detail": f"Connection '{src} -> {dst}' references an unknown component_id.",
            })
            continue
        if src == dst:
            errors.append({
                "code": "self_loop_connection",
                "detail": f"Component '{src}' cannot connect directly to itself.",
            })
            continue

        src_comp = comp_map[src]
        dst_comp = comp_map[dst]
        src_out = _out_dim(src_comp)
        dst_in = _in_dim(dst_comp)
        # Skip feature-dim equality check for multi-input fusion nodes where concatenated dims exceed single branch dim
        if src_out is not None and dst_in is not None and dst_comp.get("category") != "feature_fusion":
            if src_out != dst_in:
                errors.append({
                    "code": "tensor_shape_incompatible",
                    "detail": f"Shape mismatch on edge '{src} -> {dst}': source outputs {src_out} features/channels, target expects {dst_in}.",
                })

        src_shape = src_comp.get("output_shape")
        dst_shape = dst_comp.get("input_shape")
        if src_shape and dst_shape and len(src_shape) != len(dst_shape) and dst_comp.get("category") not in {"pooling", "feature_fusion", "output"}:
            warnings.append({
                "code": "tensor_rank_transition",
                "detail": f"Edge '{src} -> {dst}' changes tensor rank from {len(src_shape)} to {len(dst_shape)}; verify reshaping.",
            })
        elif (
            isinstance(src_shape, list)
            and isinstance(dst_shape, list)
            and len(src_shape) >= 2
            and len(dst_shape) >= 2
            and dst_comp.get("category") != "feature_fusion"
        ):
            # Feature-axis consistency: dense/head layers consume features on axis -1.
            if dst_comp.get("category") in {"dense", "classification_head", "regression_head"}:
                dst_last = dst_shape[-1]
                if isinstance(dst_last, int) and not isinstance(dst_last, bool):
                    if src_out is not None and dst_last != src_out:
                        errors.append({
                            "code": "tensor_shape_incompatible",
                            "detail": f"Tensor shape mismatch on edge '{src} -> {dst}': source outputs {src_out} features, target input_shape ends with {dst_last}.",
                        })
                    elif dst_in is not None and dst_last != dst_in:
                        errors.append({
                            "code": "tensor_shape_incompatible",
                            "detail": f"Component '{dst}' config expects {dst_in} features, incompatible with declared input_shape {dst_shape}.",
                        })
            # If both layers share identical spatial/feature ordering (non-conv -> non-conv), verify matching int dims
            if (
                src_comp.get("category") != "convolution"
                and dst_comp.get("category") not in {"convolution", "pooling", "output"}
                and len(src_shape) == len(dst_shape)
            ):
                for dim_idx, (s_dim, d_dim) in enumerate(zip(src_shape, dst_shape)):
                    if (
                        isinstance(s_dim, int)
                        and not isinstance(s_dim, bool)
                        and isinstance(d_dim, int)
                        and not isinstance(d_dim, bool)
                        and s_dim != d_dim
                    ):
                        errors.append({
                            "code": "tensor_shape_incompatible",
                            "detail": f"Tensor shape mismatch on edge '{src} -> {dst}' at axis {dim_idx}: {src_shape} vs {dst_shape}.",
                        })
                        break

    if connections and not any(e["code"] in {"invalid_component_connection", "tensor_shape_incompatible"} for e in errors):
        passed.append({"check": "tensor_shape_compatibility", "detail": "Computable component connections and dimensions align cleanly."})

    # 4. Dataset compatibility checks
    if dataset_inspection:
        facts = dataset_inspection.get("measured_facts") or {}
        modality = facts.get("modality")
        input_spec = spec.get("input_specification") or {}
        declared_modality = str(input_spec.get("modality") or modality or "").lower()
        if modality and declared_modality and modality != declared_modality:
            errors.append({
                "code": "dataset_modality_mismatch",
                "detail": f"Dataset modality '{modality}' does not match model input modality '{declared_modality}'.",
            })
        elif modality:
            passed.append({"check": "dataset_compatibility", "detail": f"Architecture input aligns with dataset modality '{modality}'."})

        if dataset_inspection.get("validation_status") == "invalid":
            errors.append({
                "code": "dataset_invalid",
                "detail": "Associated dataset version currently fails validation.",
            })

    # 5. Methodology alignment checks
    if methodology:
        meth_metrics = {str(m).strip().lower() for m in (methodology.get("evaluation_metrics") or [])}
        arch_metrics = {str(m).strip().lower() for m in (spec.get("evaluation_metrics") or [])}
        if meth_metrics and arch_metrics and not (meth_metrics & arch_metrics):
            warnings.append({
                "code": "methodology_metric_mismatch",
                "detail": f"Architecture metrics {sorted(arch_metrics)} do not overlap methodology metrics {sorted(meth_metrics)}.",
            })
        else:
            passed.append({"check": "methodology_compatibility", "detail": "Architecture evaluation metrics align with approved methodology."})

    # 6. Environment & resource check
    estimates = estimate_model_resources(spec, environment=environment)
    if environment:
        env_fw = normalize_framework(environment.get("framework"))
        if env_fw and env_fw != "none" and env_fw != normalize_framework(framework):
            warnings.append({
                "code": "environment_framework_mismatch",
                "detail": f"Target environment uses framework '{env_fw}', while architecture targets '{framework}'.",
            })
        if estimates.get("batch_size_feasible") is False:
            errors.append({
                "code": "resource_constraints_exceeded",
                "detail": "Approximate training memory exceeds estimated environment capacity at default batch size.",
            })
            recommendations.append("Reduce layer widths, batch size, or select gradient checkpointing.")

    # 7. Domain plugin architecture checks
    plugin = domain_registry.get(str(spec.get("domain_id") or "general")) or domain_registry.require("general")
    for finding in plugin.validate_architecture_domain(spec):
        if finding.get("severity") == "error":
            errors.append({"code": finding["code"], "detail": finding["detail"]})
        else:
            warnings.append({"code": finding["code"], "detail": finding["detail"]})

    valid = len(errors) == 0
    status = "invalid" if not valid else ("valid_with_warnings" if warnings else "valid")
    return {
        "valid": valid,
        "status": status,
        "execution_verified": False,
        "validation_disclaimer": "Specification validity confirms structural/schema compatibility only; runtime execution must be tested separately.",
        "passed_checks": passed,
        "warnings": warnings,
        "errors": errors,
        "recommendations": list(dict.fromkeys(recommendations)),
        "estimated_resources": estimates,
    }
