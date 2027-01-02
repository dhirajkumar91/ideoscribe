"""Publication Manuscript Export Engine (Markdown, LaTeX, PDF, DOCX capability check)."""

from __future__ import annotations

import importlib.util
from pathlib import PurePosixPath
from typing import Any

from adapters.storage.local_stores import LocalExperimentArtifactStore
from research_core.config import PlatformSettings
from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.services.manuscript.schemas import ExportFormat, ManuscriptExportInput
from research_core.storage.base import ExperimentArtifactStore, StorageSecurityError, StoredObjectRef


class UnsupportedExportCapabilityError(ResearchInputValidationError):
    """Raised when an export format library is absent in the current environment."""

    def __init__(self, export_format: str, reason: str, export_record: dict[str, Any] | None = None) -> None:
        super().__init__(reason)
        self.export_format = export_format
        self.export_record = export_record


def _escape_tex(text: str) -> str:
    escaped = text or ""
    for ch, rep in (("&", "\\&"), ("%", "\\%"), ("#", "\\#"), ("$", "\\$")):
        escaped = escaped.replace(ch, rep)
    return escaped


def _render_markdown_export(manuscript: dict[str, Any], version: dict[str, Any], target_venue: str) -> str:
    sc = version.get("structured_content") or {}
    lines = [
        "---",
        f"title: {version['title']}",
        f"manuscript_id: {manuscript['id']}",
        f"version: v{version['version_number']}",
        f"citation_style: {sc.get('citation_style') or manuscript.get('citation_style')}",
        f"target_venue: {target_venue or manuscript.get('target_venue') or 'unspecified'}",
        f"evidence_digest: {version.get('source_snapshot', {}).get('evidence_snapshot_digest', '')}",
        "---",
        "",
        f"# {version['title']}",
        "",
    ]
    if sc.get("abstract"):
        lines.extend(["## Abstract", "", sc["abstract"], ""])

    for sec in sc.get("sections") or []:
        lines.extend([f"## {sec['heading']}", "", sec.get("content") or "", ""])

    artifacts = sc.get("artifacts") or []
    if artifacts:
        lines.extend(["## Tables and Figures", ""])
        for art in artifacts:
            lines.extend([art.get("rendered_markdown") or f"*{art['title']}*", ""])

    citations = sc.get("citations") or []
    if citations:
        lines.extend(["## Formatted References", ""])
        for c in citations:
            lines.append(f"- {c.get('formatted_reference') or c['citation_key']}")
        lines.append("")
    return "\n".join(lines)


def _render_latex_export(manuscript: dict[str, Any], version: dict[str, Any], target_venue: str) -> str:
    sc = version.get("structured_content") or {}
    venue = (target_venue or manuscript.get("target_venue") or "").lower()
    style = sc.get("citation_style") or manuscript.get("citation_style") or "IEEE"
    doc_class = "IEEEtran" if ("ieee" in venue or style == "IEEE") else "article"

    lines = [
        f"\\documentclass{{{doc_class}}}",
        "\\usepackage[utf8]{inputenc}",
        "\\usepackage{hyperref}",
        f"% Manuscript ID: {manuscript['id']} | Version: v{version['version_number']}",
        f"% Target Venue: {target_venue or manuscript.get('target_venue') or 'general'}",
        f"\\title{{{_escape_tex(version['title'])}}}",
        "\\begin{document}",
        "\\maketitle",
        "",
    ]
    if sc.get("abstract"):
        lines.extend(["\\begin{abstract}", _escape_tex(sc["abstract"]), "\\end{abstract}", ""])

    for sec in sc.get("sections") or []:
        if sec["section_type"] == "references":
            continue
        lines.extend([f"\\section{{{_escape_tex(sec['heading'])}}}", _escape_tex(sec.get("content") or ""), ""])

    for art in sc.get("artifacts") or []:
        if art.get("rendered_latex"):
            lines.extend([art["rendered_latex"], ""])

    citations = sc.get("citations") or []
    if citations:
        lines.extend([f"\\begin{{thebibliography}}{{{max(9, len(citations))}}}"])
        for c in citations:
            lines.append(f"\\bibitem{{{c['citation_key']}}} {_escape_tex(c.get('formatted_reference') or c['citation_key'])}")
        lines.extend(["\\end{thebibliography}", ""])

    lines.append("\\end{document}")
    return "\n".join(lines)


