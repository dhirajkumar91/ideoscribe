"""Multi-candidate model architecture specification generator using LLMProvider."""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import BaseModel, ValidationError

from research_core.domains.builtin import create_default_domain_registry
from research_core.exceptions import (
    AnalysisParsingError,
    ResearchInputValidationError,
    validation_issues,
)
from research_core.providers.llm.base import LLMProvider
from research_core.schemas.model_architecture import (
    ArchitectureCandidateBundle,
)
from research_core.services.model_management.component_registry import (
    ArchitectureComponentRegistry,
    create_default_component_registry,
)
from research_core.utils.json_parser import parse_json_response
from research_core.utils.llm_output import as_list, as_text, normalize_complexity, normalize_model_strategy, pick_items


# ---- Compact branch-free response schema for Gemini structured output ----
class _GeminiArchComponentSchema(BaseModel):
    component_id: str
    registry_key: str
    category: str
    description: str
    config_json: str
    input_shape: list[str]
    output_shape: list[str]


class _GeminiArchConnectionSchema(BaseModel):
    source: str
    target: str


class _GeminiArchCandidateSchema(BaseModel):
    model_name: str
    description: str
    architecture_type: str
    model_strategy: str
    pretrained_justification: str
    technical_rationale: str
    input_shape: list[str]
    output_shape: list[str]
    components: list[_GeminiArchComponentSchema]
    component_connections: list[_GeminiArchConnectionSchema]
    loss_functions: list[str]
    evaluation_metrics: list[str]
    limitations: list[str]
    expected_advantages: list[str]
    suggested_baselines: list[str]
    suggested_ablation_studies: list[str]
    implementation_complexity: str


class _GeminiArchResponseSchema(BaseModel):
    candidates: list[_GeminiArchCandidateSchema]


# "batch x 1 x T", "batch × 64", "batch, 64, T": separators between dimensions.
# A plain "x" counts only with spaces around it, so names like "max_len" stay whole.
_SHAPE_SEPARATOR = re.compile(r"\s+[x×]\s+|\s*×\s*|\s*,\s*")


def _shape_parts(text: str) -> list[str]:
    """Split one shape written as text into its dimensions."""
    text = text.strip()
    if len(text) > 1 and text[0] + text[-1] in ("()", "[]") and _SHAPE_SEPARATOR.search(text[1:-1]):
        text = text[1:-1]
    return [part.strip() for part in _SHAPE_SEPARATOR.split(text) if part.strip()]


def _coerce_shape_list(raw: Any) -> list[int | str] | None:
    """A shape as a list of dimensions.

    Models sometimes write a whole shape as one string ("batch x 1 x T"), either
    alone or as the only list item. Left as is, that reads as a rank-1 tensor
    and fails the rank checks, so it is split into its dimensions.
    """
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return None
    out: list[int | str] = []
    for item in raw:
        if isinstance(item, bool):
            continue
        if isinstance(item, int):
            out.append(item)
        elif isinstance(item, str):
            for text in _shape_parts(item):
                try:
                    out.append(int(text))
                except ValueError:
                    out.append(text)
    return out or None


def _coerce_dict(raw: Any, *, summary_key: str = "summary") -> dict[str, Any]:
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            pass
        return {summary_key: raw.strip()}
    return {}


def _coerce_str_list(raw: Any) -> list[str]:
    return as_list(raw)


