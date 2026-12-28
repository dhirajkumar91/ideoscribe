"""Solution design engine supporting custom, hybrid, and justified pretrained approaches."""

from __future__ import annotations

import json
import logging
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from research_core.domains.base import ModelStrategy
from research_core.domains.builtin import create_default_domain_registry
from research_core.exceptions import (
    AnalysisParsingError,
    ResearchInputValidationError,
    validation_issues,
)
from research_core.ownership import (
    OwnershipContext,
    ResourceOwnershipRecord,
    authorize_resource_access,
)
from research_core.providers.llm.base import LLMProvider
from research_core.schemas.lifecycle import (
    ComplexityLevel,
    HypothesisData,
    SolutionDesignCreateInput,
    SolutionDesignData,
    SolutionDesignUpdateInput,
)
from research_core.utils.json_parser import parse_json_response
from research_core.utils.llm_output import (
    as_list,
    as_text,
    normalize_complexity,
    normalize_model_strategy,
    pick_items,
)

logger = logging.getLogger(__name__)


class _GeneratedSolutionDraft(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    model_strategy: ModelStrategy
    pretrained_justification: str = ""
    research_problem: str = Field(default="", max_length=4000)
    proposed_approach: str = Field(min_length=1, max_length=6000)
    technical_reasoning: str = Field(min_length=1, max_length=6000)
    expected_advantages: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(min_length=1)
    implementation_complexity: ComplexityLevel = "medium"
    dataset_requirements: list[str] = Field(default_factory=list)
    computational_requirements: dict[str, Any] | list[str] | str = Field(default_factory=dict)
    evaluation_metrics: list[str] = Field(default_factory=list)
    relevant_literature: list[str] = Field(default_factory=list)
    unresolved_questions: list[str] = Field(default_factory=list)


_LIST_FIELDS = (
    "expected_advantages",
    "limitations",
    "dataset_requirements",
    "evaluation_metrics",
    "relevant_literature",
    "unresolved_questions",
)
_TEXT_LIMITS = {
    "title": 300,
    "research_problem": 4000,
    "proposed_approach": 6000,
    "technical_reasoning": 6000,
}


class _GeneratedSolutionsWrapper(BaseModel):
    solutions: list[_GeneratedSolutionDraft] = Field(min_length=1, max_length=6)


class SolutionDesignService:
    """Generate, validate, edit, and approve technical solution designs for a hypothesis."""

    def __init__(self, provider: LLMProvider | None = None) -> None:
        self.provider = provider
        self.domain_registry = create_default_domain_registry()

    @staticmethod
    def _authorize_project(project_id: str, owner_id: str, ownership_context: OwnershipContext | None) -> None:
        if ownership_context is not None:
            authorize_resource_access(
                ownership_context,
                ResourceOwnershipRecord(
                    resource_id=project_id,
                    resource_type="project",
                    owner_id=owner_id,
                    project_id=project_id,
                ),
            )

    def create_solution(
        self,
        payload: SolutionDesignCreateInput | dict[str, Any],
        *,
        owner_id: str,
        ownership_context: OwnershipContext | None = None,
    ) -> SolutionDesignData:
        try:
            data = (
                payload
                if isinstance(payload, SolutionDesignCreateInput)
                else SolutionDesignCreateInput.model_validate(payload)
            )
        except ValidationError as exc:
            raise ResearchInputValidationError("Invalid solution design payload", validation_errors=validation_issues(exc)) from exc

        self._authorize_project(data.project_id, owner_id, ownership_context)

        return SolutionDesignData(
            project_id=data.project_id,
            owner_id=owner_id,
            hypothesis_id=data.hypothesis_id,
            title=data.title.strip(),
            model_strategy=data.model_strategy,
            pretrained_justification=data.pretrained_justification.strip(),
            research_problem=data.research_problem.strip(),
            proposed_approach=data.proposed_approach.strip(),
            technical_reasoning=data.technical_reasoning.strip(),
            expected_advantages=[item.strip() for item in data.expected_advantages if item and item.strip()],
            limitations=[item.strip() for item in data.limitations if item and item.strip()],
            implementation_complexity=data.implementation_complexity,
            dataset_requirements=[item.strip() for item in data.dataset_requirements if item and item.strip()],
            computational_requirements=data.computational_requirements,
            evaluation_metrics=[item.strip() for item in data.evaluation_metrics if item and item.strip()],
            relevant_literature=[item.strip() for item in data.relevant_literature if item and item.strip()],
            unresolved_questions=[item.strip() for item in data.unresolved_questions if item and item.strip()],
            status=data.status,
        )

    def generate_solutions(
        self,
        hypothesis: HypothesisData,
        *,
        domain_id: str = "general",
        strategies: list[str] | None = None,
        pretrained_justification: str = "",
        ownership_context: OwnershipContext | None = None,
        model: str | None = None,
    ) -> list[SolutionDesignData]:
        if self.provider is None:
            raise ResearchInputValidationError("LLMProvider is required to generate solution designs.")
        self._authorize_project(hypothesis.project_id, hypothesis.owner_id, ownership_context)

        requested_strategies = strategies or ["custom_from_scratch", "hybrid_architecture", "pretrained_adaptation"]
        supplied_justification = str(pretrained_justification or "").strip()
        if requested_strategies == ["pretrained_adaptation"] and not supplied_justification:
            raise ResearchInputValidationError(
                "pretrained_adaptation requires an explicit pretrained_justification explaining why custom_from_scratch or hybrid_architecture is insufficient.",
                validation_errors=[
                    {
                        "field_path": "pretrained_justification",
                        "error_type": "value_error",
                        "expected": "Non-empty justification string",
                    }
                ],
            )

        plugin = self.domain_registry.get(domain_id) or self.domain_registry.require("general")
        guidance = [item.model_dump() for item in plugin.model_strategy_guidance()]

        justification_note = (
            f"\nRESEARCHER PRETRAINED JUSTIFICATION: {supplied_justification}\n"
            if supplied_justification
            else ""
        )
        base_prompt = (
            "You are a principal research architect designing alternative candidate solutions "
            "for a scientific hypothesis.\n"
            f"Generate distinct candidate solutions covering these strategies: {json.dumps(requested_strategies)}.\n"
            "IMPORTANT DESIGN RULES:\n"
            "1. Do NOT default to fine-tuning or pretrained models; treat `custom_from_scratch` and `hybrid_architecture` as primary candidates.\n"
            "2. Whenever `model_strategy` is `pretrained_adaptation`, you MUST supply a non-empty `pretrained_justification` explaining why custom or hybrid approaches are insufficient.\n"
            "3. Do NOT claim a design is novel or superior without explicit cited evidence.\n"
            "4. List concrete `limitations` (non-empty array of strings) and `unresolved_questions` (array of strings) for every candidate.\n"
            "5. Every list field (`expected_advantages`, `limitations`, `dataset_requirements`, `evaluation_metrics`, `relevant_literature`, `unresolved_questions`) MUST be an array of plain strings, NOT objects.\n"
            "6. `implementation_complexity` MUST be one of: low, medium, high.\n"
            "7. `model_strategy` MUST be one of: custom_from_scratch, hybrid_architecture, pretrained_adaptation.\n"
            f"{justification_note}\n"
            f"DOMAIN STRATEGY GUIDANCE:\n{json.dumps(guidance, ensure_ascii=False, indent=2)}\n\n"
            f"HYPOTHESIS:\n{json.dumps(hypothesis.model_dump(mode='json'), ensure_ascii=False, default=str)}\n\n"
            "Return one JSON object with key `solutions` (list of objects having: `title`, `model_strategy`, "
            "`pretrained_justification`, `research_problem`, `proposed_approach`, `technical_reasoning`, "
            "`expected_advantages`, `limitations` (non-empty), `implementation_complexity` (low|medium|high), "
            "`dataset_requirements`, `computational_requirements`, `evaluation_metrics`, "
            "`relevant_literature`, `unresolved_questions`)."
        )

        wrapped: _GeneratedSolutionsWrapper | None = None
        last_issues: list[dict[str, str]] = []
        last_exc: Exception | None = None
        for attempt in range(2):
            prompt = base_prompt
            if attempt > 0:
                prompt += (
                    "\n\nCORRECTION REQUIRED: Your previous JSON response failed schema validation. "
                    "Preserve valid findings and regenerate the complete JSON object fixing only these issues:\n"
                    + json.dumps(last_issues, ensure_ascii=False)
                )
            raw = self.provider.generate(
                prompt,
                model=model,
                temperature=0.2,
                response_mime_type="application/json",
                response_schema=_GeneratedSolutionsWrapper,
            )
            try:
                parsed = parse_json_response(raw.text)
                candidate = _GeneratedSolutionsWrapper.model_validate(parsed)
                for idx, item in enumerate(candidate.solutions):
                    effective_just = item.pretrained_justification.strip() or (
                        supplied_justification if item.model_strategy == "pretrained_adaptation" else ""
                    )
                    if item.model_strategy == "pretrained_adaptation" and not effective_just:
                        raise AnalysisParsingError(
                            "Generated pretrained_adaptation solution omitted required pretrained_justification.",
                            validation_errors=[
                                {
                                    "field_path": f"solutions.{idx}.pretrained_justification",
                                    "error_type": "value_error",
                                    "expected": "Non-empty justification string for pretrained_adaptation",
                                }
                            ],
                            error_category="schema_validation",
                        )
                wrapped = candidate
                break
            except (AnalysisParsingError, ValidationError, ValueError) as exc:
                last_exc = exc
                if isinstance(exc, ValidationError):
                    last_issues = validation_issues(exc)
                    cat = "schema_validation"
                elif isinstance(exc, AnalysisParsingError):
                    last_issues = exc.validation_errors or [
                        {"field_path": "$", "error_type": "json_invalid", "expected": "Valid JSON object with 'solutions' array"}
                    ]
                    cat = exc.error_category or "json_invalid"
                else:
                    last_issues = [{"field_path": "$", "error_type": "value_error", "expected": str(exc)[:200]}]
                    cat = "json_invalid"
                logger.warning(
                    "solution_generation_validation_failed attempt=%d category=%s field_paths=%s",
                    attempt + 1,
                    cat,
                    [i.get("field_path", "$") for i in last_issues[:15]],
                )
                if attempt == 1:
                    raise AnalysisParsingError(
                        "Generated solution designs did not match the required schema after a corrective retry.",
                        validation_errors=last_issues,
                        retry_attempted=True,
                        error_category=cat,
                    ) from last_exc

        assert wrapped is not None
        results: list[SolutionDesignData] = []
        skipped: list[str] = []
        for item in wrapped.solutions:
            effective_just = item.pretrained_justification.strip() or (
                supplied_justification if item.model_strategy == "pretrained_adaptation" else ""
            )
            try:
                results.append(
                    self.create_solution(
                        {
                            "project_id": hypothesis.project_id,
                            "hypothesis_id": hypothesis.id or f"gap:{hypothesis.source_gap_id}",
                            "title": item.title,
                            "model_strategy": item.model_strategy,
                            "pretrained_justification": effective_just,
                            "research_problem": item.research_problem.strip() or hypothesis.problem_statement,
                            "proposed_approach": item.proposed_approach,
                            "technical_reasoning": item.technical_reasoning,
                            "expected_advantages": item.expected_advantages,
                            "limitations": item.limitations,
                            "implementation_complexity": item.implementation_complexity,
                            "dataset_requirements": item.dataset_requirements,
                            "computational_requirements": item.computational_requirements,
                            "evaluation_metrics": item.evaluation_metrics,
                            "relevant_literature": item.relevant_literature,
                            "unresolved_questions": item.unresolved_questions,
                            "status": "proposed",
                        },
                        owner_id=hypothesis.owner_id,
                        ownership_context=ownership_context,
                    )
                )
            except ResearchInputValidationError as exc:
                # One malformed candidate must not discard the valid ones.
                skipped.append(str(exc))
        if not results:
            raise AnalysisParsingError(
                "None of the generated solution designs were usable: " + "; ".join(skipped)[:500]
            )
        return results

    @staticmethod
    def _generated_payload(item: dict[str, Any], hypothesis: HypothesisData) -> dict[str, Any] | None:
        """A create_solution payload from one generated candidate, or None if unusable.

        A pretrained_adaptation candidate with no justification is dropped: the
        design rules forbid unjustified pretrained models.
        """
        strategy = normalize_model_strategy(item.get("model_strategy") or item.get("strategy"))
        justification = as_text(item.get("pretrained_justification"))
        if strategy == "pretrained_adaptation" and not justification:
            return None
        text = {field: as_text(item.get(field))[:limit] for field, limit in _TEXT_LIMITS.items()}
        approach = text["proposed_approach"] or text["technical_reasoning"] or text["title"]
        reasoning = text["technical_reasoning"] or approach
        lists = {field: as_list(item.get(field)) for field in _LIST_FIELDS}
        compute = item.get("computational_requirements")
        if not isinstance(compute, (dict, list, str)):
            compute = as_text(compute)
        return {
            "project_id": hypothesis.project_id,
            "hypothesis_id": hypothesis.id or f"gap:{hypothesis.source_gap_id}",
            "title": text["title"] or f"{strategy.replace('_', ' ')} candidate",
            "model_strategy": strategy,
            "pretrained_justification": justification,
            "research_problem": (text["research_problem"] or hypothesis.problem_statement or approach)[:4000],
            "proposed_approach": approach or "Approach to be detailed by the researcher.",
            "technical_reasoning": reasoning or "Reasoning to be detailed by the researcher.",
            "expected_advantages": lists["expected_advantages"],
            "limitations": lists["limitations"] or ["Requires empirical validation"],
            "implementation_complexity": normalize_complexity(item.get("implementation_complexity")),
            "dataset_requirements": lists["dataset_requirements"],
            "computational_requirements": compute or {},
            "evaluation_metrics": lists["evaluation_metrics"],
            "relevant_literature": lists["relevant_literature"],
            "unresolved_questions": lists["unresolved_questions"],
            "status": "proposed",
        }

    @staticmethod
    def apply_update(
        existing: SolutionDesignData,
        patch: SolutionDesignUpdateInput | dict[str, Any],
        *,
        ownership_context: OwnershipContext | None = None,
    ) -> SolutionDesignData:
        if ownership_context is not None:
            authorize_resource_access(
                ownership_context,
                ResourceOwnershipRecord(
                    resource_id=existing.id or existing.hypothesis_id,
                    resource_type="project",
                    owner_id=existing.owner_id,
                    project_id=existing.project_id,
                ),
            )
        try:
            update = (
                patch
                if isinstance(patch, SolutionDesignUpdateInput)
                else SolutionDesignUpdateInput.model_validate(patch)
            )
        except ValidationError as exc:
            raise ResearchInputValidationError("Invalid solution design update", validation_errors=validation_issues(exc)) from exc

        payload = existing.model_dump()
        content_fields = (
            "title",
            "model_strategy",
            "pretrained_justification",
            "proposed_approach",
            "technical_reasoning",
            "expected_advantages",
            "limitations",
            "implementation_complexity",
            "dataset_requirements",
            "computational_requirements",
            "evaluation_metrics",
            "relevant_literature",
            "unresolved_questions",
        )
        changed_fields: list[str] = []
        for field in (
            *content_fields,
            "status",
            "review_notes",
        ):
            val = getattr(update, field)
            if val is not None:
                norm = val.strip() if isinstance(val, str) else val
                if field in content_fields and norm != payload.get(field):
                    changed_fields.append(field)
                payload[field] = norm

        if changed_fields:
            from research_core.services.copilot.revision_engine import (
                RevisionComparisonService,
                build_revision_history_entry,
            )

            prev_snapshot = RevisionComparisonService.extract_snapshot(
                "solution_design", existing.model_dump()
            )
            new_version = int(existing.version or 1) + 1
            history = list(existing.version_history or [])
            history.append(
                build_revision_history_entry(
                    previous_version=int(existing.version or 1),
                    new_version=new_version,
                    previous_content=prev_snapshot,
                    changed_fields=changed_fields,
                    source="manual_edit",
                    summary=f"Manual update to {', '.join(changed_fields)}",
                    prior_status=existing.status,
                )
            )
            payload["version"] = new_version
            payload["version_history"] = history
            if update.status is None or existing.status == "approved":
                payload["status"] = "proposed"

        try:
            return SolutionDesignData.model_validate(payload)
        except ValidationError as exc:
            raise ResearchInputValidationError("Invalid solution design state", validation_errors=validation_issues(exc)) from exc
