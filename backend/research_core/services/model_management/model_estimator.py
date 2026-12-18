"""Approximate model parameter and memory estimation (never fabricated benchmark scores)."""

from __future__ import annotations

from typing import Any


def _estimate_component_params(comp: dict[str, Any]) -> tuple[int | None, str]:
    category = str(comp.get("category") or "").lower()
    cfg = comp.get("config") or {}

    if category in {"input", "activation", "pooling", "output"}:
        return 0, f"{category}: parameter-free structural node"

    if category == "dense":
        in_f = cfg.get("in_features")
        out_f = cfg.get("out_features")
        if isinstance(in_f, int) and isinstance(out_f, int) and in_f > 0 and out_f > 0:
            bias = out_f if cfg.get("bias", True) else 0
            return (in_f * out_f) + bias, "dense weight + bias"

    if category == "classification_head":
        in_f = cfg.get("in_features")
        num_cls = cfg.get("num_classes")
        if isinstance(in_f, int) and isinstance(num_cls, int) and in_f > 0 and num_cls > 0:
            return (in_f * num_cls) + num_cls, "classification linear head"

    if category == "regression_head":
        in_f = cfg.get("in_features")
        out_dim = cfg.get("output_dim", 1)
        if isinstance(in_f, int) and isinstance(out_dim, int) and in_f > 0 and out_dim > 0:
            return (in_f * out_dim) + out_dim, "regression linear head"

    if category == "convolution":
        in_c = cfg.get("in_channels")
        out_c = cfg.get("out_channels")
        k = cfg.get("kernel_size")
        key = str(comp.get("registry_key") or "").lower()
        if isinstance(in_c, int) and isinstance(out_c, int) and isinstance(k, int) and in_c > 0 and out_c > 0 and k > 0:
            kernel_area = (k * k) if "2d" in key else k
            return (in_c * out_c * kernel_area) + out_c, "convolution kernel + bias"

    if category == "embedding":
        n_emb = cfg.get("num_embeddings")
        dim = cfg.get("embedding_dim")
        if isinstance(n_emb, int) and isinstance(dim, int) and n_emb > 0 and dim > 0:
            return n_emb * dim, "embedding lookup table"

    if category == "attention":
        d_model = cfg.get("embed_dim")
        if isinstance(d_model, int) and d_model > 0:
            return (4 * d_model * d_model) + (4 * d_model), "Q/K/V/O multi-head attention projections"

    if category == "transformer_block":
        d_model = cfg.get("d_model")
        d_ff = cfg.get("dim_feedforward") or (4 * d_model if isinstance(d_model, int) else None)
        layers = int(cfg.get("num_layers") or 1)
        if isinstance(d_model, int) and isinstance(d_ff, int) and d_model > 0 and d_ff > 0:
            per_layer = (4 * d_model * d_model) + (2 * d_model * d_ff) + (4 * d_model)
            return per_layer * max(1, layers), f"{max(1, layers)}x transformer encoder layer(s)"

    if category == "recurrent":
        in_s = cfg.get("input_size")
        hid = cfg.get("hidden_size")
        layers = int(cfg.get("num_layers") or 1)
        dirs = 2 if cfg.get("bidirectional") else 1
        if isinstance(in_s, int) and isinstance(hid, int) and in_s > 0 and hid > 0:
            approx = dirs * 3 * hid * (in_s + hid + 2) * max(1, layers)
            return approx, "GRU-style recurrent gates"

    if category == "normalization":
        shape = cfg.get("normalized_shape")
        if isinstance(shape, int) and shape > 0:
            return 2 * shape, "gamma + beta scale/shift"

    return None, f"{category}: insufficient explicit dimensions to estimate parameter count"


def estimate_model_resources(
    spec: dict[str, Any],
    *,
    environment: dict[str, Any] | None = None,
    batch_size: int = 32,
) -> dict[str, Any]:
    """Produce explicitly labeled approximate resource estimates from architecture components."""
    components = spec.get("components") or []
    total_params = 0
    unknown_components: list[str] = []
    notes: list[str] = []

    for comp in components:
        params, reason = _estimate_component_params(comp)
        if params is None:
            unknown_components.append(comp.get("component_id") or reason)
        else:
            total_params += params
            if params > 0:
                notes.append(f"{comp.get('component_id')}: ~{params:,} ({reason})")

    if unknown_components and total_params == 0:
        return {
            "is_approximate": True,
            "estimation_status": "insufficient_dimensions",
            "estimated_parameters": None,
            "estimated_model_memory_mb": None,
            "estimated_training_memory_mb": None,
            "flops_estimate": "unavailable",
            "batch_size_feasible": None,
            "assumptions": [
                "Component dimensions were omitted or symbolic; accurate parameter, FLOP, and memory estimates cannot be computed."
            ],
            "unknown_components": unknown_components,
        }

    # Approximate FP32 weights (4 bytes/param); Adam training state + gradients + conservative 2x activation buffer (~16 bytes + activations)
    model_mem_mb = round((total_params * 4) / (1024 ** 2), 4)
    # Factor batch_size lightly for activation overhead while staying clearly labeled approximate
    training_mem_mb = round(((total_params * 16) / (1024 ** 2)) + (max(1, batch_size) * max(0.5, model_mem_mb * 0.25)), 4)

    batch_feasible: bool | None = None
    feasibility_note = "No environment memory capacity supplied for batch-size feasibility check."
    if environment:
        device_type = str(environment.get("device_type") or "cpu").lower()
        if device_type in {"cuda", "gpu"}:
            gpu_vram_mb = (environment.get("validation_report") or {}).get("gpu_vram_mb")
            if isinstance(gpu_vram_mb, (int, float)) and gpu_vram_mb > 0:
                batch_feasible = training_mem_mb <= (float(gpu_vram_mb) * 0.85)
                feasibility_note = f"Compared approximate training memory ({training_mem_mb} MB) against 85% of VRAM ({gpu_vram_mb} MB)."
        else:
            # Conservative CPU training bound (4 GB reference threshold if exact available RAM not cached in env record)
            batch_feasible = training_mem_mb <= 4096.0
            feasibility_note = f"Compared approximate CPU training memory ({training_mem_mb} MB) against 4096 MB baseline."

    assumptions = [
        "All figures are pre-implementation structural estimates, not measured runtime telemetry.",
        "Assumes FP32 weights (4 bytes/param) and Adam-style optimizer states (~4x parameter memory plus heuristic batch activations).",
        "FLOPs are not estimated without fixed batch sequence/spatial dimensions.",
        feasibility_note,
    ]
    if unknown_components:
        assumptions.append(f"Excluded unquantified component(s): {', '.join(unknown_components)}.")

    return {
        "is_approximate": True,
        "estimation_status": "partial_estimate" if unknown_components else "estimated",
        "estimated_parameters": total_params,
        "estimated_model_memory_mb": model_mem_mb,
        "estimated_training_memory_mb": training_mem_mb,
        "assumed_batch_size": max(1, int(batch_size)),
        "flops_estimate": "unavailable_without_fixed_runtime_shapes",
        "batch_size_feasible": batch_feasible,
        "assumptions": assumptions,
        "component_breakdown": notes,
        "unknown_components": unknown_components,
    }