def _normalize_candidate_dict(
    cand: dict[str, Any],
    *,
    hypothesis: dict[str, Any],
    solution_design: dict[str, Any],
    methodology: dict[str, Any],
    domain_id: str,
    framework: str,
) -> dict[str, Any]:
    raw_spec = cand.get("architecture_spec")
    spec_in = dict(raw_spec) if isinstance(raw_spec, dict) else dict(cand)

    spec_in.setdefault("research_hypothesis_id", str(hypothesis.get("id") or ""))
    spec_in.setdefault("solution_design_id", str(solution_design.get("id") or ""))
    spec_in.setdefault("methodology_id", str(methodology.get("id") or ""))
    spec_in.setdefault("domain_id", domain_id)
    spec_in["framework"] = framework
    if spec_in.get("model_strategy") or cand.get("model_strategy"):
        spec_in["model_strategy"] = normalize_model_strategy(spec_in.get("model_strategy") or cand.get("model_strategy"))

    if not str(spec_in.get("architecture_type") or "").strip():
        spec_in["architecture_type"] = (
            "pretrained_backbone"
            if spec_in.get("model_strategy") == "pretrained_adaptation"
            else "custom_neural_architecture"
        )

    # Support both nested `input_specification` dict and flat `input_shape`/`input_modality` from Gemini schema
    if not isinstance(spec_in.get("input_specification"), dict) or not spec_in.get("input_specification"):
        in_shape = _coerce_shape_list(spec_in.pop("input_shape", None))
        in_mod = str(spec_in.pop("input_modality", "") or "").strip()
        if isinstance(spec_in.get("input_specification"), str):
            spec_in["input_specification"] = _coerce_dict(spec_in["input_specification"])
        elif in_shape or in_mod:
            spec_in["input_specification"] = {
                **({"shape": in_shape} if in_shape else {}),
                **({"modality": in_mod} if in_mod else {}),
            }

    if not isinstance(spec_in.get("output_specification"), dict) or not spec_in.get("output_specification"):
        out_shape = _coerce_shape_list(spec_in.pop("output_shape", None))
        out_desc = str(spec_in.pop("output_description", "") or "").strip()
        if isinstance(spec_in.get("output_specification"), str):
            spec_in["output_specification"] = _coerce_dict(spec_in["output_specification"])
        elif out_shape or out_desc:
            spec_in["output_specification"] = {
                **({"shape": out_shape} if out_shape else {}),
                **({"description": out_desc} if out_desc else {}),
            }

    # Normalize components (including config_json + string shapes from Gemini compact schema)
    raw_comps = spec_in.get("components")
    if isinstance(raw_comps, list):
        norm_comps: list[dict[str, Any]] = []
        for idx, comp in enumerate(raw_comps):
            if not isinstance(comp, dict):
                continue
            c = dict(comp)
            if not isinstance(c.get("config"), dict):
                c["config"] = _coerce_dict(c.pop("config_json", None), summary_key="raw")
            else:
                c.pop("config_json", None)
            if c.get("input_shape") is not None:
                c["input_shape"] = _coerce_shape_list(c["input_shape"])
            if c.get("output_shape") is not None:
                c["output_shape"] = _coerce_shape_list(c["output_shape"])
            c["activation"] = str(c.get("activation") or "").strip() or None
            c["normalization"] = str(c.get("normalization") or "").strip() or None
            c["component_id"] = str(c.get("component_id") or f"comp_{idx + 1}").strip()
            norm_comps.append(c)
        spec_in["components"] = norm_comps

    raw_conns = spec_in.get("component_connections")
    if isinstance(raw_conns, list):
        norm_conns: list[dict[str, Any]] = []
        for edge in raw_conns:
            if not isinstance(edge, dict):
                continue
            e = dict(edge)
            if "tensor_shape" in e and e["tensor_shape"] is not None:
                e["tensor_shape"] = _coerce_shape_list(e["tensor_shape"])
            norm_conns.append(e)
        spec_in["component_connections"] = norm_conns

    opt_sum = str(spec_in.pop("optimization_summary", "") or "").strip()
    if opt_sum and not isinstance(spec_in.get("optimization_strategy"), dict):
        spec_in["optimization_strategy"] = {"summary": opt_sum}
    mem_notes = str(spec_in.pop("memory_estimate_notes", "") or "").strip()
    if mem_notes and not isinstance(spec_in.get("expected_memory_requirements"), dict):
        spec_in["expected_memory_requirements"] = {"estimate_notes": mem_notes, "is_estimate": True}
    cmp_notes = str(spec_in.pop("complexity_estimate_notes", "") or "").strip()
    if cmp_notes and not isinstance(spec_in.get("computational_complexity_estimates"), dict):
        spec_in["computational_complexity_estimates"] = {"estimate_notes": cmp_notes, "is_estimate": True}

    spec_in["loss_functions"] = _coerce_str_list(spec_in.get("loss_functions"))
    spec_in["evaluation_metrics"] = _coerce_str_list(
        spec_in.get("evaluation_metrics") or methodology.get("evaluation_metrics")
    )
    spec_in["limitations"] = _coerce_str_list(spec_in.get("limitations"))
    spec_in["assumptions"] = _coerce_str_list(spec_in.get("assumptions"))
    spec_in["activation_functions"] = _coerce_str_list(spec_in.get("activation_functions"))
    spec_in["normalization"] = _coerce_str_list(spec_in.get("normalization"))
    spec_in["attention_mechanisms"] = _coerce_str_list(spec_in.get("attention_mechanisms"))
    spec_in["fusion_mechanisms"] = _coerce_str_list(spec_in.get("fusion_mechanisms"))

    complexity = normalize_complexity(cand.get("implementation_complexity") or spec_in.get("implementation_complexity"))

    ds_compat = _coerce_dict(cand.get("dataset_compatibility") or cand.get("dataset_compatibility_notes"))
    comp_feas = _coerce_dict(cand.get("compute_feasibility") or cand.get("compute_feasibility_notes"))

    expected_lims = _coerce_str_list(cand.get("expected_limitations")) or list(spec_in["limitations"])

    return {
        "architecture_spec": spec_in,
        "technical_rationale": as_text(
            cand.get("technical_rationale")
            or cand.get("rationale")
            or solution_design.get("technical_reasoning")
            or spec_in.get("description")
            or solution_design.get("proposed_approach")
        ),
        "expected_advantages": _coerce_str_list(cand.get("expected_advantages")),
        "expected_limitations": expected_lims,
        "dataset_compatibility": ds_compat,
        "compute_feasibility": comp_feas,
        "implementation_complexity": complexity,
        "estimated_resource_requirements": _coerce_dict(cand.get("estimated_resource_requirements")),
        "suggested_baselines": _coerce_str_list(cand.get("suggested_baselines")),
        "suggested_ablation_studies": _coerce_str_list(cand.get("suggested_ablation_studies")),
        "unresolved_assumptions": _coerce_str_list(cand.get("unresolved_assumptions")),
        "gap_alignment_summary": as_text(cand.get("gap_alignment_summary")),
        "hypothesis_alignment_summary": as_text(cand.get("hypothesis_alignment_summary")),
    }


