"""FastAPI routes for Phase 9 Research Manuscript Generation, Review, Validation & Export."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from adapters.persistence.postgres_manuscript import PostgresManuscriptRepository
from api.client_identity import required_client_id
from api.schemas.manuscript import (
    CitationPatchInput,
    CitationValidateInput,
    FigureGenerateInput,
    ManuscriptCreateInput,
    ManuscriptExportInput,
    ManuscriptReviewActionInput,
    ManuscriptUpdateInput,
    OutlineGenerateInput,
    OutlinePatchInput,
    SectionGenerateInput,
    SectionPatchInput,
    SectionRewriteInput,
    TableGenerateInput,
    VersionCompareInput,
)
from execution.sandbox import SecurityPolicyViolationError, redact_sensitive_text
from research_core.exceptions import (
    AnalysisNotFoundError,
    DocumentValidationError,
    ResearchInputValidationError,
)
from research_core.ownership import OwnershipViolationError
from research_core.services.manuscript import ManuscriptRegistry, UnsupportedExportCapabilityError
from research_core.storage.base import StorageSecurityError

router = APIRouter()


def _registry() -> ManuscriptRegistry:
    repo = PostgresManuscriptRepository()
    return ManuscriptRegistry(repo)


def _safe_error(exc: Exception) -> str:
    cleaned, _ = redact_sensitive_text(str(exc))
    return cleaned[:400]


def _handle_err(exc: Exception) -> HTTPException:
    if isinstance(exc, AnalysisNotFoundError):
        return HTTPException(status_code=404, detail=_safe_error(exc))
    if isinstance(exc, OwnershipViolationError):
        return HTTPException(status_code=403, detail=_safe_error(exc))
    if isinstance(exc, UnsupportedExportCapabilityError):
        return HTTPException(
            status_code=422,
            detail={
                "message": _safe_error(exc),
                "export_format": exc.export_format,
                "export_status": "unsupported",
                "supported": False,
                "export_record": exc.export_record,
            },
        )
    if isinstance(
        exc,
        (
            ResearchInputValidationError,
            DocumentValidationError,
            StorageSecurityError,
            SecurityPolicyViolationError,
        ),
    ):
        return HTTPException(status_code=422, detail=_safe_error(exc))
    return HTTPException(status_code=500, detail="Unexpected manuscript service error.")


@router.post("/projects/{project_id}/manuscripts")
def create_manuscript(
    project_id: str,
    body: ManuscriptCreateInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().create_manuscript(owner_id=owner_id, project_id=project_id, payload=body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/projects/{project_id}/manuscripts")
def list_project_manuscripts(
    project_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        reg = _registry()
        resolved = reg.repo.resolve_project(owner_id, project_id)
        if resolved is None:
            raise AnalysisNotFoundError(f"Project '{project_id}' not found for owner.")
        canonical_id = resolved["id"]
        return {"project_id": canonical_id, "manuscripts": reg.repo.list_manuscripts(owner_id, canonical_id)}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/manuscripts/{manuscript_id}")
def get_manuscript(
    manuscript_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().get_manuscript_bundle(owner_id, manuscript_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.patch("/manuscripts/{manuscript_id}")
def update_manuscript(
    manuscript_id: str,
    body: ManuscriptUpdateInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().update_manuscript_metadata(owner_id, manuscript_id, body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/manuscripts/{manuscript_id}/evidence/refresh")
def refresh_manuscript_evidence(
    manuscript_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().refresh_evidence(owner_id, manuscript_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/manuscripts/{manuscript_id}/evidence")
def get_manuscript_evidence(
    manuscript_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        reg = _registry()
        ms = reg.repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        return reg.evidence.aggregate_project_evidence(owner_id=owner_id, project_id=ms["project_id"])
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/manuscripts/{manuscript_id}/outline/generate")
def generate_manuscript_outline(
    manuscript_id: str,
    body: OutlineGenerateInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        sections = _registry().generate_outline(owner_id, manuscript_id, body)
        return {"manuscript_id": manuscript_id, "sections": sections}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/manuscripts/{manuscript_id}/outline")
def get_manuscript_outline(
    manuscript_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        reg = _registry()
        ms = reg.repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        return {"manuscript_id": manuscript_id, "sections": reg.repo.list_sections(owner_id, manuscript_id)}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.patch("/manuscripts/{manuscript_id}/outline")
def patch_manuscript_outline(
    manuscript_id: str,
    body: OutlinePatchInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        sections = _registry().patch_outline(owner_id, manuscript_id, body)
        return {"manuscript_id": manuscript_id, "sections": sections}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/manuscripts/{manuscript_id}/sections/{section_id}/generate")
def generate_manuscript_section(
    manuscript_id: str,
    section_id: str,
    body: SectionGenerateInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().generate_section(owner_id, manuscript_id, section_id, body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/manuscripts/{manuscript_id}/sections/{section_id}/rewrite")
def rewrite_manuscript_section(
    manuscript_id: str,
    section_id: str,
    body: SectionRewriteInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().rewrite_section(owner_id, manuscript_id, section_id, body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.patch("/manuscripts/{manuscript_id}/sections/{section_id}")
def patch_manuscript_section(
    manuscript_id: str,
    section_id: str,
    body: SectionPatchInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().patch_section(owner_id, manuscript_id, section_id, body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/manuscripts/{manuscript_id}/sections")
def list_manuscript_sections(
    manuscript_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        reg = _registry()
        ms = reg.repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        return {"manuscript_id": manuscript_id, "sections": reg.repo.list_sections(owner_id, manuscript_id)}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/manuscripts/{manuscript_id}/validate")
def validate_manuscript(
    manuscript_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().validate_claims(owner_id, manuscript_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/manuscripts/{manuscript_id}/claims")
def list_manuscript_claims(
    manuscript_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        reg = _registry()
        ms = reg.repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        return {"manuscript_id": manuscript_id, "claims": reg.repo.list_manuscript_claims(owner_id, manuscript_id)}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/manuscripts/{manuscript_id}/citations")
def list_manuscript_citations(
    manuscript_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        reg = _registry()
        ms = reg.repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        return {"manuscript_id": manuscript_id, "citations": reg.repo.list_citations(owner_id, manuscript_id)}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.patch("/manuscripts/{manuscript_id}/citations/{citation_id}")
def patch_manuscript_citation(
    manuscript_id: str,
    citation_id: str,
    body: CitationPatchInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().update_citation_metadata(owner_id, manuscript_id, citation_id, body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/manuscripts/{manuscript_id}/citations/validate")
def validate_manuscript_citations(
    manuscript_id: str,
    body: CitationValidateInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().validate_citations(owner_id, manuscript_id, body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/manuscripts/{manuscript_id}/figures/generate")
def generate_manuscript_figure(
    manuscript_id: str,
    body: FigureGenerateInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().generate_figure(owner_id, manuscript_id, body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/manuscripts/{manuscript_id}/tables/generate")
def generate_manuscript_table(
    manuscript_id: str,
    body: TableGenerateInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().generate_table(owner_id, manuscript_id, body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/manuscripts/{manuscript_id}/versions")
def list_manuscript_versions(
    manuscript_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        reg = _registry()
        ms = reg.repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        return {"manuscript_id": manuscript_id, "versions": reg.repo.list_manuscript_versions(owner_id, manuscript_id)}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/manuscripts/{manuscript_id}/versions/{version_id}")
def get_manuscript_version(
    manuscript_id: str,
    version_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        reg = _registry()
        ver = reg.repo.get_manuscript_version(owner_id, manuscript_id, version_id)
        if ver is None:
            raise AnalysisNotFoundError("Manuscript version not found.")
        return ver
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/manuscripts/{manuscript_id}/versions/compare")
def compare_manuscript_versions(
    manuscript_id: str,
    body: VersionCompareInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().versioning.compare_versions(
            owner_id=owner_id,
            manuscript_id=manuscript_id,
            base_version_id=body.base_version_id,
            target_version_id=body.target_version_id,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/manuscripts/{manuscript_id}/versions/{version_id}/restore")
def restore_manuscript_version(
    manuscript_id: str,
    version_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().versioning.restore_as_new_version(
            owner_id=owner_id,
            manuscript_id=manuscript_id,
            version_id=version_id,
            restored_by=owner_id,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/manuscripts/{manuscript_id}/review/approve")
def approve_manuscript_review(
    manuscript_id: str,
    body: ManuscriptReviewActionInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().approve_manuscript(owner_id, manuscript_id, body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/manuscripts/{manuscript_id}/review/reject")
def reject_manuscript_review(
    manuscript_id: str,
    body: ManuscriptReviewActionInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().reject_manuscript(owner_id, manuscript_id, body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/manuscripts/{manuscript_id}/export")
def export_manuscript(
    manuscript_id: str,
    body: ManuscriptExportInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().export_manuscript(owner_id, manuscript_id, body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/manuscripts/{manuscript_id}/exports")
def list_manuscript_exports(
    manuscript_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        reg = _registry()
        ms = reg.repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        return {"manuscript_id": manuscript_id, "exports": reg.repo.list_manuscript_exports(owner_id, manuscript_id)}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/manuscripts/{manuscript_id}/exports/{export_id}/download")
def download_manuscript_export(
    manuscript_id: str,
    export_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        downloaded = _registry().download_export(owner_id, manuscript_id, export_id)
        safe_name = str(downloaded["filename"]).replace('"', "").replace("\r", "").replace("\n", "")
        return Response(
            content=downloaded["content"],
            media_type=downloaded["media_type"],
            headers={
                "Content-Disposition": f'attachment; filename="{safe_name}"',
                "X-Export-SHA256": downloaded["sha256"],
                "X-Content-Type-Options": "nosniff",
            },
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Exported file is missing from storage.") from exc
    except Exception as exc:
        raise _handle_err(exc) from exc
