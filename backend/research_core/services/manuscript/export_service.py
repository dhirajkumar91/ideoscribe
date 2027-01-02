"""Publication Manuscript Export Engine (Markdown, LaTeX, PDF, DOCX capability check)."""

from __future__ import annotations

import importlib.util
from typing import Any

from adapters.storage.local_stores import LocalExperimentArtifactStore
from research_core.config import PlatformSettings
from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.services.manuscript.schemas import ExportFormat, ManuscriptExportInput
from research_core.storage.base import ExperimentArtifactStore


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
        f"version: {'draft (not approved)' if version.get('draft') else 'v' + str(version['version_number'])}",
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

    visuals = {v["key"]: v for v in sc.get("visuals") or [] if v.get("key")}
    for sec in sc.get("sections") or []:
        lines.extend([f"## {sec['heading']}", "", _markdown_visuals(sec.get("content") or "", visuals), ""])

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


def _markdown_visuals(content: str, visuals: dict[str, dict[str, Any]]) -> str:
    """Replace {{table:key}} / {{figure:key}} markers with a Markdown table or a figure caption."""
    from research_core.services.manuscript.paper_markup import VISUAL_MARKER

    def replace(match: Any) -> str:
        visual = visuals.get(match.group(2).lower())
        if visual is None:
            return ""
        if visual["kind"] == "table":
            cols = visual.get("columns") or []
            rows = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
            rows += ["| " + " | ".join(str(c).replace("|", "/") for c in row) + " |" for row in visual.get("rows") or []]
            return f"**Table {visual.get('number')}.** {visual.get('caption', '')}\n\n" + "\n".join(rows)
        return f"*Fig. {visual.get('number')}. {visual.get('caption', '')} (figure included in the PDF and DOCX exports)*"

    return VISUAL_MARKER.sub(replace, content)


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
        body = _markdown_visuals(sec.get("content") or "", {v["key"]: v for v in sc.get("visuals") or [] if v.get("key")})
        lines.extend([f"\\section{{{_escape_tex(sec['heading'])}}}", _escape_tex(body), ""])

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


EXTENSIONS = {"markdown": "md", "latex": "tex", "pdf": "pdf", "docx": "docx"}
MIME_TYPES = {
    "markdown": "text/markdown",
    "latex": "application/x-tex",
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def _paper_kwargs(manuscript: dict[str, Any], version: dict[str, Any], venue: str) -> dict[str, Any]:
    sc = version.get("structured_content") or {}
    sections = list(sc.get("sections") or [])
    legacy = [a.get("rendered_markdown") or "" for a in sc.get("artifacts") or [] if a.get("rendered_markdown")]
    if legacy:  # figure/table artifacts of manually written manuscripts
        last = max((s.get("sort_order", 0) for s in sections), default=0)
        sections.append({"section_type": "artifacts", "heading": "Tables and Figures", "sort_order": last + 1,
                         "content": "\n\n".join(legacy)})
        sections.sort(key=lambda s: (s.get("section_type") == "references", s.get("sort_order", 0)))
    return {
        "title": version["title"],
        "abstract": sc.get("abstract") or "",
        "keywords": list(sc.get("keywords") or []),
        "sections": sections,
        "citations": list(sc.get("citations") or []),
        "citation_style": sc.get("citation_style") or manuscript.get("citation_style") or "IEEE",
        "visuals": list(sc.get("visuals") or []),
        "authors": sc.get("authors") or "",
        "affiliation": sc.get("affiliation") or "",
        "manuscript_type": sc.get("manuscript_type") or manuscript.get("manuscript_type") or "",
        "target_venue": venue or manuscript.get("target_venue") or "",
        "draft": bool(version.get("draft")),
    }


def _render_docx_export(manuscript: dict[str, Any], version: dict[str, Any], venue: str = "") -> bytes:
    from research_core.services.manuscript.docx_renderer import render_docx

    return render_docx(**_paper_kwargs(manuscript, version, venue))


def _render_pdf_export(manuscript: dict[str, Any], version: dict[str, Any], venue: str = "") -> bytes:
    if not importlib.util.find_spec("pymupdf"):
        raise ImportError("pymupdf is not installed")
    from research_core.services.manuscript.paper_document import build_paper
    from research_core.services.manuscript.pdf_renderer import render_pdf

    return render_pdf(build_paper(**_paper_kwargs(manuscript, version, venue)))


def render_export_bytes(manuscript: dict[str, Any], version: dict[str, Any], fmt: str, venue: str) -> bytes:
    """Render an immutable manuscript version to bytes. Deterministic for a given version."""
    md_text = _render_markdown_export(manuscript, version, venue)
    if fmt == "markdown":
        return md_text.encode("utf-8")
    if fmt == "latex":
        return _render_latex_export(manuscript, version, venue).encode("utf-8")
    if fmt == "pdf":
        return _render_pdf_export(manuscript, version, venue)
    if fmt == "docx":
        return _render_docx_export(manuscript, version, venue)
    raise ResearchInputValidationError(f"Unsupported export format '{fmt}'.")


DRAFT_FORMATS = ("pdf", "docx", "markdown")


def render_draft_bytes(
    manuscript: dict[str, Any],
    sections: list[dict[str, Any]],
    citations: list[dict[str, Any]],
    artifacts: list[dict[str, Any]],
    fmt: str,
) -> bytes:
    """Render the current, unapproved text. Marked as a draft; creates no export record or version."""
    from research_core.services.manuscript.versioning_service import build_structured_content

    if fmt not in DRAFT_FORMATS:
        raise ResearchInputValidationError(f"Drafts can be downloaded as {', '.join(DRAFT_FORMATS)}.")
    pseudo_version = {
        "title": manuscript.get("title") or "Untitled manuscript",
        "version_number": 0,
        "draft": True,
        "structured_content": build_structured_content(manuscript, sections, citations, artifacts),
        "source_snapshot": {"evidence_snapshot_digest": manuscript.get("evidence_snapshot_digest") or ""},
    }
    return render_export_bytes(manuscript, pseudo_version, fmt, manuscript.get("target_venue") or "")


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

        ext_map = EXTENSIONS
        mime_map = MIME_TYPES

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

        if fmt == "pdf":
            try:
                payload = render_export_bytes(ms, version, fmt, venue)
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
            payload = render_export_bytes(ms, version, fmt, venue)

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
