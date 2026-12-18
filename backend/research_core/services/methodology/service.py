"""Experiment-ready methodology builder with explicit versioning."""

from __future__ import annotations

import json
from typing import Any

from pydantic import ValidationError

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
    MethodologyCreateInput,
    MethodologyData,
    MethodologyUpdateInput,
    SolutionDesignData,
    utc_now_iso,
)
from research_core.utils.json_parser import parse_json_response


class MethodologyService:
    """Build and version experiment-ready methodologies from approved solution designs."""

    def __init__(self, provider: LLMProvider | None = None) -> None:
        self.provider = provider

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

    @staticmethod
    def _snapshot(methodology: MethodologyData, *, summary: str) -> dict[str, Any]:
        return {
            "version": methodology.version,
            "captured_at": utc_now_iso(),
            "change_summary": summary,
            "title": methodology.title,
            "architecture_description": methodology.architecture_description,
            "component_descriptions": methodology.component_descriptions,
            "data_preprocessing": methodology.data_preprocessing,
            "dataset_split_strategy": methodology.dataset_split_strategy,
            "baseline_methods": methodology.baseline_methods,
            "proposed_method": methodology.proposed_method,
            "training_strategy": methodology.training_strategy,
            "hyperparameters": methodology.hyperparameters,
            "evaluation_metrics": methodology.evaluation_metrics,
            "ablation_studies": methodology.ablation_studies,
            "reproducibility_requirements": methodology.reproducibility_requirements,
            "expected_computational_resources": methodology.expected_computational_resources,
        }

    def create_methodology(
        self,
        payload: MethodologyCreateInput | dict[str, Any],
        *,
        owner_id: str,
        solution_design: SolutionDesignData | None = None,
        require_approved_solution: bool = True,
        ownership_context: OwnershipContext | None = None,
    ) -> MethodologyData:
        if require_approved_solution and solution_design is not None and solution_design.status != "approved":
            raise ResearchInputValidationError(
                "Methodology creation requires an approved solution design."
            )

        try:
            data = (
                payload
                if isinstance(payload, MethodologyCreateInput)
                else MethodologyCreateInput.model_validate(payload)
            )
        except ValidationError as exc:
            raise ResearchInputValidationError("Invalid methodology payload", validation_errors=validation_issues(exc)) from exc

        self._authorize_project(data.project_id, owner_id, ownership_context)

        return MethodologyData(
            project_id=data.project_id,
            owner_id=owner_id,
            solution_design_id=data.solution_design_id,
            title=data.title.strip(),
            version=1,
            architecture_description=data.architecture_description.strip(),
            component_descriptions=data.component_descriptions,
            data_preprocessing=data.data_preprocessing,
            dataset_split_strategy=data.dataset_split_strategy.strip(),
            baseline_methods=[item.strip() for item in data.baseline_methods if item and item.strip()],
            proposed_method=data.proposed_method.strip(),
            training_strategy=data.training_strategy.strip(),
            hyperparameters=data.hyperparameters,
            evaluation_metrics=[item.strip() for item in data.evaluation_metrics if item and item.strip()],
            ablation_studies=[item.strip() for item in data.ablation_studies if item and item.strip()],
            reproducibility_requirements=data.reproducibility_requirements,
            expected_computational_resources=data.expected_computational_resources,
            version_history=[],
        )

    def generate_methodology(
        self,
        solution_design: SolutionDesignData,
        *,
        require_approved: bool = True,
        ownership_context: OwnershipContext | None = None,
        model: str | None = None,
    ) -> MethodologyData:
        if require_approved and solution_design.status != "approved":
            raise ResearchInputValidationError(
                "Solution design must be approved by a researcher before generating a methodology."
            )
        if self.provider is None:
            raise ResearchInputValidationError("LLMProvider is required to generate a methodology.")
        self._authorize_project(solution_design.project_id, solution_design.owner_id, ownership_context)

        prompt = (
            "You are a research scientist translating an approved solution design into a concrete, "
            "reproducible, experiment-ready methodology.\n"
            "Do NOT claim benchmark outcomes or invent experimental results.\n\n"
            f"APPROVED SOLUTION DESIGN:\n{json.dumps(solution_design.model_dump(mode='json'), ensure_ascii=False, default=str)}\n\n"
            "Return one JSON object with required keys: "
            "`title`, `architecture_description`, `component_descriptions` (non-empty list), "
            "`data_preprocessing` (list of steps or string), `dataset_split_strategy`, "
            "`baseline_methods` (non-empty list of strings), `proposed_method`, `training_strategy`, "
            "`hyperparameters` (object), `evaluation_metrics` (non-empty list of strings), "
            "`ablation_studies` (list of strings), `reproducibility_requirements` (list or object), "
            "`expected_computational_resources` (object or string)."
        )

        raw = self.provider.generate(
            prompt,
            model=model,
            temperature=0.15,
            response_mime_type="application/json",
        )
        try:
            parsed = parse_json_response(raw.text)
            if not isinstance(parsed, dict):
                raise AnalysisParsingError("Expected a JSON object for methodology output.")
            parsed.setdefault("project_id", solution_design.project_id)
            parsed.setdefault("solution_design_id", solution_design.id or "draft-solution")
            parsed.setdefault("title", f"Methodology: {solution_design.title}")
            return self.create_methodology(
                parsed,
                owner_id=solution_design.owner_id,
                solution_design=solution_design,
                require_approved_solution=require_approved,
                ownership_context=ownership_context,
            )
        except (AnalysisParsingError, ValidationError) as exc:
            raise AnalysisParsingError(f"Failed to parse generated methodology: {exc}") from exc

    def apply_update(
        self,
        existing: MethodologyData,
        patch: MethodologyUpdateInput | dict[str, Any],
        *,
        ownership_context: OwnershipContext | None = None,
    ) -> MethodologyData:
        if ownership_context is not None:
            authorize_resource_access(
                ownership_context,
                ResourceOwnershipRecord(
                    resource_id=existing.id or existing.solution_design_id,
                    resource_type="project",
                    owner_id=existing.owner_id,
                    project_id=existing.project_id,
                ),
            )
        try:
            update = (
                patch
                if isinstance(patch, MethodologyUpdateInput)
                else MethodologyUpdateInput.model_validate(patch)
            )
        except ValidationError as exc:
            raise ResearchInputValidationError("Invalid methodology update", validation_errors=validation_issues(exc)) from exc

        history = list(existing.version_history or [])
        history.append(self._snapshot(existing, summary=update.change_summary))

        payload = existing.model_dump()
        for field in (
            "title",
            "architecture_description",
            "component_descriptions",
            "data_preprocessing",
            "dataset_split_strategy",
            "baseline_methods",
            "proposed_method",
            "training_strategy",
            "hyperparameters",
            "evaluation_metrics",
            "ablation_studies",
            "reproducibility_requirements",
            "expected_computational_resources",
        ):
            val = getattr(update, field)
            if val is not None:
                payload[field] = val.strip() if isinstance(val, str) else val

        payload["version"] = int(existing.version) + 1
        payload["version_history"] = history
        return MethodologyData.model_validate(payload)
