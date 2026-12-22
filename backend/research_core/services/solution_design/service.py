"""Solution design engine supporting custom, hybrid, and justified pretrained approaches."""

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
from research_core.ownership import (
    OwnershipContext,
    ResourceOwnershipRecord,
    authorize_resource_access,
)
from research_core.providers.llm.base import LLMProvider
from research_core.schemas.lifecycle import (
    HypothesisData,
    SolutionDesignCreateInput,
    SolutionDesignData,
    SolutionDesignUpdateInput,
)
from research_core.utils.json_parser import parse_json_response


class _GeneratedSolutionsWrapper(BaseModel):
    solutions: list[dict[str, Any]] = Field(min_length=1, max_length=6)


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
        ownership_context: OwnershipContext | None = None,
        model: str | None = None,
    ) -> list[SolutionDesignData]:
        if self.provider is None:
            raise ResearchInputValidationError("LLMProvider is required to generate solution designs.")
        self._authorize_project(hypothesis.project_id, hypothesis.owner_id, ownership_context)

        plugin = self.domain_registry.get(domain_id) or self.domain_registry.require("general")
        guidance = [item.model_dump() for item in plugin.model_strategy_guidance()]
        requested_strategies = strategies or ["custom_from_scratch", "hybrid_architecture", "pretrained_adaptation"]

        prompt = (
            "You are a principal research architect designing alternative candidate solutions "
            "for a scientific hypothesis.\n"
            f"Generate distinct candidate solutions covering these strategies: {json.dumps(requested_strategies)}.\n"
            "IMPORTANT DESIGN RULES:\n"
            "1. Do NOT default to fine-tuning or pretrained models; treat `custom_from_scratch` and `hybrid_architecture` as primary candidates.\n"
            "2. Whenever `model_strategy` is `pretrained_adaptation`, you MUST supply a non-empty `pretrained_justification` explaining why custom or hybrid approaches are insufficient.\n"
            "3. Do NOT claim a design is novel or superior without explicit cited evidence.\n"
            "4. List concrete `limitations` and `unresolved_questions` for every candidate.\n\n"
            f"DOMAIN STRATEGY GUIDANCE:\n{json.dumps(guidance, ensure_ascii=False, indent=2)}\n\n"
            f"HYPOTHESIS:\n{json.dumps(hypothesis.model_dump(mode='json'), ensure_ascii=False, default=str)}\n\n"
            "Return one JSON object with key `solutions` (list of objects having: `title`, `model_strategy`, "
            "`pretrained_justification`, `research_problem`, `proposed_approach`, `technical_reasoning`, "
            "`expected_advantages`, `limitations` (non-empty), `implementation_complexity` (low|medium|high), "
            "`dataset_requirements`, `computational_requirements`, `evaluation_metrics`, "
            "`relevant_literature`, `unresolved_questions`)."
        )

        raw = self.provider.generate(
            prompt,
            model=model,
            temperature=0.2,
            response_mime_type="application/json",
        )
        try:
            parsed = parse_json_response(raw.text)
            wrapped = _GeneratedSolutionsWrapper.model_validate(parsed)
        except (AnalysisParsingError, ValidationError) as exc:
            raise AnalysisParsingError(f"Failed to parse generated solution designs: {exc}") from exc

        results: list[SolutionDesignData] = []
        for item in wrapped.solutions:
            strategy = item.get("model_strategy") or "custom_from_scratch"
            justification = str(item.get("pretrained_justification") or "").strip()
            if strategy == "pretrained_adaptation" and not justification:
                raise AnalysisParsingError(
                    "Generated pretrained_adaptation solution omitted required pretrained_justification."
                )
            results.append(
                self.create_solution(
                    {
                        "project_id": hypothesis.project_id,
                        "hypothesis_id": hypothesis.id or f"gap:{hypothesis.source_gap_id}",
                        "title": item.get("title") or f"{strategy} candidate",
                        "model_strategy": strategy,
                        "pretrained_justification": justification,
                        "research_problem": item.get("research_problem") or hypothesis.problem_statement,
                        "proposed_approach": item.get("proposed_approach") or "",
                        "technical_reasoning": item.get("technical_reasoning") or "",
                        "expected_advantages": item.get("expected_advantages") or [],
                        "limitations": item.get("limitations") or ["Requires empirical validation"],
                        "implementation_complexity": item.get("implementation_complexity") or "medium",
                        "dataset_requirements": item.get("dataset_requirements") or [],
                        "computational_requirements": item.get("computational_requirements") or {},
                        "evaluation_metrics": item.get("evaluation_metrics") or [],
                        "relevant_literature": item.get("relevant_literature") or [],
                        "unresolved_questions": item.get("unresolved_questions") or [],
                        "status": "proposed",
                    },
                    owner_id=hypothesis.owner_id,
                    ownership_context=ownership_context,
                )
            )
        return results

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
