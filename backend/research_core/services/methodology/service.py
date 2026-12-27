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
from research_core.utils.llm_output import as_dict, as_list, as_text, first_value, unwrap_object

# Shown where the AI answer left a required part out; the researcher edits it.
_TO_DEFINE = "To be defined by the researcher."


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
            parsed = unwrap_object(parse_json_response(raw.text), ("methodology", "protocol"))
            if not isinstance(parsed, dict):
                raise AnalysisParsingError("Expected a JSON object for methodology output.")
            return self.create_methodology(
                self._generated_payload(parsed, solution_design),
                owner_id=solution_design.owner_id,
                solution_design=solution_design,
                require_approved_solution=require_approved,
                ownership_context=ownership_context,
            )
        except (AnalysisParsingError, ValidationError) as exc:
            raise AnalysisParsingError(f"Failed to parse generated methodology: {exc}") from exc
        except ResearchInputValidationError as exc:
            if not getattr(exc, "validation_errors", None):
                raise  # an ownership or approval problem, not a malformed answer
            raise AnalysisParsingError(
                f"Generated methodology failed validation: {exc}",
                validation_errors=exc.validation_errors,
            ) from exc

    @staticmethod
    def _generated_payload(parsed: dict[str, Any], solution_design: SolutionDesignData) -> dict[str, Any]:
        """Bring an AI answer into the create-input shape.

        Backup providers only see the format in the prompt, so fields come back
        as sentences instead of lists, under other names, or missing. Missing
        required parts are taken from the approved solution design or marked
        for the researcher to fill in, instead of rejecting the whole answer.
        """
        approach = solution_design.proposed_approach

        def text(*keys: str, default: str = _TO_DEFINE) -> str:
            return as_text(first_value(parsed, *keys)) or default

        def items(*keys: str, default: list[str] | None = None) -> list[str]:
            return as_list(first_value(parsed, *keys)) or list(default or [])

        components = first_value(parsed, "component_descriptions", "components")
        if isinstance(components, list):
            components = [c for c in components if isinstance(c, dict) or as_text(c)]
        else:
            components = as_list(components)

        reproducibility = first_value(parsed, "reproducibility_requirements", "reproducibility")
        resources = first_value(parsed, "expected_computational_resources", "computational_resources", "compute")

        return {
            "project_id": solution_design.project_id,
            "solution_design_id": solution_design.id or "draft-solution",
            "title": text("title", default=f"Methodology: {solution_design.title}")[:300],
            "architecture_description": text("architecture_description", "architecture", default=approach),
            "component_descriptions": components or [approach],
            "data_preprocessing": items("data_preprocessing", "preprocessing", default=[_TO_DEFINE]),
            "dataset_split_strategy": text("dataset_split_strategy", "data_split", "split_strategy"),
            "baseline_methods": items("baseline_methods", "baselines", default=[_TO_DEFINE]),
            "proposed_method": text("proposed_method", default=approach),
            "training_strategy": text("training_strategy", "training"),
            "hyperparameters": as_dict(first_value(parsed, "hyperparameters")),
            "evaluation_metrics": items(
                "evaluation_metrics", "metrics", default=solution_design.evaluation_metrics or [_TO_DEFINE]
            ),
            "ablation_studies": items("ablation_studies", "ablations"),
            "reproducibility_requirements": reproducibility if isinstance(reproducibility, dict) else as_list(reproducibility),
            "expected_computational_resources": resources if isinstance(resources, dict) else as_text(resources),
        }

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
