"""Owner-scoped Phase 3 Dataset Intelligence and Management endpoints."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile

from adapters.persistence.postgres_dataset import PostgresDatasetRepository
from api.client_identity import required_client_id
from api.schemas.datasets import (
    DatasetInspectRequest,
    DatasetSplitCreateRequest,
    DatasetValidateRequest,
    MethodologyCompatibilityRequest,
)
from research_core.exceptions import (
    AnalysisNotFoundError,
    DocumentValidationError,
    ResearchInputValidationError,
)
from research_core.ownership import OwnershipViolationError
from research_core.services.dataset_management import DatasetManagementService
from research_core.storage.base import StorageSecurityError

router = APIRouter()


def _repository() -> PostgresDatasetRepository:
    return PostgresDatasetRepository()


def _service() -> DatasetManagementService:
    return DatasetManagementService(_repository())


def _read_upload_bounded(upload: UploadFile, max_bytes: int) -> bytes:
    chunks: list[bytes] = []
    total = 0
    try:
        while True:
            chunk = upload.file.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise HTTPException(
                    status_code=413,
                    detail=f"Uploaded dataset exceeds the {max_bytes} byte limit.",
                )
            chunks.append(chunk)
    finally:
        try:
            upload.file.close()
        except OSError:
            pass
    if total == 0:
        raise HTTPException(status_code=422, detail="Uploaded dataset file is empty.")
    return b"".join(chunks)


def _parse_metadata_json(raw: str | None) -> dict[str, Any]:
    if not raw or not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"Invalid metadata_json: {exc}") from exc
    if not isinstance(parsed, dict):
        raise HTTPException(status_code=422, detail="metadata_json must be a JSON object.")
    return parsed


@router.post("/projects/{project_id}/datasets")
def upload_project_dataset(
    project_id: str,
    file: UploadFile = File(...),
    name: str = Form(default=""),
    description: str = Form(default=""),
    domain_id: str = Form(default="general"),
    target_column: str | None = Form(default=None),
    metadata_json: str | None = Form(default=None),
    owner_id: str = Depends(required_client_id),
):
    service = _service()
    content = _read_upload_bounded(file, service.max_dataset_bytes)
    meta = _parse_metadata_json(metadata_json)
    try:
        return service.upload_or_register_dataset(
            owner_id=owner_id,
            project_id=project_id,
            name=name,
            filename=file.filename or "dataset.bin",
            content=content,
            description=description,
            domain_id=domain_id,
            metadata=meta,
            target_column=target_column,
            content_type=file.content_type or "application/octet-stream",
        )
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (DocumentValidationError, ResearchInputValidationError, StorageSecurityError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/projects/{project_id}/datasets")
def list_project_datasets(
    project_id: str,
    owner_id: str = Depends(required_client_id),
):
    service = _service()
    try:
        return {"items": service.list_datasets(owner_id=owner_id, project_id=project_id)}
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/datasets/{dataset_id}")
def get_dataset(
    dataset_id: str,
    owner_id: str = Depends(required_client_id),
):
    service = _service()
    try:
        return service.get_dataset(owner_id=owner_id, dataset_id=dataset_id)
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.delete("/datasets/{dataset_id}")
def delete_dataset(
    dataset_id: str,
    force: bool = Query(default=False),
    owner_id: str = Depends(required_client_id),
):
    service = _service()
    try:
        return service.delete_dataset(owner_id=owner_id, dataset_id=dataset_id, force=force)
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ResearchInputValidationError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/datasets/{dataset_id}/inspect")
def inspect_dataset_endpoint(
    dataset_id: str,
    body: DatasetInspectRequest = DatasetInspectRequest(),
    owner_id: str = Depends(required_client_id),
):
    service = _service()
    try:
        return service.inspect_dataset(
            owner_id=owner_id,
            dataset_id=dataset_id,
            version_id=body.version_id,
            target_column=body.target_column,
            domain_id=body.domain_id,
        )
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (StorageSecurityError, ResearchInputValidationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/datasets/{dataset_id}/inspection")
def get_dataset_inspection(
    dataset_id: str,
    owner_id: str = Depends(required_client_id),
):
    service = _service()
    try:
        return service.get_latest_inspection(owner_id=owner_id, dataset_id=dataset_id)
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/datasets/{dataset_id}/versions")
def create_dataset_version(
    dataset_id: str,
    file: UploadFile = File(...),
    parent_version_id: str | None = Form(default=None),
    target_column: str | None = Form(default=None),
    metadata_json: str | None = Form(default=None),
    owner_id: str = Depends(required_client_id),
):
    service = _service()
    content = _read_upload_bounded(file, service.max_dataset_bytes)
    meta = _parse_metadata_json(metadata_json)
    try:
        return service.create_new_version(
            owner_id=owner_id,
            dataset_id=dataset_id,
            filename=file.filename or "dataset.bin",
            content=content,
            parent_version_id=parent_version_id,
            metadata=meta,
            target_column=target_column,
            content_type=file.content_type or "application/octet-stream",
        )
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (DocumentValidationError, ResearchInputValidationError, StorageSecurityError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/datasets/{dataset_id}/versions")
def list_dataset_versions(
    dataset_id: str,
    owner_id: str = Depends(required_client_id),
):
    service = _service()
    try:
        return {"items": service.list_versions(owner_id=owner_id, dataset_id=dataset_id)}
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get("/dataset-versions/{version_id}")
def get_dataset_version(
    version_id: str,
    owner_id: str = Depends(required_client_id),
):
    service = _service()
    try:
        return service.get_version(owner_id=owner_id, version_id=version_id)
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/dataset-versions/{version_id}/validate")
def validate_dataset_version(
    version_id: str,
    body: DatasetValidateRequest = DatasetValidateRequest(),
    owner_id: str = Depends(required_client_id),
):
    service = _service()
    try:
        return service.validate_version(
            owner_id=owner_id,
            version_id=version_id,
            target_column=body.target_column,
        )
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (StorageSecurityError, ResearchInputValidationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/dataset-versions/{version_id}/splits")
def create_dataset_split(
    version_id: str,
    body: DatasetSplitCreateRequest,
    owner_id: str = Depends(required_client_id),
):
    service = _service()
    try:
        return service.create_split(
            owner_id=owner_id,
            version_id=version_id,
            name=body.name,
            strategy=body.strategy,
            random_seed=body.random_seed,
            split_ratios=body.split_ratios,
            grouping_column=body.grouping_column,
            stratification_column=body.stratification_column,
            time_column=body.time_column,
            id_column=body.id_column,
            custom_assignments=body.custom_assignments,
        )
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ResearchInputValidationError, StorageSecurityError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/dataset-versions/{version_id}/splits")
def list_dataset_splits(
    version_id: str,
    owner_id: str = Depends(required_client_id),
):
    service = _service()
    try:
        return {"items": service.list_splits(owner_id=owner_id, version_id=version_id)}
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.post("/dataset-splits/{split_id}/approve")
def approve_dataset_split(
    split_id: str,
    owner_id: str = Depends(required_client_id),
):
    service = _service()
    try:
        return service.approve_split(owner_id=owner_id, split_id=split_id)
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ResearchInputValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/methodologies/{methodology_id}/datasets/{version_id}/compatibility")
def check_methodology_dataset_compatibility(
    methodology_id: str,
    version_id: str,
    body: MethodologyCompatibilityRequest = MethodologyCompatibilityRequest(),
    owner_id: str = Depends(required_client_id),
):
    service = _service()
    try:
        return service.check_methodology_compatibility(
            owner_id=owner_id,
            methodology_id=methodology_id,
            version_id=version_id,
            link_if_compatible=body.link_if_compatible,
            researcher_approved=body.researcher_approved,
        )
    except AnalysisNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OwnershipViolationError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ResearchInputValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
