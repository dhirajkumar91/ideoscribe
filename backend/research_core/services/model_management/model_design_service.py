"""Coordinating service for Phase 4 Custom Model Workspace & Architecture Design."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from research_core.exceptions import (
    AnalysisNotFoundError,
    ResearchInputValidationError,
    validation_issues,
)
from research_core.ownership import (
    OwnershipContext,
    ResourceOwnershipRecord,
    authorize_resource_access,
)
from research_core.providers.llm.base import LLMProvider
from research_core.schemas.model_architecture import ArchitectureSpecification
from research_core.services.model_management.architecture_analyzer import analyze_architecture_structure
from research_core.services.model_management.architecture_comparator import compare_architectures
from research_core.services.model_management.architecture_generator import generate_architecture_candidates
from research_core.services.model_management.architecture_validator import validate_architecture_specification
from research_core.services.model_management.component_registry import (
    ArchitectureComponentRegistry,
    create_default_component_registry,
)
from research_core.services.model_management.model_estimator import estimate_model_resources


class ModelDesignService:
    """Design, validate, compare, version, and review model architectures (no code execution)."""

    def __init__(
        self,
        repository: Any,
        *,
        provider: LLMProvider | None = None,
        component_registry: ArchitectureComponentRegistry | None = None,
    ) -> None:
        self.repository = repository
        self.provider = provider
        self.component_registry = component_registry or create_default_component_registry()

    def _project_context(
        self,
        owner_id: str,
        project_id_or_external: str,
        *,
        model_id: str | None = None,
    ) -> tuple[dict[str, Any], OwnershipContext]:
        project = self.repository.resolve_project(owner_id, project_id_or_external)
        if project is None:
            raise AnalysisNotFoundError("Project was not found for this user.")
        ctx = OwnershipContext(
            owner_id=owner_id,
            project_id=project["id"],
            scope="project",
            authorized_model_ids=(model_id,) if model_id else (),
        )
        return project, ctx

    def _require_model_design(self, owner_id: str, model_design_id: str) -> tuple[dict[str, Any], OwnershipContext]:
        design = self.repository.get_model_design(owner_id, model_design_id)
        if design is None:
            raise AnalysisNotFoundError("Model design was not found.")
        ctx = OwnershipContext(
            owner_id=owner_id,
            project_id=design["project_id"],
            scope="project",
            authorized_model_ids=(design["id"],),
        )
        authorize_resource_access(
            ctx,
            ResourceOwnershipRecord(
                resource_id=design["id"],
                resource_type="model",
                owner_id=design["owner_id"],
                project_id=design["project_id"],
            ),
        )
        return design, ctx

    def _load_research_context(
        self,
        *,
        owner_id: str,
        project_id: str,
        hypothesis_id: str,
        solution_design_id: str,
        methodology_id: str,
        dataset_version_id: str | None = None,
        environment_id: str | None = None,
        require_approvals: bool = False,
    ) -> dict[str, Any]:
        hypothesis = self.repository.get_hypothesis(owner_id, hypothesis_id)
        if not hypothesis or hypothesis["project_id"] != project_id:
            raise AnalysisNotFoundError("Hypothesis was not found in this project.")
        solution = self.repository.get_solution_design(owner_id, solution_design_id)
        if not solution or solution["project_id"] != project_id:
            raise AnalysisNotFoundError("Solution design was not found in this project.")
        methodology = self.repository.get_methodology(owner_id, methodology_id)
        if not methodology or methodology["project_id"] != project_id:
            raise AnalysisNotFoundError("Methodology was not found in this project.")
        meth_sol_id = str(methodology.get("solution_design_id") or "").strip()
        if meth_sol_id and meth_sol_id != str(solution["id"]):
            raise ResearchInputValidationError(
                "Methodology does not belong to the selected solution design."
            )

        if require_approvals:
            if hypothesis.get("status") != "approved":
                raise ResearchInputValidationError("Hypothesis must be approved before generating model architectures.")
            if solution.get("status") != "approved":
                raise ResearchInputValidationError("Solution design must be approved before generating model architectures.")

        dataset_inspection = None
        if dataset_version_id:
            ver = self.repository.get_dataset_version(owner_id, dataset_version_id)
            if not ver or ver["project_id"] != project_id:
                raise AnalysisNotFoundError("Dataset version was not found in this project.")
            dataset_inspection = self.repository.get_dataset_inspection(owner_id, dataset_version_id)

        environment = None
        if environment_id:
            environment = self.repository.get_environment(owner_id, environment_id)
            if environment is None:
                raise AnalysisNotFoundError("Environment was not found for this user.")

        return {
            "hypothesis": hypothesis,
            "solution_design": solution,
            "methodology": methodology,
            "dataset_inspection": dataset_inspection,
            "environment": environment,
        }

    def create_model_design(
        self,
        *,
        owner_id: str,
        project_id: str,
        spec_data: dict[str, Any],
        dataset_version_id: str | None = None,
        environment_id: str | None = None,
        review_status: str = "proposed",
        require_approvals: bool = False,
    ) -> dict[str, Any]:
        project, ctx = self._project_context(owner_id, project_id)
        try:
            spec = ArchitectureSpecification.model_validate({
                **spec_data,
                "dataset_version_id": dataset_version_id or spec_data.get("dataset_version_id"),
                "environment_id": environment_id or spec_data.get("environment_id"),
            })
        except ValidationError as exc:
            raise ResearchInputValidationError(
                "Invalid ArchitectureSpecification",
                validation_errors=validation_issues(exc),
            ) from exc

        ctx_bundle = self._load_research_context(
            owner_id=owner_id,
            project_id=project["id"],
            hypothesis_id=spec.research_hypothesis_id,
            solution_design_id=spec.solution_design_id,
            methodology_id=spec.methodology_id,
            dataset_version_id=spec.dataset_version_id,
            environment_id=spec.environment_id,
            require_approvals=require_approvals,
        )

        # Preserve anti-substitution rule against solution_design strategy if solution chose custom_from_scratch
        if (
            ctx_bundle["solution_design"].get("model_strategy") == "custom_from_scratch"
            and spec.model_strategy == "pretrained_adaptation"
            and not spec.pretrained_justification.strip()
        ):
            raise ResearchInputValidationError(
                "Cannot substitute pretrained adaptation without explicit justification."
            )

        spec_dict = spec.model_dump(mode="json")
        validation = validate_architecture_specification(
            spec_dict,
            registry=self.component_registry,
            dataset_inspection=ctx_bundle["dataset_inspection"],
            methodology=ctx_bundle["methodology"],
            environment=ctx_bundle["environment"],
        )
        estimates = validation.get("estimated_resources") or estimate_model_resources(
            spec_dict,
            environment=ctx_bundle["environment"],
        )
        structure = analyze_architecture_structure(spec_dict)

        return self.repository.create_model_design_with_version(
            design_data={
                "id": str(uuid4()),
                "project_id": project["id"],
                "owner_id": owner_id,
                "hypothesis_id": spec.research_hypothesis_id,
                "solution_design_id": spec.solution_design_id,
                "methodology_id": spec.methodology_id,
                "dataset_version_id": spec.dataset_version_id,
                "environment_id": spec.environment_id,
                "model_name": spec.model_name,
                "strategy": spec.model_strategy,
                "framework": spec.framework,
                "architecture_spec": spec_dict,
                "validation_report": {**validation, "structural_analysis": structure},
                "estimated_resources": estimates,
                "review_status": review_status,
            },
            change_summary="Initial architecture specification v1",
        )

    def generate_candidates(
        self,
        *,
        owner_id: str,
        solution_id: str,
        methodology_id: str | None = None,
        dataset_version_id: str | None = None,
        environment_id: str | None = None,
        snapshot_context: dict[str, Any] | None = None,
        domain_id: str = "general",
        framework: str = "pytorch",
        strategies: list[str] | None = None,
        count: int = 2,
        strict_validation: bool = False,
    ) -> list[dict[str, Any]]:
        if self.provider is None:
            raise ResearchInputValidationError("LLMProvider is required to generate architecture candidates.")

        solution = self.repository.get_solution_design(owner_id, solution_id)
        if solution is None:
            raise AnalysisNotFoundError("Solution design was not found.")
        if solution.get("status") != "approved":
            raise ResearchInputValidationError(
                "Solution design must be approved before generating architecture candidates."
            )

        methodology = (
            self.repository.get_methodology(owner_id, methodology_id)
            if methodology_id
            else self.repository.get_methodology_for_solution(owner_id, solution["id"])
        )
        if methodology is None:
            raise ResearchInputValidationError(
                "An approved/saved methodology is required for the solution design before architecture generation."
            )

        ctx_bundle = self._load_research_context(
            owner_id=owner_id,
            project_id=solution["project_id"],
            hypothesis_id=solution["hypothesis_id"],
            solution_design_id=solution["id"],
            methodology_id=methodology["id"],
            dataset_version_id=dataset_version_id,
            environment_id=environment_id,
            require_approvals=True,
        )

        candidates = generate_architecture_candidates(
            provider=self.provider,
            hypothesis=ctx_bundle["hypothesis"],
            solution_design=solution,
            methodology=methodology,
            dataset_inspection=ctx_bundle["dataset_inspection"],
            environment=ctx_bundle["environment"],
            snapshot_context=snapshot_context,
            domain_id=domain_id,
            framework=framework,
            requested_strategies=strategies,
            count=count,
            registry=self.component_registry,
        )

        # Pre-validate ALL candidates before persisting anything so failed generation
        # never writes partial/broken architecture records to PostgreSQL.
        prepared: list[tuple[ArchitectureCandidateBundle, dict[str, Any], dict[str, Any], dict[str, Any]]] = []
        rejected: list[str] = []
        for cand in candidates:
            spec_dict = cand.architecture_spec.model_copy(
                update={
                    "dataset_version_id": dataset_version_id or cand.architecture_spec.dataset_version_id,
                    "environment_id": environment_id or cand.architecture_spec.environment_id,
                }
            ).model_dump(mode="json")
            validation = validate_architecture_specification(
                spec_dict,
                registry=self.component_registry,
                dataset_inspection=ctx_bundle["dataset_inspection"],
                methodology=methodology,
                environment=ctx_bundle["environment"],
            )
            if strict_validation and not validation.get("valid", False):
                err_msgs = "; ".join(
                    f"{e.get('code')}: {e.get('detail')}" for e in (validation.get("errors") or [])[:5]
                )
                # Drop this design and keep the ones that pass; fail only if none do.
                rejected.append(
                    f"Generated architecture '{cand.architecture_spec.model_name}' failed static validation: {err_msgs}"
                )
                continue
            estimates = validation.get("estimated_resources") or estimate_model_resources(
                spec_dict,
                environment=ctx_bundle["environment"],
            )
            prepared.append((cand, spec_dict, validation, estimates))
        if not prepared and rejected:
            raise ResearchInputValidationError(" | ".join(rejected))

        batch_items = [
            {
                "id": str(uuid4()),
                "owner_id": owner_id,
                "project_id": solution["project_id"],
                "hypothesis_id": cand.architecture_spec.research_hypothesis_id,
                "solution_design_id": cand.architecture_spec.solution_design_id,
                "methodology_id": cand.architecture_spec.methodology_id,
                "dataset_version_id": spec_dict.get("dataset_version_id"),
                "environment_id": spec_dict.get("environment_id"),
                "model_name": cand.architecture_spec.model_name.strip(),
                "strategy": cand.architecture_spec.model_strategy,
                "framework": cand.architecture_spec.framework,
                "architecture_spec": spec_dict,
                "validation_report": validation,
                "estimated_resources": estimates,
                "review_status": "proposed",
            }
            for cand, spec_dict, validation, estimates in prepared
        ]

        if hasattr(self.repository, "create_model_designs_batch"):
            persisted = self.repository.create_model_designs_batch(
                items=batch_items,
                change_summary="Initial proposed architecture specification v1",
            )
        else:
            persisted = [
                self.repository.create_model_design_with_version(
                    design_data=item,
                    change_summary="Initial proposed architecture specification v1",
                )
                for item in batch_items
            ]

        saved_items: list[dict[str, Any]] = []
        for saved, (cand, _spec, _val, _est) in zip(persisted, prepared):
            saved_items.append({
                **saved,
                "candidate_summary": {
                    "technical_rationale": cand.technical_rationale,
                    "expected_advantages": cand.expected_advantages,
                    "expected_limitations": cand.expected_limitations,
                    "implementation_complexity": cand.implementation_complexity,
                    "suggested_baselines": cand.suggested_baselines,
                    "suggested_ablation_studies": cand.suggested_ablation_studies,
                    "gap_alignment_summary": cand.gap_alignment_summary,
                    "hypothesis_alignment_summary": cand.hypothesis_alignment_summary,
                },
            })
        return saved_items

    def list_model_designs(self, *, owner_id: str, project_id: str) -> list[dict[str, Any]]:
        project, _ctx = self._project_context(owner_id, project_id)
        return self.repository.list_model_designs(owner_id, project["id"])

    def get_model_design(self, *, owner_id: str, model_design_id: str) -> dict[str, Any]:
        design, _ctx = self._require_model_design(owner_id, model_design_id)
        return design

    def update_model_design(
        self,
        *,
        owner_id: str,
        model_design_id: str,
        updates: dict[str, Any],
        change_summary: str = "Updated architecture specification",
    ) -> dict[str, Any]:
        existing, _ctx = self._require_model_design(owner_id, model_design_id)
        merged_spec = dict(existing["architecture_spec"])
        for k, v in updates.items():
            if v is not None and k != "change_summary":
                merged_spec[k] = v

        # Prevent silent strategy substitution to pretrained_adaptation without justification
        if (
            existing["strategy"] == "custom_from_scratch"
            and merged_spec.get("model_strategy") == "pretrained_adaptation"
            and not str(merged_spec.get("pretrained_justification") or "").strip()
        ):
            raise ResearchInputValidationError(
                "Changing strategy to pretrained_adaptation requires explicit pretrained_justification."
            )

        try:
            validated_spec = ArchitectureSpecification.model_validate(merged_spec)
        except ValidationError as exc:
            raise ResearchInputValidationError(
                "Updated ArchitectureSpecification is invalid",
                validation_errors=validation_issues(exc),
            ) from exc

        ctx_bundle = self._load_research_context(
            owner_id=owner_id,
            project_id=existing["project_id"],
            hypothesis_id=validated_spec.research_hypothesis_id,
            solution_design_id=validated_spec.solution_design_id,
            methodology_id=validated_spec.methodology_id,
            dataset_version_id=validated_spec.dataset_version_id,
            environment_id=validated_spec.environment_id,
            require_approvals=False,
        )
        spec_dict = validated_spec.model_dump(mode="json")
        validation = validate_architecture_specification(
            spec_dict,
            registry=self.component_registry,
            dataset_inspection=ctx_bundle["dataset_inspection"],
            methodology=ctx_bundle["methodology"],
            environment=ctx_bundle["environment"],
        )
        estimates = validation.get("estimated_resources") or estimate_model_resources(
            spec_dict,
            environment=ctx_bundle["environment"],
        )

        return self.repository.append_architecture_version(
            owner_id=owner_id,
            model_design_id=existing["id"],
            new_spec=spec_dict,
            strategy=validated_spec.model_strategy,
            framework=validated_spec.framework,
            model_name=validated_spec.model_name,
            validation_report=validation,
            estimated_resources=estimates,
            change_summary=change_summary,
        )

    def validate_model_design(self, *, owner_id: str, model_design_id: str) -> dict[str, Any]:
        existing, _ctx = self._require_model_design(owner_id, model_design_id)
        spec_dict = existing["architecture_spec"]
        ctx_bundle = self._load_research_context(
            owner_id=owner_id,
            project_id=existing["project_id"],
            hypothesis_id=existing["hypothesis_id"],
            solution_design_id=existing["solution_design_id"],
            methodology_id=existing["methodology_id"],
            dataset_version_id=existing.get("dataset_version_id"),
            environment_id=existing.get("environment_id"),
            require_approvals=False,
        )
        validation = validate_architecture_specification(
            spec_dict,
            registry=self.component_registry,
            dataset_inspection=ctx_bundle["dataset_inspection"],
            methodology=ctx_bundle["methodology"],
            environment=ctx_bundle["environment"],
        )
        return self.repository.update_validation_report(
            owner_id,
            existing["id"],
            validation_report=validation,
            estimated_resources=validation.get("estimated_resources") or {},
        )

    def compare_model_designs(
        self,
        *,
        owner_id: str,
        primary_design_id: str,
        other_design_ids: list[str],
    ) -> dict[str, Any]:
        primary, _ = self._require_model_design(owner_id, primary_design_id)
        designs = [primary]
        for other_id in other_design_ids:
            if other_id == primary_design_id:
                continue
            other, _ = self._require_model_design(owner_id, other_id)
            if other["project_id"] != primary["project_id"]:
                raise ResearchInputValidationError("All compared architectures must belong to the same project.")
            designs.append(other)
        return compare_architectures(designs)

    def list_versions(self, *, owner_id: str, model_design_id: str) -> list[dict[str, Any]]:
        design, _ = self._require_model_design(owner_id, model_design_id)
        return self.repository.list_versions(owner_id, design["id"])

    def review_model_design(
        self,
        *,
        owner_id: str,
        model_design_id: str,
        status: str,
        review_notes: str = "",
    ) -> dict[str, Any]:
        if status not in {"approved", "rejected", "revision_requested"}:
            raise ResearchInputValidationError(f"Unsupported review status: {status}")
        design, _ = self._require_model_design(owner_id, model_design_id)
        if status == "approved":
            val = design.get("validation_report") or {}
            if val.get("valid") is False:
                raise ResearchInputValidationError(
                    "Cannot approve an architecture specification with validation errors."
                )
        return self.repository.update_review_status(
            owner_id,
            design["id"],
            review_status=status,
            review_notes=review_notes,
        )