def generate_architecture_candidates(
    *,
    provider: LLMProvider,
    hypothesis: dict[str, Any],
    solution_design: dict[str, Any],
    methodology: dict[str, Any],
    dataset_inspection: dict[str, Any] | None = None,
    environment: dict[str, Any] | None = None,
    snapshot_context: dict[str, Any] | None = None,
    domain_id: str = "general",
    framework: str = "pytorch",
    requested_strategies: list[str] | None = None,
    count: int = 2,
    registry: ArchitectureComponentRegistry | None = None,
    model: str | None = None,
) -> list[ArchitectureCandidateBundle]:
    """Propose Pydantic-validated candidate architecture specifications without executing code."""
    reg = registry or create_default_component_registry()
    domain_registry = create_default_domain_registry()
    plugin = domain_registry.get(domain_id) or domain_registry.require("general")

    default_strategy = str(solution_design.get("model_strategy") or "custom_from_scratch")
    strategies = requested_strategies or [default_strategy]
    forbid_pretrained = "custom_from_scratch" in strategies and "pretrained_adaptation" not in strategies

    prompt = (
        "You are a principal neural & algorithmic systems architect creating machine-readable "
        "architecture specifications (SPECIFICATION ONLY; do NOT write executable Python files or fabricate benchmarks).\n\n"
        f"TARGET STRATEGIES: {json.dumps(strategies)}\n"
        f"TARGET FRAMEWORK: {framework}\n"
        "STRICT RULES:\n"
        "1. Respect TARGET STRATEGIES. Never silently convert `custom_from_scratch` or `hybrid_architecture` into `pretrained_adaptation`.\n"
        "2. If a candidate uses `pretrained_adaptation`, `pretrained_justification` MUST be non-empty explaining why scratch/hybrid is insufficient.\n"
        "3. Every component in `components` MUST use a `registry_key` from AVAILABLE COMPONENTS below, include ALL `required_config_keys` in `config_json` (a valid JSON object string), and preserve exact matching adjacent tensor feature/channel dims along `component_connections`.\n"
        "4. Label every memory/FLOP/parameter figure as an estimate with explicit assumptions; NEVER invent measured accuracy/F1 scores.\n"
        "5. Provide non-empty `architecture_type`, `input_shape`, `output_shape`, `components`, `component_connections`, `loss_functions`, `evaluation_metrics`, `limitations`, and `expected_limitations`.\n\n"
        f"DOMAIN GUIDANCE ({plugin.domain_id}):\n"
        + json.dumps({
            "guidance": plugin.architecture_design_guidance(),
            "suitable_categories": plugin.suitable_component_categories(),
            "io_conventions": plugin.architecture_io_conventions(),
        }, ensure_ascii=False, indent=2)
        + "\n\nAVAILABLE COMPONENTS (use exact `key` as `registry_key` and include ALL `required_config_keys` in `config_json`):\n"
        + json.dumps([
            {
                "key": c["key"],
                "category": c["category"],
                "required_config_keys": c["required_config_keys"],
                "supported_frameworks": c["supported_frameworks"],
            }
            for c in reg.list_all()
        ], ensure_ascii=False)
        + ("\n\nAPPROVED IMMUTABLE GAP SNAPSHOT:\n" + json.dumps(snapshot_context, ensure_ascii=False, default=str)[:3000] if snapshot_context else "")
        + "\n\nAPPROVED CONTEXT:\n"
        + json.dumps({
            "hypothesis_id": hypothesis.get("id"),
            "hypothesis_statement": hypothesis.get("hypothesis_statement"),
            "solution_design_id": solution_design.get("id"),
            "solution_strategy": solution_design.get("model_strategy"),
            "proposed_approach": solution_design.get("proposed_approach"),
            "methodology_id": methodology.get("id"),
            "methodology_proposed_method": methodology.get("proposed_method"),
            "methodology_architecture": methodology.get("architecture_description"),
            "methodology_metrics": methodology.get("evaluation_metrics"),
            "dataset_facts": (dataset_inspection or {}).get("measured_facts") or {},
            "environment": {
                "id": (environment or {}).get("id"),
                "device_type": (environment or {}).get("device_type"),
                "framework": (environment or {}).get("framework"),
            } if environment else None,
        }, ensure_ascii=False, default=str)[:5000]
        + f"\n\nGenerate {min(max(int(count), 1), 4)} candidate(s) matching the response schema with key `candidates`."
    )

    raw = provider.generate(
        prompt,
        model=model,
        temperature=0.2,
        response_mime_type="application/json",
        response_schema=_GeminiArchResponseSchema,
    )
    try:
        candidates = pick_items(
            parse_json_response(raw.text),
            ("candidates", "architectures", "architecture_candidates", "models"),
            required=("architecture_spec", "components", "architecture_name", "name"),
            limit=5,
        )
    except AnalysisParsingError as exc:
        raise AnalysisParsingError(f"Failed to parse generated architecture candidates: {exc}") from exc
    if not candidates:
        raise AnalysisParsingError("Generated architecture candidates contained no candidates.")

    bundles: list[ArchitectureCandidateBundle] = []
    skipped: list[str] = []
    rejected_pretrained = 0
    for cand in candidates:
        normalized = _normalize_candidate_dict(
            cand,
            hypothesis=hypothesis,
            solution_design=solution_design,
            methodology=methodology,
            domain_id=plugin.domain_id,
            framework=framework,
        )
        spec_in = normalized["architecture_spec"]
        if forbid_pretrained and (
            spec_in.get("model_strategy") == "pretrained_adaptation"
            or (
                isinstance(spec_in.get("pretrained_provenance"), dict)
                and str(spec_in["pretrained_provenance"].get("backbone_name") or "").strip()
            )
        ):
            # A pretrained candidate when a from-scratch model was asked for is dropped.
            rejected_pretrained += 1
            continue
        try:
            bundles.append(ArchitectureCandidateBundle.model_validate(normalized))
        except ValidationError as exc:
            # One malformed candidate must not discard the valid ones.
            skipped.append(str(validation_issues(exc)))
    if bundles:
        return bundles
    if rejected_pretrained and not skipped:
        raise ResearchInputValidationError(
            "Generator attempted to substitute pretrained_adaptation when custom_from_scratch was requested."
        )
    raise AnalysisParsingError(
        f"Generated candidate failed ArchitectureSpecification validation: {'; '.join(skipped)[:500]}"
    )