def _render_pdf_export(markdown_text: str) -> bytes:
    if not importlib.util.find_spec("pymupdf"):
        raise ImportError("pymupdf is not installed")
    import pymupdf  # type: ignore[import-untyped]

    doc = pymupdf.open()
    width, height = 595.0, 842.0  # A4
    margin = 50.0
    y = margin
    page = doc.new_page(width=width, height=height)

    for raw_line in markdown_text.splitlines():
        line = raw_line.rstrip()
        if not line:
            y += 10
            continue
        # Wrap long lines cleanly to ~85 chars for readable PDF text layout
        chunks = [line[i : i + 85] for i in range(0, len(line), 85)] or [""]
        for chunk in chunks:
            if y > height - margin:
                page = doc.new_page(width=width, height=height)
                y = margin
            fontsize = 14 if line.startswith("# ") else (11.5 if line.startswith("## ") else 9.5)
            page.insert_text((margin, y), chunk, fontsize=fontsize)
            y += fontsize + 4

    data = doc.tobytes()
    doc.close()
    return data


class ManuscriptExportService:
    """Exports immutable approved manuscript versions and records verifiable export history."""

    def __init__(self, repository: Any, *, artifact_store: ExperimentArtifactStore | None = None) -> None:
        self._repo = repository
        self._artifact_store = artifact_store

    def _store(self) -> ExperimentArtifactStore:
        if self._artifact_store is not None:
            return self._artifact_store
        return LocalExperimentArtifactStore(PlatformSettings.from_env().storage.experiment_artifacts_dir)

    def supported_formats(self) -> dict[str, bool]:
        return {
            "markdown": True,
            "latex": True,
            "pdf": bool(importlib.util.find_spec("pymupdf")),
            "docx": bool(importlib.util.find_spec("docx")),
        }

    def export_manuscript(
        self,
        *,
        owner_id: str,
        manuscript_id: str,
        params: ManuscriptExportInput,
    ) -> dict[str, Any]:
        ms = self._repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")

        version_id = params.version_id or ms.get("current_version_id")
        if not version_id:
            raise ResearchInputValidationError("Manuscript has no immutable version snapshot; approve the manuscript before exporting.")
        version = self._repo.get_manuscript_version(owner_id, manuscript_id, str(version_id))
        if version is None:
            raise AnalysisNotFoundError(f"Manuscript version '{version_id}' not found.")
        if version.get("status_at_snapshot") not in {"approved", "exported"} and ms.get("status") not in {"approved", "exported"}:
            raise ResearchInputValidationError(
                "Only immutable approved manuscript versions can be exported. Approve the manuscript first."
            )

        fmt: ExportFormat = params.export_format
        venue = (params.target_venue or ms.get("target_venue") or "").strip()

        # Idempotent export: return an existing completed export for the same version + format + target venue.
        existing_exports = self._repo.list_manuscript_exports(owner_id, manuscript_id)
        for existing in existing_exports:
            if (
                existing.get("manuscript_version_id") == version["id"]
                and existing.get("export_format") == fmt
                and (existing.get("target_venue") or "").strip() == venue
                and existing.get("export_status") == "completed"
            ):
                return existing

        ext_map = {"markdown": "md", "latex": "tex", "pdf": "pdf", "docx": "docx"}
        mime_map = {
            "markdown": "text/markdown",
            "latex": "application/x-tex",
            "pdf": "application/pdf",
            "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        }

        if fmt == "docx" and not importlib.util.find_spec("docx"):
            reason = "DOCX export is unsupported in this environment because python-docx is not installed."
            rec = self._repo.create_manuscript_export(
                {
                    "owner_id": owner_id,
                    "manuscript_id": manuscript_id,
                    "manuscript_version_id": version["id"],
                    "export_format": fmt,
                    "target_venue": venue,
                    "export_status": "unsupported",
                    "error_message": reason,
                }
            )
            raise UnsupportedExportCapabilityError(fmt, reason, export_record=rec)

        md_text = _render_markdown_export(ms, version, venue)
        if fmt == "markdown":
            payload = md_text.encode("utf-8")
        elif fmt == "latex":
            payload = _render_latex_export(ms, version, venue).encode("utf-8")
        elif fmt == "pdf":
            try:
                payload = _render_pdf_export(md_text)
            except Exception as exc:  # noqa: BLE001
                reason = f"PDF export failed or runtime library is unavailable: {exc}"
                rec = self._repo.create_manuscript_export(
                    {
                        "owner_id": owner_id,
                        "manuscript_id": manuscript_id,
                        "manuscript_version_id": version["id"],
                        "export_format": fmt,
                        "target_venue": venue,
                        "export_status": "unsupported",
                        "error_message": reason,
                    }
                )
                raise UnsupportedExportCapabilityError(fmt, reason, export_record=rec) from exc
        else:
            # Optional python-docx branch when python-docx is present
            import io
            import docx  # type: ignore[import-untyped]

            document = docx.Document()
            document.add_heading(version["title"], level=0)
            for sec in (version.get("structured_content") or {}).get("sections") or []:
                document.add_heading(sec["heading"], level=1)
                document.add_paragraph(sec.get("content") or "")
            buf = io.BytesIO()
            document.save(buf)
            payload = buf.getvalue()

        export_seq = len(existing_exports) + 1
        filename = f"manuscript_v{version['version_number']}_{export_seq}.{ext_map[fmt]}"
        ref = self._store().store_artifact(
            owner_id=owner_id,
            project_id=ms["project_id"],
            experiment_id=f"manuscript_{ms['id']}",
            filename=filename,
            content=payload,
            content_type=mime_map[fmt],
        )
        export_rec = self._repo.create_manuscript_export(
            {
                "owner_id": owner_id,
                "manuscript_id": manuscript_id,
                "manuscript_version_id": version["id"],
                "export_format": fmt,
                "target_venue": venue,
                "storage_reference": ref.storage_uri,
                "filename": ref.filename,
                "size_bytes": ref.size_bytes,
                "checksum": ref.sha256,
                "export_status": "completed",
                "error_message": "",
            }
        )
        if ms["status"] == "approved":
            self._repo.update_manuscript(owner_id, manuscript_id, {"status": "exported"})
        return export_rec

    def download_export(
        self,
        *,
        owner_id: str,
        manuscript_id: str,
        export_id: str,
    ) -> dict[str, Any]:
        """Read and integrity-verify an owner-scoped completed manuscript export for browser download."""
        ms = self._repo.get_manuscript(owner_id, manuscript_id)
        if ms is None:
            raise AnalysisNotFoundError(f"Manuscript '{manuscript_id}' not found.")
        export_rec = self._repo.get_manuscript_export(owner_id, manuscript_id, export_id)
        if export_rec is None:
            raise AnalysisNotFoundError(f"Manuscript export '{export_id}' not found.")
        if export_rec.get("export_status") != "completed":
            raise ResearchInputValidationError(
                f"Export '{export_id}' is not downloadable (status={export_rec.get('export_status')})."
            )
        storage_uri = str(export_rec.get("storage_reference") or "").strip()
        prefix = "local://experiment_artifact/"
        if not storage_uri.startswith(prefix):
            raise StorageSecurityError("Unsupported or invalid export storage reference.")
        rel_path = storage_uri[len(prefix):]
        parts = PurePosixPath(rel_path).parts
        if len(parts) < 4 or ".." in parts:
            raise StorageSecurityError("Malformed export storage path rejected.")
        ref_owner, ref_project, ref_obj = parts[0], parts[1], parts[2]
        if ref_owner != owner_id or ref_project != ms["project_id"] or ref_obj != f"manuscript_{ms['id']}":
            raise StorageSecurityError("Export storage path does not match manuscript owner/project scope.")
        filename = PurePosixPath(rel_path).name
        if not filename:
            raise StorageSecurityError("Export filename is missing.")

        mime_map = {
            "markdown": "text/markdown; charset=utf-8",
            "latex": "application/x-tex; charset=utf-8",
            "pdf": "application/pdf",
            "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        }
        content_type = mime_map.get(str(export_rec.get("export_format") or ""), "application/octet-stream")
        ref = StoredObjectRef(
            object_id=ref_obj,
            kind="experiment_artifact",
            owner_id=ref_owner,
            project_id=ref_project,
            relative_path=rel_path,
            filename=filename,
            sha256=str(export_rec.get("checksum") or ""),
            size_bytes=int(export_rec.get("size_bytes") or 0),
            storage_uri=storage_uri,
            content_type=content_type,
        )
        content = self._store().get_artifact(ref)
        return {
            "content": content,
            "filename": export_rec.get("filename") or filename,
            "media_type": content_type,
            "sha256": str(export_rec.get("checksum") or ""),
            "size_bytes": len(content),
        }
