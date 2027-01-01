"""Orchestrating service for Phase 5 AI Code Generation and Editable Research Workspaces."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from execution.code_workspace.project_manager import CodeWorkspaceProjectManager
from research_core.exceptions import (
    AnalysisNotFoundError,
    ResearchInputValidationError,
)
from research_core.ownership import (
    OwnershipContext,
    ResourceOwnershipRecord,
    authorize_resource_access,
)
from research_core.providers.llm.base import LLMProvider
from research_core.services.code_generation.code_repair_service import generate_repair_proposal
from research_core.services.code_generation.generation_manifest import build_generation_manifest
from research_core.services.code_generation.project_generator import assemble_code_project_files
from research_core.services.code_validation.architecture_consistency import validate_code_project


class CodeGenerationService:
    """Generates, validates, versions, repairs (via proposal), and stores code workspaces (never executing code)."""

    def __init__(
        self,
        repository: Any,
        workspace_manager: CodeWorkspaceProjectManager | None = None,
        *,
        provider: LLMProvider | None = None,
    ) -> None:
        self.repository = repository
        self.workspace_manager = workspace_manager or CodeWorkspaceProjectManager()
        self.provider = provider

    def _require_code_project(self, owner_id: str, code_project_id: str) -> tuple[dict[str, Any], OwnershipContext]:
        cp = self.repository.get_code_project(owner_id, code_project_id)
        if cp is None:
            raise AnalysisNotFoundError("Research code project was not found.")
        ctx = OwnershipContext(
            owner_id=owner_id,
            project_id=cp["project_id"],
            scope="project",
            authorized_model_ids=(cp["model_design_id"],),
        )
        authorize_resource_access(
            ctx,
            ResourceOwnershipRecord(
                resource_id=cp["model_design_id"],
                resource_type="model",
                owner_id=cp["owner_id"],
                project_id=cp["project_id"],
            ),
        )
        return cp, ctx

    def generate_from_approved_model(
        self,
        *,
        owner_id: str,
        model_design_id: str,
        project_name: str | None = None,
        dataset_version_id: str | None = None,
        dataset_split_id: str | None = None,
        framework_version: str | None = None,
        task_type: str | None = None,
    ) -> dict[str, Any]:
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

        if design.get("review_status") != "approved":
            raise ResearchInputValidationError(
                "Model architecture design must be approved before generating research code."
            )
        val_report = design.get("validation_report") or {}
        if val_report.get("valid") is False:
            raise ResearchInputValidationError(
                "Cannot generate code from an invalid architecture specification."
            )

        spec = dict(design.get("architecture_spec") or {})
        framework = str(design.get("framework") or spec.get("framework") or "pytorch").lower()
        methodology = self.repository.get_methodology(owner_id, design["methodology_id"])
        effective_dataset_ver_id = design.get("dataset_version_id") or dataset_version_id
        dataset_ver = (
            self.repository.get_dataset_version(owner_id, effective_dataset_ver_id)
            if effective_dataset_ver_id
            else None
        )
        if dataset_ver is not None and dataset_ver.get("project_id") != design["project_id"]:
            raise ResearchInputValidationError(
                "Selected dataset version does not belong to the model design's project."
            )
        dataset_split = None
        if dataset_split_id:
            dataset_split = self.repository.get_dataset_split(owner_id, dataset_split_id)
            if not dataset_split or dataset_split.get("status") != "approved":
                raise ResearchInputValidationError("Referenced dataset split must exist and be approved.")
            if dataset_ver is None and dataset_split.get("version_id"):
                dataset_ver = self.repository.get_dataset_version(owner_id, dataset_split["version_id"])
            if dataset_ver and dataset_split.get("version_id") != dataset_ver["id"]:
                raise ResearchInputValidationError("Referenced dataset split does not match the selected dataset version.")
        elif dataset_ver:
            dataset_split = self.repository.get_latest_approved_split(owner_id, dataset_ver["id"])

        arch_ver = self.repository.get_latest_architecture_version(owner_id, design["id"])
        arch_ver_id = arch_ver["id"] if arch_ver else None

        normalized_task = str(task_type or "").strip().lower() or None
        if normalized_task == "auto":
            normalized_task = None
        if normalized_task not in {None, "audio_classification", "speech_recognition"}:
            raise ResearchInputValidationError(
                f"Unsupported task_type '{normalized_task}'. Use 'auto', 'audio_classification', or 'speech_recognition'."
            )

        assembled = assemble_code_project_files(
            architecture_spec=spec,
            framework=framework,
            methodology=methodology,
            dataset_version=dataset_ver,
            dataset_split=dataset_split,
            provider=self.provider,
            task_type=normalized_task,
        )
        files = assembled["files"]

        validation = validate_code_project(
            files,
            architecture_spec=spec,
            framework=framework,
            methodology=methodology,
            dataset_split=dataset_split,
        )

        code_project_id = str(uuid4())
        gen_manifest = build_generation_manifest(
            project_id=design["project_id"],
            code_project_id=code_project_id,
            model_design_id=design["id"],
            architecture_version_id=arch_ver_id,
            dataset_version_id=dataset_ver["id"] if dataset_ver else None,
            methodology_id=design["methodology_id"],
            framework=framework,
            framework_version=framework_version,
            files=files,
            source_revision=1,
            llm_metadata=assembled["llm_metadata"],
        )

        ws_created = self.workspace_manager.create_project(
            owner_id=owner_id,
            project_id=design["project_id"],
            code_project_id=code_project_id,
            files=files,
            change_summary="Initial code generation v1",
        )
        rev = ws_created["revision"]

        return self.repository.create_code_project_with_version(
            project_data={
                "id": code_project_id,
                "owner_id": owner_id,
                "project_id": design["project_id"],
                "model_design_id": design["id"],
                "architecture_version_id": arch_ver_id,
                "dataset_version_id": dataset_ver["id"] if dataset_ver else None,
                "methodology_id": design["methodology_id"],
                "name": (project_name or f"{design['model_name']}_{framework}").strip(),
                "framework": framework,
                "storage_uri": f"local://models/code_projects/{owner_id}/{design['project_id']}/{code_project_id}",
                "validation_status": validation["status"],
                "validation_report": validation,
                "review_status": "proposed",
                "metadata": {"unresolved_hyperparameters": assembled["unresolved_hyperparameters"]},
            },
            version_data={
                "version_number": 1,
                "parent_version_id": None,
                "manifest": {**rev["manifest"], "generation_manifest": gen_manifest},
                "files_snapshot": files,
                "validation_report": validation,
                "change_summary": "Initial generated research code project",
                "is_approved": False,
            },
            file_entries=ws_created["written_files"],
        )

    def list_code_projects(self, *, owner_id: str, project_id: str) -> list[dict[str, Any]]:
        project = self.repository.resolve_project(owner_id, project_id)
        if project is None:
            raise AnalysisNotFoundError("Project was not found for this user.")
        return self.repository.list_code_projects(owner_id, project["id"])

    def get_code_project(self, *, owner_id: str, code_project_id: str) -> dict[str, Any]:
        cp, _ = self._require_code_project(owner_id, code_project_id)
        return cp

    def list_files(self, *, owner_id: str, code_project_id: str) -> list[dict[str, Any]]:
        cp, _ = self._require_code_project(owner_id, code_project_id)
        return self.workspace_manager.list_files(
            owner_id=owner_id,
            project_id=cp["project_id"],
            code_project_id=cp["id"],
        )

    def read_file(self, *, owner_id: str, code_project_id: str, file_path: str) -> dict[str, Any]:
        cp, _ = self._require_code_project(owner_id, code_project_id)
        try:
            return self.workspace_manager.read_file(
                owner_id=owner_id,
                project_id=cp["project_id"],
                code_project_id=cp["id"],
                relative_path=file_path,
            )
        except FileNotFoundError as exc:
            raise AnalysisNotFoundError(str(exc)) from exc

    def edit_file(
        self,
        *,
        owner_id: str,
        code_project_id: str,
        file_path: str,
        content: str,
        change_summary: str = "Edited workspace file",
    ) -> dict[str, Any]:
        cp, _ = self._require_code_project(owner_id, code_project_id)
        res = self.workspace_manager.write_file_revision(
            owner_id=owner_id,
            project_id=cp["project_id"],
            code_project_id=cp["id"],
            relative_path=file_path,
            content=content,
            current_version_number=int(cp["current_version_number"]),
            change_summary=change_summary,
        )
        rev = res["revision"]
        design = self.repository.get_model_design(owner_id, cp["model_design_id"])
        methodology = self.repository.get_methodology(owner_id, cp["methodology_id"])
        validation = validate_code_project(
            rev["files_snapshot"],
            architecture_spec=(design or {}).get("architecture_spec") or {},
            framework=cp["framework"],
            methodology=methodology,
        )
        files_meta = self.workspace_manager.list_files(
            owner_id=owner_id,
            project_id=cp["project_id"],
            code_project_id=cp["id"],
        )
        saved_ver = self.repository.append_version(
            owner_id=owner_id,
            code_project_id=cp["id"],
            version_number=rev["version_number"],
            manifest=rev["manifest"],
            files_snapshot=rev["files_snapshot"],
            validation_status=validation["status"],
            validation_report=validation,
            change_summary=change_summary,
            file_entries=files_meta,
        )
        return {"file": res["file"], "version": saved_ver, "validation_report": validation}

    def validate_project(self, *, owner_id: str, code_project_id: str) -> dict[str, Any]:
        cp, _ = self._require_code_project(owner_id, code_project_id)
        fm = self.workspace_manager.file_manager(
            owner_id=owner_id,
            project_id=cp["project_id"],
            code_project_id=cp["id"],
        )
        files = fm.read_all_text_files()
        design = self.repository.get_model_design(owner_id, cp["model_design_id"])
        methodology = self.repository.get_methodology(owner_id, cp["methodology_id"])
        validation = validate_code_project(
            files,
            architecture_spec=(design or {}).get("architecture_spec") or {},
            framework=cp["framework"],
            methodology=methodology,
        )
        self.repository.update_validation(
            owner_id=owner_id,
            code_project_id=cp["id"],
            validation_status=validation["status"],
            validation_report=validation,
        )
        return validation

    def propose_repair(self, *, owner_id: str, code_project_id: str) -> dict[str, Any]:
        cp, _ = self._require_code_project(owner_id, code_project_id)
        fm = self.workspace_manager.file_manager(
            owner_id=owner_id,
            project_id=cp["project_id"],
            code_project_id=cp["id"],
        )
        current_files = fm.read_all_text_files()
        design = self.repository.get_model_design(owner_id, cp["model_design_id"])
        methodology = self.repository.get_methodology(owner_id, cp["methodology_id"])
        current_val = validate_code_project(
            current_files,
            architecture_spec=(design or {}).get("architecture_spec") or {},
            framework=cp["framework"],
            methodology=methodology,
        )
        proposal = generate_repair_proposal(
            current_files=current_files,
            validation_report=current_val,
            architecture_spec=(design or {}).get("architecture_spec") or {},
            framework=cp["framework"],
            methodology=methodology,
            provider=self.provider,
        )
        if proposal["status"] == "proposed_awaiting_researcher_approval":
            saved_ver = self.repository.append_version(
                owner_id=owner_id,
                code_project_id=cp["id"],
                version_number=int(cp["current_version_number"]) + 1,
                manifest={},
                files_snapshot=proposal["proposed_files"],
                validation_status=proposal["validation_report"]["status"],
                validation_report=proposal["validation_report"],
                change_summary="Proposed AI validation repair (awaiting researcher approval)",
                file_entries=[],
                proposal_only=True,
                repair_proposal=proposal,
            )
            proposal["proposed_version"] = saved_ver
        return proposal

    def list_versions(self, *, owner_id: str, code_project_id: str) -> list[dict[str, Any]]:
        cp, _ = self._require_code_project(owner_id, code_project_id)
        return self.repository.list_versions(owner_id, cp["id"])

    def compare_versions(
        self,
        *,
        owner_id: str,
        code_project_id: str,
        base_version_id: str,
        target_version_id: str,
    ) -> dict[str, Any]:
        cp, _ = self._require_code_project(owner_id, code_project_id)
        v1 = self.repository.get_version(owner_id, cp["id"], base_version_id)
        v2 = self.repository.get_version(owner_id, cp["id"], target_version_id)
        if not v1 or not v2:
            raise AnalysisNotFoundError("Version not found for comparison.")
        diff = self.workspace_manager.compare_versions(
            v1.get("files_snapshot") or {},
            v2.get("files_snapshot") or {},
        )
        return {"base_version": v1["version_number"], "target_version": v2["version_number"], **diff}

    def restore_version(
        self,
        *,
        owner_id: str,
        code_project_id: str,
        version_id: str,
    ) -> dict[str, Any]:
        cp, _ = self._require_code_project(owner_id, code_project_id)
        target_ver = self.repository.get_version(owner_id, cp["id"], version_id)
        if target_ver is None:
            raise AnalysisNotFoundError("Target version was not found.")
        rev = self.workspace_manager.restore_version(
            owner_id=owner_id,
            project_id=cp["project_id"],
            code_project_id=cp["id"],
            target_snapshot=target_ver.get("files_snapshot") or {},
            current_version_number=int(cp["current_version_number"]),
            target_version_number=int(target_ver["version_number"]),
        )
        design = self.repository.get_model_design(owner_id, cp["model_design_id"])
        methodology = self.repository.get_methodology(owner_id, cp["methodology_id"])
        validation = validate_code_project(
            rev["files_snapshot"],
            architecture_spec=(design or {}).get("architecture_spec") or {},
            framework=cp["framework"],
            methodology=methodology,
        )
        files_meta = self.workspace_manager.list_files(
            owner_id=owner_id,
            project_id=cp["project_id"],
            code_project_id=cp["id"],
        )
        return self.repository.append_version(
            owner_id=owner_id,
            code_project_id=cp["id"],
            version_number=rev["version_number"],
            manifest=rev["manifest"],
            files_snapshot=rev["files_snapshot"],
            validation_status=validation["status"],
            validation_report=validation,
            change_summary=rev["change_summary"],
            file_entries=files_meta,
        )

    def approve_code_project(
        self,
        *,
        owner_id: str,
        code_project_id: str,
        review_notes: str = "",
    ) -> dict[str, Any]:
        cp, _ = self._require_code_project(owner_id, code_project_id)
        validation = self.validate_project(owner_id=owner_id, code_project_id=cp["id"])
        if not validation["valid"]:
            raise ResearchInputValidationError(
                "Cannot approve a code project with static validation errors."
            )
        return self.repository.approve_code_project(
            owner_id=owner_id,
            code_project_id=cp["id"],
            review_notes=review_notes,
        )
