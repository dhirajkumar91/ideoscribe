"""Multi-candidate model architecture specification generator using LLMProvider."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from research_core.domains.builtin import create_default_domain_registry
from research_core.exceptions import (
    AnalysisParsingError,
    ResearchInputValidationError,
    validation_issues,
)
from research_core.providers.llm.base import LLMProvider
from research_core.schemas.model_architecture import (
    ArchitectureCandidateBundle,
    ArchitectureSpecification,
)
from research_core.services.model_management.component_registry import (
    ArchitectureComponentRegistry,
    create_default_component_registry,
)
from research_core.utils.json_parser import parse_json_response


class _GeneratedCandidatesWrapper(BaseModel):
    candidates: list[dict[str, Any]] = Field(min_length=1, max_length=5)


def generate_architecture_candidates(
    *,
    provider: LLMProvider,
    hypothesis: dict[str, Any],
    solution_design: dict[str, Any],
    methodology: dict[str, Any],
    dataset_inspection: dict[str, Any] | None = None,
    environment: dict[str, Any] | None = None,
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
    if "custom_from_scratch" in strategies and "pretrained_adaptation" not in strategies:
        forbid_pretrained = True
    else:
        forbid_pretrained = False

    spec_schema = ArchitectureSpecification.model_json_schema()
    prompt = (
        "You are a principal neural & algorithmic systems architect creating machine-readable "
        "architecture specifications (SPECIFICATION ONLY; do NOT write executable Python files or fabricate benchmarks).\n\n"
        f"TARGET STRATEGIES: {json.dumps(strategies)}\n"
        f"TARGET FRAMEWORK: {framework}\n"
        "STRICT RULES:\n"
        "1. Respect TARGET STRATEGIES. Never silently convert `custom_from_scratch` or `hybrid_architecture` into `pretrained_adaptation`.\n"
        "2. If a candidate uses `pretrained_adaptation`, `pretrained_justification` MUST be non-empty explaining why scratch/hybrid is insufficient.\n"
        "3. Every component in `components` MUST use a `registry_key` from AVAILABLE COMPONENTS below.\n"
        "4. Label every memory/FLOP/parameter figure as an estimate with explicit assumptions; NEVER invent measured accuracy/F1 scores.\n"
        "5. Provide explicit `input_specification`, `output_specification`, `component_connections`, `loss_functions`, `evaluation_metrics`, and `limitations`.\n\n"
        f"DOMAIN GUIDANCE ({plugin.domain_id}):\n"
        + json.dumps({
            "guidance": plugin.architecture_design_guidance(),
            "suitable_categories": plugin.suitable_component_categories(),
            "io_conventions": plugin.architecture_io_conventions(),
        }, ensure_ascii=False, indent=2)
        + "\n\nAVAILABLE COMPONENTS:\n"
        + json.dumps([
            {
                "key": c["key"],
                "category": c["category"],
                "required_config_keys": c["required_config_keys"],
                "supported_frameworks": c["supported_frameworks"],
            }
            for c in reg.list_all()
        ], ensure_ascii=False)
        + "\n\nAPPROVED CONTEXT:\n"
        + json.dumps({
            "hypothesis_id": hypothesis.get("id"),
            "hypothesis_statement": hypothesis.get("hypothesis_statement"),
            "solution_design_id": solution_design.get("id"),
            "solution_strategy": solution_design.get("model_strategy"),
            "proposed_approach": solution_design.get("proposed_approach"),
            "methodology_id": methodology.get("id"),
            "methodology_metrics": methodology.get("evaluation_metrics"),
            "dataset_facts": (dataset_inspection or {}).get("measured_facts") or {},
            "environment": {
                "id": (environment or {}).get("id"),
                "device_type": (environment or {}).get("device_type"),
                "framework": (environment or {}).get("framework"),
            } if environment else None,
        }, ensure_ascii=False, default=str)[:5000]
        + f"\n\nGenerate {min(max(int(count), 1), 4)} candidate(s) as one JSON object with key `candidates` where each item has: "
        "`architecture_spec` matching schema, `technical_rationale`, `expected_advantages`, `expected_limitations`, "
        "`dataset_compatibility`, `compute_feasibility`, `implementation_complexity` (low|medium|high), "
        "`estimated_resource_requirements`, `suggested_baselines`, `suggested_ablation_studies`, `unresolved_assumptions`, "
        "`gap_alignment_summary`, `hypothesis_alignment_summary`.\n\n"
        "ARCHITECTURE_SPEC SCHEMA:\n"
        + json.dumps(spec_schema, ensure_ascii=False)[:3500]
    )

    raw = provider.generate(
        prompt,
        model=model,
        temperature=0.2,
        response_mime_type="application/json",
    )
    try:
        parsed = parse_json_response(raw.text)
        wrapped = _GeneratedCandidatesWrapper.model_validate(parsed)
    except (AnalysisParsingError, ValidationError) as exc:
        raise AnalysisParsingError(f"Failed to parse generated architecture candidates: {exc}") from exc

    bundles: list[ArchitectureCandidateBundle] = []
    for cand in wrapped.candidates:
        spec_in = dict(cand.get("architecture_spec") or {})
        spec_in.setdefault("research_hypothesis_id", str(hypothesis.get("id") or ""))
        spec_in.setdefault("solution_design_id", str(solution_design.get("id") or ""))
        spec_in.setdefault("methodology_id", str(methodology.get("id") or ""))
        spec_in.setdefault("domain_id", plugin.domain_id)
        spec_in.setdefault("framework", framework)
        if forbid_pretrained and spec_in.get("model_strategy") == "pretrained_adaptation":
            raise ResearchInputValidationError(
                "Generator attempted to substitute pretrained_adaptation when custom_from_scratch was requested."
            )
        try:
            bundle = ArchitectureCandidateBundle.model_validate({
                **cand,
                "architecture_spec": spec_in,
            })
        except ValidationError as exc:
            raise AnalysisParsingError(
                f"Generated candidate failed ArchitectureSpecification validation: {validation_issues(exc)}"
            ) from exc
        bundles.append(bundle)
    return bundles
