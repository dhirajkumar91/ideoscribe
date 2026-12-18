"""Domain-agnostic Dataset Intelligence & Management service."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any
from uuid import uuid4

from adapters.storage.local_stores import LocalDatasetStore
from research_core.config import PlatformSettings
from research_core.domains.builtin import create_default_domain_registry
from research_core.exceptions import (
    AnalysisNotFoundError,
    DocumentValidationError,
    ResearchInputValidationError,
)
from research_core.ownership import (
    OwnershipContext,
    ResourceOwnershipRecord,
    authorize_resource_access,
)
from research_core.services.dataset_management.dataset_inspector import inspect_dataset_payload
from research_core.services.dataset_management.dataset_manifest import DatasetManifest
from research_core.services.dataset_management.dataset_profiler import profile_inspection_result
from research_core.services.dataset_management.dataset_validator import validate_dataset
from research_core.services.dataset_management.dataset_versioning import prepare_immutable_version
from research_core.services.dataset_management.split_manager import SplitStrategy, create_reproducible_split
from research_core.storage.base import DatasetStore, StoredObjectRef


class DatasetManagementService:
    """Orchestrates upload, signature inspection, profiling, validation, immutable versions, splits, and compatibility."""

    def __init__(
        self,
        repository: Any,
        dataset_store: DatasetStore | None = None,
        *,
        max_dataset_bytes: int | None = None,
    ) -> None:
        self.repository = repository
        settings = PlatformSettings.from_env().storage
        self.max_dataset_bytes = max_dataset_bytes or (500 * 1024 * 1024)
        self.dataset_store = dataset_store or LocalDatasetStore(
            settings.datasets_dir,
            max_bytes=self.max_dataset_bytes,
        )
        self.domain_registry = create_default_domain_registry()

    def _project_context(
        self,
        owner_id: str,
        project_id_or_external: str,
        *,
        dataset_id: str | None = None,
    ) -> tuple[dict[str, Any], OwnershipContext]:
        project = self.repository.resolve_project(owner_id, project_id_or_external)
        if project is None:
            raise AnalysisNotFoundError("Project was not found for this user.")
        ctx = OwnershipContext(
            owner_id=owner_id,
            project_id=project["id"],
            scope="project",
            authorized_dataset_ids=(dataset_id,) if dataset_id else (),
        )
        return project, ctx

    def _require_dataset(self, owner_id: str, dataset_id: str) -> tuple[dict[str, Any], OwnershipContext]:
        ds = self.repository.get_dataset(owner_id, dataset_id)
        if ds is None:
            raise AnalysisNotFoundError("Dataset was not found.")
        ctx = OwnershipContext(
            owner_id=owner_id,
            project_id=ds["project_id"],
            scope="project",
            authorized_dataset_ids=(ds["id"],),
        )
        authorize_resource_access(
            ctx,
            ResourceOwnershipRecord(
                resource_id=ds["id"],
                resource_type="dataset",
                owner_id=ds["owner_id"],
                project_id=ds["project_id"],
            ),
        )
        return ds, ctx

    def _stored_ref_from_version(self, version: dict[str, Any]) -> StoredObjectRef:
        manifest = version.get("manifest") or {}
        return StoredObjectRef(
            object_id=manifest.get("object_id") or f"{version['dataset_id']}__v{version['version_number']}",
            kind="dataset",
            owner_id=version["owner_id"],
            project_id=version["project_id"],
            relative_path=version["relative_path"],
            filename=version["filename"],
            sha256=version["sha256"],
            size_bytes=int(version["size_bytes"]),
            storage_uri=version["storage_uri"],
        )

    def _run_inspection_and_validation(
        self,
        *,
        content: bytes,
        filename: str,
        domain_id: str,
        metadata: dict[str, Any],
        target_column: str | None,
        owner_id: str,
        project_id: str,
        dataset_id: str,
        version_id: str,
        sha256: str,
        ownership_context: OwnershipContext,
        existing_checksums: set[str],
    ) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        inspection = inspect_dataset_payload(content, filename=filename)
        profile = profile_inspection_result(inspection, target_column=target_column, domain_id=domain_id)
        validation = validate_dataset(
            inspection=inspection,
            profile=profile,
            domain_id=domain_id,
            metadata=metadata,
            target_column=target_column,
            sha256=sha256,
            existing_project_checksums=existing_checksums,
            max_bytes=self.max_dataset_bytes,
            storage_safe=True,
            ownership_context=ownership_context,
            owner_id=owner_id,
            project_id=project_id,
            dataset_id=dataset_id,
        )
        return inspection, profile, validation

    def upload_or_register_dataset(
        self,
        *,
        owner_id: str,
        project_id: str,
        name: str,
        filename: str,
        content: bytes,
        description: str = "",
        domain_id: str = "general",
        metadata: dict[str, Any] | None = None,
        target_column: str | None = None,
        content_type: str = "application/octet-stream",
    ) -> dict[str, Any]:
        project, ctx = self._project_context(owner_id, project_id)
        if not content:
            raise DocumentValidationError("Uploaded dataset payload cannot be empty.")
        if len(content) > self.max_dataset_bytes:
            raise DocumentValidationError(f"Dataset payload exceeds {self.max_dataset_bytes} byte limit.")

        plugin = self.domain_registry.get(domain_id) or self.domain_registry.require("general")
        dataset_id = str(uuid4())
        digest = hashlib.sha256(content).hexdigest()
        existing_checksums = self.repository.list_project_checksums(project["id"])
        meta = dict(metadata or {})

        # Store raw payload in isolated LocalDatasetStore using versioned object ID so version 1 is immutable
        version_object_id = f"{dataset_id}__v1"
        stored_ref = self.dataset_store.store_dataset_file(
            owner_id=owner_id,
            project_id=project["id"],
            dataset_id=version_object_id,
            filename=filename,
            content=content,
            content_type=content_type,
        )

        inspection, profile, validation = self._run_inspection_and_validation(
            content=content,
            filename=stored_ref.filename,
            domain_id=plugin.domain_id,
            metadata=meta,
            target_column=target_column,
            owner_id=owner_id,
            project_id=project["id"],
            dataset_id=dataset_id,
            version_id="v1_pending",
            sha256=stored_ref.sha256,
            ownership_context=ctx,
            existing_checksums=existing_checksums,
        )

        # Build immutable v1 manifest & persist dataset + version + initial inspection report atomically
        schema_summary = {
            "modality": profile["measured_facts"].get("modality"),
            "columns": profile["measured_facts"].get("columns") or [],
            "column_types": profile["measured_facts"].get("column_types") or {},
            "row_count": profile["measured_facts"].get("row_count"),
            "target_column": target_column,
        }
        version_payload = prepare_immutable_version(
            dataset_id=dataset_id,
            owner_id=owner_id,
            project_id=project["id"],
            existing_versions=[],
            parent_version_id=None,
            stored_ref=stored_ref,
            file_count=max(1, len(inspection.get("files") or [])),
            metadata=meta,
            schema_summary=schema_summary,
        )
        version_payload["manifest"]["object_id"] = version_object_id
        manifest_model = DatasetManifest.model_validate(version_payload["manifest"]).with_sealed_digest()
        version_payload["manifest"] = manifest_model.model_dump(mode="json")

        return self.repository.create_dataset_with_initial_version(
            dataset_data={
                "id": dataset_id,
                "owner_id": owner_id,
                "project_id": project["id"],
                "name": name.strip() or Path(stored_ref.filename).stem,
                "description": description.strip(),
                "domain_id": plugin.domain_id,
                "format_name": inspection.get("detected_format") or "unknown",
                "metadata": meta,
            },
            version_data=version_payload,
            inspection_data={
                "domain_id": plugin.domain_id,
                "detected_format": inspection.get("detected_format") or "unknown",
                "measured_facts": profile.get("measured_facts") or {},
                "inferred_suggestions": profile.get("inferred_suggestions") or {},
                "validation_status": validation["status"],
                "validation_report": validation,
            },
        )

    def list_datasets(self, *, owner_id: str, project_id: str) -> list[dict[str, Any]]:
        project, _ctx = self._project_context(owner_id, project_id)
        return self.repository.list_datasets(owner_id, project["id"])

    def get_dataset(self, *, owner_id: str, dataset_id: str) -> dict[str, Any]:
        ds, _ctx = self._require_dataset(owner_id, dataset_id)
        return ds

    def delete_dataset(self, *, owner_id: str, dataset_id: str, force: bool = False) -> dict[str, Any]:
        ds, _ctx = self._require_dataset(owner_id, dataset_id)
        versions = self.repository.list_versions(owner_id, ds["id"])
        version_ids = [v["id"] for v in versions]

        # Enforce retention guard when approved splits or methodology links reference any version
        if not force:
            if self.repository.has_approved_splits_or_links(ds["id"], version_ids):
                raise ResearchInputValidationError(
                    "Dataset cannot be deleted because an approved split or methodology reference exists."
                )

        deleted = self.repository.delete_dataset(owner_id, ds["id"])
        if not deleted:
            raise AnalysisNotFoundError("Dataset was not found.")

        for version in versions:
            try:
                self.dataset_store.delete_dataset_file(self._stored_ref_from_version(version))
            except Exception:  # noqa: BLE001 - best-effort physical cleanup after DB deletion
                pass
        return {"status": "deleted", "dataset_id": ds["id"]}

    def inspect_dataset(
        self,
        *,
        owner_id: str,
        dataset_id: str,
        version_id: str | None = None,
        target_column: str | None = None,
        domain_id: str | None = None,
    ) -> dict[str, Any]:
        ds, ctx = self._require_dataset(owner_id, dataset_id)
        target_ver_id = version_id or ds.get("latest_version_id")
        if not target_ver_id:
            raise AnalysisNotFoundError("No dataset version found to inspect.")
        version = self.repository.get_version(owner_id, str(target_ver_id))
        if version is None or version["dataset_id"] != ds["id"]:
            raise AnalysisNotFoundError("Dataset version was not found.")

        ref = self._stored_ref_from_version(version)
        content = self.dataset_store.get_dataset_bytes(ref)
        effective_domain = domain_id or ds["domain_id"]
        inspection, profile, validation = self._run_inspection_and_validation(
            content=content,
            filename=version["filename"],
            domain_id=effective_domain,
            metadata=ds.get("metadata") or {},
            target_column=target_column,
            owner_id=owner_id,
            project_id=ds["project_id"],
            dataset_id=ds["id"],
            version_id=version["id"],
            sha256=version["sha256"],
            ownership_context=ctx,
            existing_checksums=set(),
        )
        return self.repository.save_inspection_report(
            dataset_id=ds["id"],
            version_id=version["id"],
            project_id=ds["project_id"],
            owner_id=owner_id,
            domain_id=effective_domain,
            detected_format=inspection.get("detected_format") or "unknown",
            measured_facts=profile.get("measured_facts") or {},
            inferred_suggestions=profile.get("inferred_suggestions") or {},
            validation_status=validation["status"],
            validation_report=validation,
        )

    def get_latest_inspection(self, *, owner_id: str, dataset_id: str) -> dict[str, Any]:
        ds, _ctx = self._require_dataset(owner_id, dataset_id)
        report = self.repository.get_latest_inspection(owner_id, ds["id"])
        if report is None:
            raise AnalysisNotFoundError("Inspection report was not found for this dataset.")
        return report

    def create_new_version(
        self,
        *,
        owner_id: str,
        dataset_id: str,
        filename: str,
        content: bytes,
        parent_version_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        target_column: str | None = None,
        content_type: str = "application/octet-stream",
    ) -> dict[str, Any]:
        ds, ctx = self._require_dataset(owner_id, dataset_id)
        if not content:
            raise DocumentValidationError("New dataset version payload cannot be empty.")
        if len(content) > self.max_dataset_bytes:
            raise DocumentValidationError(f"Dataset payload exceeds {self.max_dataset_bytes} byte limit.")

        existing_versions = self.repository.list_versions(owner_id, ds["id"])
        effective_parent = parent_version_id or ds.get("latest_version_id")
        next_num = max((int(v["version_number"]) for v in existing_versions), default=0) + 1
        version_object_id = f"{ds['id']}__v{next_num}"

        stored_ref = self.dataset_store.store_dataset_file(
            owner_id=owner_id,
            project_id=ds["project_id"],
            dataset_id=version_object_id,
            filename=filename,
            content=content,
            content_type=content_type,
        )
        merged_meta = {**(ds.get("metadata") or {}), **(metadata or {})}
        inspection, profile, validation = self._run_inspection_and_validation(
            content=content,
            filename=stored_ref.filename,
            domain_id=ds["domain_id"],
            metadata=merged_meta,
            target_column=target_column,
            owner_id=owner_id,
            project_id=ds["project_id"],
            dataset_id=ds["id"],
            version_id=f"v{next_num}_pending",
            sha256=stored_ref.sha256,
            ownership_context=ctx,
            existing_checksums=set(),
        )
        schema_summary = {
            "modality": profile["measured_facts"].get("modality"),
            "columns": profile["measured_facts"].get("columns") or [],
            "column_types": profile["measured_facts"].get("column_types") or {},
            "row_count": profile["measured_facts"].get("row_count"),
            "target_column": target_column,
        }
        version_payload = prepare_immutable_version(
            dataset_id=ds["id"],
            owner_id=owner_id,
            project_id=ds["project_id"],
            existing_versions=existing_versions,
            parent_version_id=effective_parent,
            stored_ref=stored_ref,
            file_count=max(1, len(inspection.get("files") or [])),
            metadata=merged_meta,
            schema_summary=schema_summary,
        )
        version_payload["manifest"]["object_id"] = version_object_id
        manifest_model = DatasetManifest.model_validate(version_payload["manifest"]).with_sealed_digest()
        version_payload["manifest"] = manifest_model.model_dump(mode="json")

        return self.repository.add_version_with_inspection(
            dataset_id=ds["id"],
            version_data=version_payload,
            inspection_data={
                "domain_id": ds["domain_id"],
                "detected_format": inspection.get("detected_format") or "unknown",
                "measured_facts": profile.get("measured_facts") or {},
                "inferred_suggestions": profile.get("inferred_suggestions") or {},
                "validation_status": validation["status"],
                "validation_report": validation,
            },
        )

    def list_versions(self, *, owner_id: str, dataset_id: str) -> list[dict[str, Any]]:
        ds, _ctx = self._require_dataset(owner_id, dataset_id)
        return self.repository.list_versions(owner_id, ds["id"])

    def get_version(self, *, owner_id: str, version_id: str) -> dict[str, Any]:
        version = self.repository.get_version(owner_id, version_id)
        if version is None:
            raise AnalysisNotFoundError("Dataset version was not found.")
        self._require_dataset(owner_id, version["dataset_id"])
        return version

    def validate_version(
        self,
        *,
        owner_id: str,
        version_id: str,
        target_column: str | None = None,
    ) -> dict[str, Any]:
        version = self.get_version(owner_id=owner_id, version_id=version_id)
        return self.inspect_dataset(
            owner_id=owner_id,
            dataset_id=version["dataset_id"],
            version_id=version["id"],
            target_column=target_column,
        )

    def create_split(
        self,
        *,
        owner_id: str,
        version_id: str,
        name: str,
        strategy: SplitStrategy = "random",
        random_seed: int = 42,
        split_ratios: dict[str, float] | None = None,
        grouping_column: str | None = None,
        stratification_column: str | None = None,
        time_column: str | None = None,
        id_column: str | None = None,
        custom_assignments: dict[str, list[str]] | None = None,
    ) -> dict[str, Any]:
        version = self.get_version(owner_id=owner_id, version_id=version_id)
        ds = self.repository.get_dataset(owner_id, version["dataset_id"])
        ref = self._stored_ref_from_version(version)
        content = self.dataset_store.get_dataset_bytes(ref)
        inspection = inspect_dataset_payload(content, filename=version["filename"])

        records = (
            inspection.get("records")
            or inspection.get("metadata_records")
            or inspection.get("text_docs")
            or []
        )
        if not records:
            # Synthesize deterministic record entries from file list (e.g. image/audio archive without tabular manifest)
            records = [
                {"id": entry.get("filename") or f"item_{idx}"}
                for idx, entry in enumerate(inspection.get("files") or [])
            ]

        split_payload = create_reproducible_split(
            dataset_id=ds["id"],
            version_id=version["id"],
            records=records,
            strategy=strategy,
            random_seed=random_seed,
            split_ratios=split_ratios,
            grouping_column=grouping_column,
            stratification_column=stratification_column,
            time_column=time_column,
            id_column=id_column,
            custom_assignments=custom_assignments,
        )
        if not split_payload["leakage_check_passed"]:
            raise ResearchInputValidationError("Generated split failed group/overlap leakage validation.")

        return self.repository.save_split({
            **split_payload,
            "owner_id": owner_id,
            "project_id": ds["project_id"],
            "name": name.strip() or f"{strategy}_seed_{random_seed}",
        })

    def list_splits(self, *, owner_id: str, version_id: str) -> list[dict[str, Any]]:
        version = self.get_version(owner_id=owner_id, version_id=version_id)
        return self.repository.list_splits(owner_id, version["id"])

    def approve_split(self, *, owner_id: str, split_id: str) -> dict[str, Any]:
        split = self.repository.get_split(owner_id, split_id)
        if split is None:
            raise AnalysisNotFoundError("Dataset split was not found.")
        self._require_dataset(owner_id, split["dataset_id"])
        if not split.get("leakage_check_passed", True):
            raise ResearchInputValidationError("Cannot approve a split that failed leakage checks.")
        return self.repository.approve_split(owner_id, split["id"])

    def check_methodology_compatibility(
        self,
        *,
        owner_id: str,
        methodology_id: str,
        version_id: str,
        link_if_compatible: bool = False,
        researcher_approved: bool = False,
    ) -> dict[str, Any]:
        version = self.get_version(owner_id=owner_id, version_id=version_id)
        methodology = self.repository.get_methodology(owner_id, methodology_id)
        if methodology is None:
            raise AnalysisNotFoundError("Research methodology was not found.")
        if methodology["project_id"] != version["project_id"]:
            raise ResearchInputValidationError("Dataset version and methodology belong to different projects.")

        inspection = self.repository.get_latest_inspection_for_version(owner_id, version["id"])
        splits = self.repository.list_splits(owner_id, version["id"])
        approved_splits = [s for s in splits if s.get("status") == "approved"]

        checks: list[dict[str, str]] = []
        warnings: list[str] = []
        issues: list[str] = []

        if inspection and inspection.get("validation_status") == "invalid":
            issues.append("Latest dataset inspection reported validation errors.")
        else:
            checks.append({"check": "dataset_validation", "detail": "Dataset validation has no blocking errors."})

        if not approved_splits:
            warnings.append("Dataset version does not yet have a researcher-approved split.")
        else:
            checks.append({"check": "approved_splits", "detail": f"{len(approved_splits)} approved split(s) available."})

        # Check split strategy alignment with methodology declaration without mutating methodology
        meth_split_text = str(methodology.get("dataset_split_strategy") or "").lower()
        for keyword in ("stratified", "group", "time"):
            if keyword in meth_split_text and approved_splits:
                if not any(s.get("strategy") == keyword for s in approved_splits):
                    warnings.append(
                        f"Methodology specifies '{keyword}' split strategy, which has not yet been approved on this dataset version."
                    )

        # Check whether labeled metrics in methodology have label distribution when tabular/text
        facts = (inspection or {}).get("measured_facts") or {}
        if facts.get("modality") in {"tabular", "text"}:
            has_labels = bool(facts.get("class_distribution") or facts.get("label_distribution") or (inspection or {}).get("inferred_suggestions", {}).get("potential_target_columns"))
            if not has_labels:
                warnings.append("No explicit label/target column detected; confirm suitability for supervised methodology metrics.")

        status = "incompatible" if issues else ("compatible_with_warnings" if warnings else "compatible")
        report = {
            "methodology_id": methodology["id"],
            "methodology_version": methodology["version"],
            "dataset_id": version["dataset_id"],
            "dataset_version_id": version["id"],
            "compatibility_status": status,
            "passed_checks": checks,
            "warnings": warnings,
            "issues": issues,
            "methodology_modified": False,
        }

        if link_if_compatible and not issues:
            if not researcher_approved:
                raise ResearchInputValidationError(
                    "Researcher approval is required to attach a dataset version to a methodology."
                )
            link = self.repository.save_methodology_dataset_link(
                methodology_id=methodology["id"],
                dataset_version_id=version["id"],
                project_id=methodology["project_id"],
                owner_id=owner_id,
                compatibility_status=status,
                compatibility_report=report,
                researcher_approved=True,
            )
            report["link"] = link
        return report
