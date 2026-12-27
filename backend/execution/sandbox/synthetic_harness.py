"""The app's own quick check of generated model code, run on synthetic data.

"Run Synthetic Validation" asks whether the approved code works at all,
before any dataset exists: can the model be imported and built, does a batch
of random input of the declared shape go forward through it, and do gradients
flow back. The check script below belongs to the app, not to the project's
code: the worker writes it next to the verified code snapshot when the job
runs, so the approved, checksummed snapshot itself is never changed.
"""

from __future__ import annotations

from research_core.schemas.execution import ExecutionRequestConfig

SYNTHETIC_ENTRY_POINT = "src/evaluation/validate_runtime.py"


def is_synthetic_request(request: ExecutionRequestConfig) -> bool:
    """A run of the app's synthetic check rather than of the project's own code."""
    execution_type = str((request.training_config or {}).get("execution_type") or "").lower()
    return execution_type == "synthetic" and request.entry_point == SYNTHETIC_ENTRY_POINT


HARNESS_SOURCE = r'''"""Synthetic runtime check provided by the app (not part of your project code).

Builds the model, sends one batch of random input of the declared shape
through it and back, and writes the outcome to synthetic_validation.json.
It uses no real data, so it proves the code runs, not that the model is good.
"""

import json
import os
import re
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
OUTPUT_DIR = Path(os.environ.get("TOPICDOC_OUTPUT_DIR", "/workspace/output"))
BATCH_SIZE = int(os.environ.get("TOPICDOC_BATCH_SIZE", "4"))
SEED = int(os.environ.get("TOPICDOC_SEED", "42"))
# Used for named dimensions such as "waveform_length" that have no fixed size.
DEFAULT_DIM = int(os.environ.get("TOPICDOC_SYNTHETIC_DIM", "256"))


def report(status, **details):
    result = {"status": status, **details}
    try:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        (OUTPUT_DIR / "synthetic_validation.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    except OSError:
        pass
    print(json.dumps(result, default=str))
    return result


def safe_identifier(name):
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", str(name).strip())
    if not cleaned or cleaned[0].isdigit():
        cleaned = f"Model_{cleaned}"
    return cleaned


def input_shape(spec):
    declared = (spec.get("input_specification") or {}).get("shape")
    if not declared:
        for comp in spec.get("components") or []:
            if comp.get("input_shape"):
                declared = comp["input_shape"]
                break
    if isinstance(declared, str):
        declared = [part for part in re.split(r"\s+[x×]\s+|\s*,\s*", declared.strip("()[] ")) if part]
    dims = []
    for index, dim in enumerate(declared or ["batch", DEFAULT_DIM]):
        text = str(dim).strip()
        if isinstance(dim, int) and dim > 0:
            dims.append(dim)
        elif text.isdigit() and int(text) > 0:
            dims.append(int(text))
        elif index == 0 or "batch" in text.lower():
            dims.append(BATCH_SIZE)
        else:
            dims.append(DEFAULT_DIM)
    return dims


def first_tensor(value, torch):
    if isinstance(value, torch.Tensor):
        return value
    if isinstance(value, dict):
        value = list(value.values())
    if isinstance(value, (list, tuple)):
        for item in value:
            found = first_tensor(item, torch)
            if found is not None:
                return found
    return None


def main():
    spec = json.loads((ROOT / "architecture.json").read_text(encoding="utf-8"))
    framework = str(spec.get("framework") or "pytorch").lower()
    from src.models import model as model_module

    if framework != "pytorch":
        report("passed_import_only", framework=framework,
               note="The model code imports. The forward/backward check currently supports PyTorch only.")
        return 0

    import torch

    torch.manual_seed(SEED)
    class_name = safe_identifier(spec.get("model_name") or "ResearchModel")
    model_class = getattr(model_module, class_name, None)
    if model_class is None:
        candidates = [obj for obj in vars(model_module).values()
                      if isinstance(obj, type) and issubclass(obj, torch.nn.Module)
                      and obj.__module__ == model_module.__name__]
        model_class = candidates[-1] if candidates else None
    if model_class is None:
        report("failed", stage="build", error=f"No model class '{class_name}' found in src/models/model.py.")
        return 1

    config_class = getattr(model_module, "ModelConfig", None)
    model, build_errors = None, []
    for args in ([config_class()] if config_class else [], []):
        try:
            model = model_class(*args)
            break
        except TypeError as exc:
            build_errors.append(str(exc))
    if model is None:
        report("failed", stage="build", error="; ".join(build_errors))
        return 1

    dims = input_shape(spec)
    model.train()
    embeddings = [m for m in model.modules() if isinstance(m, torch.nn.Embedding)]
    x = torch.randn(*dims)
    try:
        output = model(x)
    except (RuntimeError, TypeError) as exc:
        # Token models expect whole-number ids, not floats; keep the ids inside
        # the smallest embedding's vocabulary so they are all valid.
        if not embeddings or not re.search(r"Long|Int|index|embedding", str(exc), re.IGNORECASE):
            raise
        vocab = max(1, min(e.num_embeddings for e in embeddings))
        x = torch.randint(0, vocab, dims)
        output = model(x)

    out = first_tensor(output, torch)
    if out is None:
        report("failed", stage="forward", input_shape=dims, error="The model returned no tensor.")
        return 1
    if not torch.isfinite(out.float()).all():
        report("failed", stage="forward", input_shape=dims, output_shape=list(out.shape),
               error="The model output contains NaN or infinite values.")
        return 1

    loss = out.float().mean()
    loss.backward()
    params = [p for p in model.parameters() if p.requires_grad]
    with_grad = sum(1 for p in params if p.grad is not None)
    report(
        "passed",
        model_class=model_class.__name__,
        input_shape=dims,
        input_dtype=str(x.dtype),
        output_shape=list(out.shape),
        trainable_parameters=sum(p.numel() for p in params),
        parameters_with_gradients=f"{with_grad}/{len(params)}",
        note="Synthetic data only: this shows the code runs end to end, not how well the model performs.",
    )
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 - report every failure to the researcher
        report("failed", error=f"{type(exc).__name__}: {exc}", traceback=traceback.format_exc()[-4000:])
        sys.exit(1)
'''
