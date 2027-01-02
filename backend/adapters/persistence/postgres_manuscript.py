"""Owner-scoped PostgreSQL repository for Phase 9 Research Manuscripts, Evidence & Exports."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import asc, desc, inspect as sa_inspect, select, text

from adapters.persistence.postgres_evaluation import PostgresEvaluationRepository
from adapters.persistence.postgres_experiment_tracking import _maybe_uuid, _uuid
from database.models.analysis_report import AnalysisReport
from database.models.document import Document
from database.models.evaluation import (
    AblationStudy,
    ErrorAnalysisReport,
    EvaluationMetricResult,
    ModelEvaluation,
    RobustnessEvaluation,
    StatisticalAnalysisReport,
)
from database.models.experiment_tracking import (
    ExperimentConfigVersion,
    ExperimentReproducibilityManifest,
    ExperimentRun,
    ResearchExperiment,
)
from database.models.manuscript import (
    ManuscriptArtifact,
    ManuscriptCitation,
    ManuscriptClaim,
    ManuscriptExport,
    ManuscriptSection,
    ManuscriptVersion,
    ResearchManuscript,
)
from database.models.research_code_workspace import CodeGenerationVersion, ResearchCodeProject
from database.models.research_dataset import DatasetSplit, DatasetVersion, ResearchDataset
from database.models.research_environment import ResearchEnvironment
from database.models.research_lifecycle import (
    GapEvidence,
    GapVerificationReport,
    ResearchHypothesis,
    ResearchMethodology,
    SolutionDesign,
)
from database.models.research_model_design import ModelArchitectureVersion, ModelDesign
from database.models.research_workspace import (
    ResearchProject,
    ResearchProjectPaper,
    ResearchProjectReport,
)
from research_core.exceptions import ResearchInputValidationError


def canonical_checksum(payload: Any) -> str:
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(serialized).hexdigest()


def _manuscript_payload(row: ResearchManuscript) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "owner_id": row.owner_id,
        "project_id": str(row.project_id),
        "title": row.title,
        "abstract": row.abstract,
        "research_area": row.research_area,
        "manuscript_type": row.manuscript_type,
        "target_venue": row.target_venue,
        "citation_style": row.citation_style,
        "language": row.language,
        "status": row.status,
        "current_version_id": str(row.current_version_id) if row.current_version_id else None,
        "evidence_snapshot_digest": row.evidence_snapshot_digest,
        "evidence_snapshot": dict(row.evidence_snapshot or {}),
        "source_gap_id": row.source_gap_id,
        "source_snapshot_id": row.source_snapshot_id,
        "generation_state": dict(row.generation_state or {}),
        "created_by": row.created_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _section_payload(row: ManuscriptSection) -> dict[str, Any]:
    return {
        "section_id": str(row.id),
        "id": str(row.id),
        "owner_id": row.owner_id,
        "manuscript_id": str(row.manuscript_id),
        "section_type": row.section_type,
        "heading": row.heading,
        "sort_order": int(row.sort_order),
        "content": row.content,
        "status": row.status,
        "version": int(row.version),
        "ai_generated": bool(row.ai_generated),
        "pending_suggestion": row.pending_suggestion,
        "suggestion_metadata": dict(row.suggestion_metadata or {}),
        "evidence_references": list(row.evidence_references or []),
        "citation_references": list(row.citation_references or []),
        "reviewer_comments": list(row.reviewer_comments or []),
        "revision_history": list(row.revision_history or []),
        "generation_metadata": dict(row.generation_metadata or {}),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _version_payload(row: ManuscriptVersion) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "owner_id": row.owner_id,
        "manuscript_id": str(row.manuscript_id),
        "version_number": int(row.version_number),
        "title": row.title,
        "status_at_snapshot": row.status_at_snapshot,
        "structured_content": dict(row.structured_content or {}),
        "source_snapshot": dict(row.source_snapshot or {}),
        "generation_metadata": dict(row.generation_metadata or {}),
        "content_checksum": row.content_checksum,
        "change_summary": row.change_summary,
        "created_by": row.created_by,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _claim_payload(row: ManuscriptClaim) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "owner_id": row.owner_id,
        "manuscript_id": str(row.manuscript_id),
        "section_id": str(row.section_id),
        "claim_text": row.claim_text,
        "claim_type": row.claim_type,
        "evidence_references": list(row.evidence_references or []),
        "validation_status": row.validation_status,
        "confidence_or_support_level": row.confidence_or_support_level,
        "explanation": row.explanation,
        "issues": list(row.issues or []),
        "reviewer_status": row.reviewer_status,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _citation_payload(row: ManuscriptCitation) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "owner_id": row.owner_id,
        "manuscript_id": str(row.manuscript_id),
        "paper_id": row.paper_id,
        "citation_key": row.citation_key,
        "citation_style": row.citation_style,
        "bibliographic_metadata": dict(row.bibliographic_metadata or {}),
        "source_url": row.source_url,
        "doi": row.doi,
        "verification_status": row.verification_status,
        "formatted_reference": row.formatted_reference,
        "reference_number": row.reference_number,
        "missing_fields": list(row.missing_fields or []),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _artifact_payload(row: ManuscriptArtifact) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "owner_id": row.owner_id,
        "manuscript_id": str(row.manuscript_id),
        "artifact_kind": row.artifact_kind,
        "artifact_type": row.artifact_type,
        "title": row.title,
        "caption": row.caption,
        "illustrative": bool(row.illustrative),
        "source_artifact_ids": list(row.source_artifact_ids or []),
        "structured_payload": dict(row.structured_payload or {}),
        "rendered_markdown": row.rendered_markdown,
        "rendered_latex": row.rendered_latex,
        "storage_uri": row.storage_uri,
        "checksum": row.checksum,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _export_payload(row: ManuscriptExport) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "owner_id": row.owner_id,
        "manuscript_id": str(row.manuscript_id),
        "manuscript_version_id": str(row.manuscript_version_id),
        "export_format": row.export_format,
        "target_venue": row.target_venue,
        "storage_reference": row.storage_reference,
        "filename": row.filename,
        "size_bytes": int(row.size_bytes),
        "checksum": row.checksum,
        "export_status": row.export_status,
        "error_message": row.error_message,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


class PostgresManuscriptRepository(PostgresEvaluationRepository):
    """Stores manuscripts, versions, sections, claims, citations, figures/tables, and exports."""

    # ---- Cross-phase project artifact aggregation reads (all owner+project isolated) ----

    def collect_project_artifacts_for_evidence(self, owner_id: str, project_id: str) -> dict[str, Any]:
        resolved = self.resolve_project(owner_id, project_id)
        if resolved is None:
            return {"project": None}
        pid = _uuid(resolved["id"])
        with self._session_factory() as session:
            insp = sa_inspect(session.bind)
            project = session.scalar(
                select(ResearchProject).where(ResearchProject.owner_id == owner_id, ResearchProject.id == pid)
            )
            if project is None:
                return {"project": None}

            out: dict[str, Any] = {
                "project": {
                    "id": str(project.id),
                    "owner_id": project.owner_id,
                    "external_id": project.external_id,
                    "name": project.name,
                    "description": project.description,
                },
                "papers": [],
                "reports": [],
                "finalized_gaps": [],
                "gap_verifications": [],
                "hypotheses": [],
                "solution_designs": [],
                "methodologies": [],
                "datasets": [],
                "dataset_versions": [],
                "dataset_splits": [],
                "model_designs": [],
                "architecture_versions": [],
                "code_projects": [],
                "code_versions": [],
                "environments": [],
                "experiments": [],
                "experiment_configs": [],
                "experiment_runs": [],
                "evaluations": [],
                "statistical_analyses": [],
                "ablation_studies": [],
                "error_reports": [],
                "robustness_evaluations": [],
                "reproducibility_manifests": [],
            }

            if insp.has_table("research_project_papers"):
                papers = session.scalars(
                    select(ResearchProjectPaper)
                    .where(ResearchProjectPaper.project_id == pid)
                    .order_by(asc(ResearchProjectPaper.created_at))
                ).all()
                docs_by_ext: dict[str, Document] = {}
                docs_by_hash: dict[str, Document] = {}
                if papers and insp.has_table("documents"):
                    ext_ids = [p.external_id for p in papers if p.external_id]
                    if ext_ids:
                        for doc in session.scalars(select(Document).where(Document.external_id.in_(ext_ids))).all():
                            if doc.external_id:
                                docs_by_ext[doc.external_id] = doc
                    # A PDF taken from the library (e.g. picked in the research chat) is the same
                    # file: its SHA-256 finds the library record with the paper's real metadata.
                    hashes = [p.file_hash for p in papers if p.file_hash]
                    if hashes:
                        for doc in session.scalars(select(Document).where(Document.file_hash.in_(hashes))).all():
                            docs_by_hash[doc.file_hash] = doc
                analysis_titles: dict[str, str] = {}
                analysis_ids = [p.analysis_report_id for p in papers if p.analysis_report_id]
                if analysis_ids and insp.has_table("analysis_reports"):
                    for rep in session.scalars(select(AnalysisReport).where(AnalysisReport.id.in_(analysis_ids))).all():
                        body = rep.report or {}
                        an = body.get("analysis") if isinstance(body, dict) else None
                        if isinstance(an, dict):
                            ptitle = str(an.get("paper_title") or "").strip()
                            if ptitle:
                                analysis_titles[str(rep.id)] = ptitle
                for p in papers:
                    doc = docs_by_ext.get(p.external_id) or docs_by_hash.get(p.file_hash)
                    rep_id_str = str(p.analysis_report_id) if p.analysis_report_id else None
                    fallback_title = analysis_titles.get(rep_id_str) if rep_id_str else None
                    out["papers"].append(
                        {
                            "id": str(p.id),
                            "external_id": p.external_id,
                            "filename": p.filename,
                            "file_hash": p.file_hash,
                            "status": p.status,
                            "analysis_report_id": rep_id_str,
                            "title": (doc.title if doc and doc.title else None) or fallback_title,
                            "title_source": "document_metadata" if (doc and doc.title) else ("paper_analysis" if fallback_title else None),
                            "abstract": doc.abstract if doc else None,
                            "authors": list(doc.authors or []) if doc and doc.authors else [],
                            "published_date": doc.published_date.isoformat() if doc and doc.published_date else None,
                            "source_name": doc.source_name if doc else None,
                            "doi": doc.doi if doc else None,
                            "source_url": doc.source_url if doc else None,
                            "created_at": p.created_at.isoformat() if p.created_at else None,
                        }
                    )

            if insp.has_table("research_project_reports") and insp.has_table("analysis_reports"):
                links = session.scalars(
                    select(ResearchProjectReport).where(ResearchProjectReport.project_id == pid)
                ).all()
                report_ids = [lk.report_id for lk in links]
                if report_ids:
                    reports = session.scalars(select(AnalysisReport).where(AnalysisReport.id.in_(report_ids))).all()
                    for r in reports:
                        out["reports"].append(
                            {
                                "id": str(r.id),
                                "analysis_type": r.analysis_type,
                                "status": r.status,
                                "report": dict(r.report or {}),
                                "created_at": r.created_at.isoformat() if r.created_at else None,
                            }
                        )

            if insp.has_table("gap_finalized_snapshots"):
                from database.models.gap_investigation import GapFinalizedSnapshot

                snap_rows = session.scalars(
                    select(GapFinalizedSnapshot)
                    .where(
                        GapFinalizedSnapshot.owner_id == owner_id,
                        GapFinalizedSnapshot.project_id == pid,
                    )
                    .order_by(asc(GapFinalizedSnapshot.approved_at))
                ).all()
                for snap in snap_rows:
                    out["finalized_gaps"].append(
                        {
                            "id": str(snap.id),
                            "research_gap_id": str(snap.research_gap_id),
                            "gap_version_id": str(snap.gap_version_id),
                            "title": snap.title,
                            "description": snap.description,
                            "research_question": snap.research_question,
                            "primary_dimension": snap.primary_dimension,
                            "originating_papers": list(snap.originating_papers or []),
                            "supporting_evidence": list(snap.supporting_evidence or []),
                            "contradicting_evidence": list(snap.contradicting_evidence or []),
                            "verification_report_ids": list(snap.verification_report_ids or []),
                            "known_limitations": list(snap.known_limitations or []),
                            "unresolved_assumptions": list(snap.unresolved_assumptions or []),
                            "content_checksum": snap.content_checksum,
                            "approved_by": snap.approved_by,
                            "approved_at": snap.approved_at.isoformat() if snap.approved_at else None,
                        }
                    )

            if insp.has_table("gap_verification_reports"):
                gvs = session.scalars(
                    select(GapVerificationReport)
                    .where(GapVerificationReport.owner_id == owner_id, GapVerificationReport.project_id == pid)
                    .order_by(desc(GapVerificationReport.created_at))
                ).all()
                ev_by_report: dict[UUID, list[dict[str, Any]]] = {}
                if gvs and insp.has_table("gap_evidence"):
                    evs = session.scalars(
                        select(GapEvidence).where(GapEvidence.verification_report_id.in_([g.id for g in gvs]))
                    ).all()
                    for e in evs:
                        ev_by_report.setdefault(e.verification_report_id, []).append(
                            {
                                "id": str(e.id),
                                "source_title": e.source_title,
                                "source_identifier": e.source_identifier_or_url,
                                "evidence_type": e.evidence_type,
                                "stance": e.classification,
                                "explanation": e.explanation,
                                "confidence": e.confidence,
                                "limitations": e.limitations,
                                "publication_date": e.publication_date,
                            }
                        )
                for g in gvs:
                    out["gap_verifications"].append(
                        {
                            "id": str(g.id),
                            "gap_id": g.gap_id,
                            "gap_title": g.gap_title,
                            "gap_description": g.gap_description,
                            "verification_status": g.verification_status,
                            "novelty_verdict": g.novelty_verdict,
                            "summary": g.summary,
                            "supporting_count": int(g.supporting_count),
                            "contradicting_count": int(g.contradicting_count),
                            "potentially_solved_count": int(g.potentially_solved_count),
                            "evidence": ev_by_report.get(g.id, []),
                            "created_at": g.created_at.isoformat() if g.created_at else None,
                        }
                    )

            if insp.has_table("research_hypotheses"):
                hyps = session.scalars(
                    select(ResearchHypothesis)
                    .where(ResearchHypothesis.owner_id == owner_id, ResearchHypothesis.project_id == pid)
                    .order_by(asc(ResearchHypothesis.created_at))
                ).all()
                for h in hyps:
                    out["hypotheses"].append(
                        {
                            "id": str(h.id),
                            "source_gap_id": h.source_gap_id,
                            "title": h.title,
                            "problem_statement": h.problem_statement,
                            "hypothesis_statement": h.hypothesis_statement,
                            "expected_outcome": h.expected_outcome,
                            "measurable_variables": list(h.measurable_variables or []),
                            "assumptions": list(h.assumptions or []),
                            "validation_criteria": list(h.validation_criteria or []),
                            "status": h.status,
                            "created_at": h.created_at.isoformat() if h.created_at else None,
                        }
                    )

            if insp.has_table("solution_designs"):
                sols = session.scalars(
                    select(SolutionDesign)
                    .where(SolutionDesign.owner_id == owner_id, SolutionDesign.project_id == pid)
                    .order_by(asc(SolutionDesign.created_at))
                ).all()
                for s in sols:
                    out["solution_designs"].append(
                        {
                            "id": str(s.id),
                            "hypothesis_id": str(s.hypothesis_id),
                            "title": s.title,
                            "strategy": s.model_strategy,
                            "research_problem": s.research_problem,
                            "proposed_approach": s.proposed_approach,
                            "technical_reasoning": s.technical_reasoning,
                            "expected_advantages": list(s.expected_advantages or []),
                            "limitations": list(s.limitations or []),
                            "evaluation_metrics": list(s.evaluation_metrics or []),
                            "status": s.status,
                            "created_at": s.created_at.isoformat() if s.created_at else None,
                        }
                    )

            if insp.has_table("research_methodologies"):
                meths = session.scalars(
                    select(ResearchMethodology)
                    .where(ResearchMethodology.owner_id == owner_id, ResearchMethodology.project_id == pid)
                    .order_by(desc(ResearchMethodology.version))
                ).all()
                for m in meths:
                    out["methodologies"].append(
                        {
                            "id": str(m.id),
                            "solution_design_id": str(m.solution_design_id),
                            "version": int(m.version),
                            "title": m.title,
                            "architecture_description": m.architecture_description,
                            "data_preprocessing": m.data_preprocessing,
                            "dataset_split_strategy": m.dataset_split_strategy,
                            "baseline_methods": list(m.baseline_methods or []),
                            "proposed_method": m.proposed_method,
                            "training_strategy": m.training_strategy,
                            "hyperparameters": dict(m.hyperparameters or {}),
                            "evaluation_metrics": list(m.evaluation_metrics or []),
                            "reproducibility_requirements": list(m.reproducibility_requirements or []) if isinstance(m.reproducibility_requirements, list) else m.reproducibility_requirements,
                            "status": "approved",
                            "created_at": m.created_at.isoformat() if m.created_at else None,
                        }
                    )

            if insp.has_table("research_datasets"):
                dss = session.scalars(
                    select(ResearchDataset)
                    .where(ResearchDataset.owner_id == owner_id, ResearchDataset.project_id == pid)
                    .order_by(asc(ResearchDataset.created_at))
                ).all()
                for d in dss:
                    out["datasets"].append(
                        {
                            "id": str(d.id),
                            "name": d.name,
                            "domain": getattr(d, "domain_id", None) or getattr(d, "domain", "general"),
                            "modality": getattr(d, "format_name", None) or getattr(d, "modality", "unknown"),
                            "status": getattr(d, "status", "active"),
                            "created_at": d.created_at.isoformat() if d.created_at else None,
                        }
                    )
            if insp.has_table("dataset_versions"):
                dvs = session.scalars(
                    select(DatasetVersion)
                    .where(DatasetVersion.owner_id == owner_id, DatasetVersion.project_id == pid)
                    .order_by(asc(DatasetVersion.version_number))
                ).all()
                for dv in dvs:
                    manifest = dict(getattr(dv, "manifest", None) or {})
                    out["dataset_versions"].append(
                        {
                            "id": str(dv.id),
                            "dataset_id": str(dv.dataset_id),
                            "version_number": int(dv.version_number),
                            "checksum": getattr(dv, "sha256", "") or "",
                            "status": "approved" if getattr(dv, "is_locked", False) else "draft",
                            "schema_summary": dict(manifest.get("schema_summary") or manifest),
                            "created_at": dv.created_at.isoformat() if dv.created_at else None,
                        }
                    )
            if insp.has_table("dataset_splits"):
                splits = session.scalars(
                    select(DatasetSplit)
                    .where(DatasetSplit.owner_id == owner_id, DatasetSplit.project_id == pid)
                    .order_by(asc(DatasetSplit.created_at))
                ).all()
                for sp in splits:
                    out["dataset_splits"].append(
                        {
                            "id": str(sp.id),
                            "dataset_version_id": str(getattr(sp, "version_id", "")),
                            "split_strategy": getattr(sp, "strategy", ""),
                            "ratios": dict(getattr(sp, "split_ratios", None) or {}),
                            "random_seed": sp.random_seed,
                            "is_approved": str(getattr(sp, "status", "")) == "approved",
                            "split_assignments": dict(sp.split_assignments or {}),
                            "created_at": sp.created_at.isoformat() if sp.created_at else None,
                        }
                    )

            if insp.has_table("model_designs"):
                mds = session.scalars(
                    select(ModelDesign)
                    .where(ModelDesign.owner_id == owner_id, ModelDesign.project_id == pid)
                    .order_by(asc(ModelDesign.created_at))
                ).all()
                for md in mds:
                    out["model_designs"].append(
                        {
                            "id": str(md.id),
                            "name": getattr(md, "model_name", None) or getattr(md, "name", "Model"),
                            "strategy": md.strategy,
                            "framework": md.framework,
                            "review_status": md.review_status,
                            "current_version_id": None,
                            "created_at": md.created_at.isoformat() if md.created_at else None,
                        }
                    )
            if insp.has_table("model_architecture_versions"):
                mavs = session.scalars(
                    select(ModelArchitectureVersion)
                    .where(ModelArchitectureVersion.owner_id == owner_id, ModelArchitectureVersion.project_id == pid)
                    .order_by(asc(ModelArchitectureVersion.version_number))
                ).all()
                for mav in mavs:
                    out["architecture_versions"].append(
                        {
                            "id": str(mav.id),
                            "model_design_id": str(mav.model_design_id),
                            "version_number": int(mav.version_number),
                            "strategy": mav.strategy,
                            "framework": mav.framework,
                            "architecture_spec": dict(mav.architecture_spec or {}),
                            "validation_report": dict(getattr(mav, "validation_report", None) or {}),
                            "review_status": mav.review_status,
                            "created_at": mav.created_at.isoformat() if mav.created_at else None,
                        }
                    )

            if insp.has_table("research_code_projects"):
                cps = session.scalars(
                    select(ResearchCodeProject)
                    .where(ResearchCodeProject.owner_id == owner_id, ResearchCodeProject.project_id == pid)
                    .order_by(asc(ResearchCodeProject.created_at))
                ).all()
                for cp in cps:
                    out["code_projects"].append(
                        {
                            "id": str(cp.id),
                            "name": cp.name,
                            "framework": cp.framework,
                            "review_status": cp.review_status,
                            "current_version_number": getattr(cp, "current_version_number", 1),
                            "created_at": cp.created_at.isoformat() if cp.created_at else None,
                        }
                    )
            if insp.has_table("code_generation_versions"):
                cvs = session.scalars(
                    select(CodeGenerationVersion)
                    .where(CodeGenerationVersion.owner_id == owner_id, CodeGenerationVersion.project_id == pid)
                    .order_by(asc(CodeGenerationVersion.version_number))
                ).all()
                for cv in cvs:
                    manifest = dict(getattr(cv, "manifest", None) or {})
                    out["code_versions"].append(
                        {
                            "id": str(cv.id),
                            "code_project_id": str(cv.code_project_id),
                            "version_number": int(cv.version_number),
                            "manifest_checksum": manifest.get("manifest_sha256") or canonical_checksum(manifest),
                            "review_status": "approved" if getattr(cv, "is_approved", False) else getattr(cv, "status", "draft"),
                            "created_at": cv.created_at.isoformat() if cv.created_at else None,
                        }
                    )

            if insp.has_table("research_environments"):
                envs = session.scalars(
                    select(ResearchEnvironment).where(
                        ResearchEnvironment.owner_id == owner_id,
                        (ResearchEnvironment.project_id == pid) | (ResearchEnvironment.project_id.is_(None)),
                    )
                ).all()
                for env in envs:
                    out["environments"].append(
                        {
                            "id": str(env.id),
                            "environment_name": env.environment_name,
                            "operating_system": env.operating_system,
                            "python_version": env.python_version,
                            "framework": env.framework,
                            "framework_version": env.framework_version,
                            "compute_provider": env.compute_provider,
                            "device_type": env.device_type,
                            "validation_status": env.validation_status,
                            "is_active": bool(env.is_active),
                            "created_at": env.created_at.isoformat() if env.created_at else None,
                        }
                    )

            if insp.has_table("research_experiments"):
                exps = session.scalars(
                    select(ResearchExperiment)
                    .where(ResearchExperiment.owner_id == owner_id, ResearchExperiment.project_id == pid)
                    .order_by(asc(ResearchExperiment.created_at))
                ).all()
                for ex in exps:
                    out["experiments"].append(
                        {
                            "id": str(ex.id),
                            "name": ex.name,
                            "description": ex.description,
                            "research_objective": ex.research_objective,
                            "framework": ex.framework,
                            "status": ex.status,
                            "current_config_version_id": str(ex.current_config_version_id) if ex.current_config_version_id else None,
                            "created_at": ex.created_at.isoformat() if ex.created_at else None,
                        }
                    )
            if insp.has_table("experiment_config_versions") and out["experiments"]:
                exp_ids = [UUID(e["id"]) for e in out["experiments"]]
                cfgs = session.scalars(
                    select(ExperimentConfigVersion).where(
                        ExperimentConfigVersion.owner_id == owner_id,
                        ExperimentConfigVersion.experiment_id.in_(exp_ids),
                    )
                ).all()
                for cfg in cfgs:
                    cfg_json = dict(getattr(cfg, "configuration_json", None) or {})
                    out["experiment_configs"].append(
                        {
                            "id": str(cfg.id),
                            "experiment_id": str(cfg.experiment_id),
                            "version_number": int(cfg.version_number),
                            "config_sha256": canonical_checksum(cfg_json),
                            "config_json": cfg_json,
                            "created_at": cfg.created_at.isoformat() if cfg.created_at else None,
                        }
                    )
            if insp.has_table("experiment_runs"):
                runs = session.scalars(
                    select(ExperimentRun)
                    .where(ExperimentRun.owner_id == owner_id, ExperimentRun.project_id == pid)
                    .order_by(asc(ExperimentRun.created_at))
                ).all()
                for r in runs:
                    ex_cfg = dict(getattr(r, "execution_config", None) or {})
                    out["experiment_runs"].append(
                        {
                            "id": str(r.id),
                            "experiment_id": str(r.experiment_id),
                            "run_number": int(r.run_number),
                            "config_version_id": str(r.config_version_id),
                            "execution_job_id": str(r.execution_job_id) if r.execution_job_id else None,
                            "status": r.status,
                            "random_seed": getattr(r, "random_seed", None) or ex_cfg.get("random_seed"),
                            "error_summary": getattr(r, "error_summary", None) or getattr(r, "notes", ""),
                            "created_at": r.created_at.isoformat() if r.created_at else None,
                        }
                    )

            if insp.has_table("model_evaluations"):
                evals = session.scalars(
                    select(ModelEvaluation)
                    .where(ModelEvaluation.owner_id == owner_id, ModelEvaluation.project_id == pid)
                    .order_by(asc(ModelEvaluation.created_at))
                ).all()
                metrics_by_eval: dict[UUID, list[dict[str, Any]]] = {}
                if evals and insp.has_table("evaluation_metric_results"):
                    ms = session.scalars(
                        select(EvaluationMetricResult).where(
                            EvaluationMetricResult.evaluation_id.in_([ev.id for ev in evals])
                        )
                    ).all()
                    for m in ms:
                        metrics_by_eval.setdefault(m.evaluation_id, []).append(
                            {
                                "metric_name": m.metric_name,
                                "metric_value": float(m.metric_value),
                                "unit": m.unit,
                                "definition_version": m.definition_version,
                                "higher_is_better": bool(m.higher_is_better),
                                "sample_count": int(m.sample_count),
                                "details": dict(m.details or {}),
                            }
                        )
                for ev in evals:
                    out["evaluations"].append(
                        {
                            "id": str(ev.id),
                            "experiment_id": str(ev.experiment_id),
                            "run_id": str(ev.run_id),
                            "execution_job_id": str(ev.execution_job_id),
                            "split_name": ev.split_name,
                            "task_type": ev.task_type,
                            "domain_id": ev.domain_id,
                            "is_final_test_evaluation": bool(ev.is_final_test_evaluation),
                            "sample_count": int(ev.sample_count),
                            "verification_status": ev.verification_status,
                            "reproducibility_fingerprint": ev.reproducibility_fingerprint,
                            "evaluation_protocol": dict(ev.evaluation_protocol or {}),
                            "metrics": metrics_by_eval.get(ev.id, []),
                            "created_at": ev.created_at.isoformat() if ev.created_at else None,
                        }
                    )

            if insp.has_table("statistical_analysis_reports"):
                stats = session.scalars(
                    select(StatisticalAnalysisReport).where(
                        StatisticalAnalysisReport.owner_id == owner_id,
                        StatisticalAnalysisReport.project_id == pid,
                    )
                ).all()
                for st in stats:
                    out["statistical_analyses"].append(
                        {
                            "id": str(st.id),
                            "candidate_evaluation_id": str(st.candidate_evaluation_id),
                            "baseline_evaluation_id": str(st.baseline_evaluation_id),
                            "metric_name": st.metric_name,
                            "test_method": st.test_method,
                            "p_value": st.p_value,
                            "adjusted_p_value": st.adjusted_p_value,
                            "statistically_significant": bool(st.statistically_significant),
                            "confidence_interval": dict(st.confidence_interval or {}),
                            "effect_size": dict(st.effect_size or {}),
                            "assumptions": list(st.assumptions or []),
                            "limitations": list(st.limitations or []),
                            "created_at": st.created_at.isoformat() if st.created_at else None,
                        }
                    )

            if insp.has_table("ablation_studies"):
                abls = session.scalars(
                    select(AblationStudy).where(AblationStudy.owner_id == owner_id, AblationStudy.project_id == pid)
                ).all()
                for ab in abls:
                    full = self.get_ablation_study(owner_id, str(ab.id))
                    if full:
                        out["ablation_studies"].append(full)

            if insp.has_table("error_analysis_reports"):
                errs = session.scalars(
                    select(ErrorAnalysisReport).where(
                        ErrorAnalysisReport.owner_id == owner_id,
                        ErrorAnalysisReport.project_id == pid,
                    )
                ).all()
                for er in errs:
                    summary_payload = dict(er.summary_json or {})
                    out["error_reports"].append(
                        {
                            "id": str(er.id),
                            "evaluation_id": str(er.evaluation_id),
                            "group_by_field": er.group_by_field,
                            "summary": summary_payload,
                            "summary_json": summary_payload,
                            "group_breakdown": dict(summary_payload.get("group_breakdown") or {}),
                            "examples": list(er.examples or []),
                            "created_at": er.created_at.isoformat() if er.created_at else None,
                        }
                    )

            if insp.has_table("robustness_evaluations"):
                robs = session.scalars(
                    select(RobustnessEvaluation).where(
                        RobustnessEvaluation.owner_id == owner_id,
                        RobustnessEvaluation.project_id == pid,
                    )
                ).all()
                for rb in robs:
                    out["robustness_evaluations"].append(
                        {
                            "id": str(rb.id),
                            "run_id": str(rb.run_id),
                            "baseline_evaluation_id": str(rb.baseline_evaluation_id),
                            "transformation_id": rb.transformation_id,
                            "severity_level": float(rb.severity_level),
                            "baseline_metrics": dict(rb.baseline_metrics or {}),
                            "perturbed_metrics": dict(rb.perturbed_metrics or {}),
                            "degradation_summary": dict(rb.degradation_deltas or {}),
                            "degradation_deltas": dict(rb.degradation_deltas or {}),
                            "created_at": rb.created_at.isoformat() if rb.created_at else None,
                        }
                    )

            if insp.has_table("experiment_reproducibility_manifests"):
                reps = session.scalars(
                    select(ExperimentReproducibilityManifest).where(
                        ExperimentReproducibilityManifest.owner_id == owner_id,
                        ExperimentReproducibilityManifest.project_id == pid,
                    )
                ).all()
                for rp in reps:
                    missing = list(rp.missing_fields or [])
                    out["reproducibility_manifests"].append(
                        {
                            "id": str(rp.id),
                            "run_id": str(rp.run_id),
                            "fingerprint": rp.fingerprint_sha256,
                            "fingerprint_sha256": rp.fingerprint_sha256,
                            "is_reproducible": len(missing) == 0,
                            "dimensions": dict(rp.dimensions or {}),
                            "missing_fields": missing,
                            "limitations": list(rp.limitations or []),
                            "manifest_json": dict(rp.manifest_json or {}),
                            "created_at": rp.created_at.isoformat() if rp.created_at else None,
                        }
                    )

            return out

    # ---- Manuscript CRUD ----

    def create_manuscript(self, data: dict[str, Any]) -> dict[str, Any]:
        with self._session_factory() as session:
            with session.begin():
                row = ResearchManuscript(
                    owner_id=data["owner_id"],
                    project_id=_uuid(data["project_id"]),
                    title=data["title"],
                    abstract=data.get("abstract") or "",
                    research_area=data.get("research_area") or "general",
                    manuscript_type=data.get("manuscript_type") or "research_article",
                    target_venue=data.get("target_venue") or "",
                    citation_style=data.get("citation_style") or "IEEE",
                    language=data.get("language") or "en",
                    status=data.get("status") or "draft",
                    evidence_snapshot_digest=data.get("evidence_snapshot_digest") or "",
                    evidence_snapshot=dict(data.get("evidence_snapshot") or {}),
                    source_gap_id=data.get("source_gap_id"),
                    source_snapshot_id=data.get("source_snapshot_id"),
                    generation_state=dict(data.get("generation_state") or {}),
                    created_by=data.get("created_by") or data["owner_id"],
                )
                session.add(row)
                session.flush()
                return _manuscript_payload(row)

    def get_manuscript(self, owner_id: str, manuscript_id: str) -> dict[str, Any] | None:
        mid = _maybe_uuid(manuscript_id)
        if mid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(ResearchManuscript).where(ResearchManuscript.owner_id == owner_id, ResearchManuscript.id == mid)
            )
            return _manuscript_payload(row) if row else None

    def list_manuscripts(self, owner_id: str, project_id: str) -> list[dict[str, Any]]:
        resolved = self.resolve_project(owner_id, project_id)
        if resolved is None:
            return []
        pid = _uuid(resolved["id"])
        with self._session_factory() as session:
            rows = session.scalars(
                select(ResearchManuscript)
                .where(ResearchManuscript.owner_id == owner_id, ResearchManuscript.project_id == pid)
                .order_by(desc(ResearchManuscript.updated_at))
            ).all()
            return [_manuscript_payload(r) for r in rows]

    def list_manuscripts_for_gap(self, owner_id: str, gap_id: str) -> list[dict[str, Any]]:
        with self._session_factory() as session:
            rows = session.scalars(
                select(ResearchManuscript)
                .where(ResearchManuscript.owner_id == owner_id, ResearchManuscript.source_gap_id == str(gap_id))
                .order_by(desc(ResearchManuscript.updated_at))
            ).all()
            return [_manuscript_payload(r) for r in rows]

    def claim_generation_lease(
        self, owner_id: str, manuscript_id: str, *, lease_seconds: int
    ) -> dict[str, Any] | None:
        """Atomically take the step lease of a generation job.

        Returns the manuscript when the lease was taken, or None when another request holds
        an unexpired lease (so two tabs never run the same step twice).
        """
        mid = _maybe_uuid(manuscript_id)
        if mid is None:
            return None
        now = datetime.now(timezone.utc)
        with self._session_factory() as session:
            with session.begin():
                row = session.scalar(
                    select(ResearchManuscript)
                    .where(ResearchManuscript.owner_id == owner_id, ResearchManuscript.id == mid)
                    .with_for_update()
                )
                if row is None:
                    return None
                state = dict(row.generation_state or {})
                lease_until = state.get("lease_until")
                if lease_until:
                    try:
                        if datetime.fromisoformat(lease_until) > now:
                            return None
                    except ValueError:
                        pass
                state["lease_until"] = datetime.fromtimestamp(
                    now.timestamp() + lease_seconds, tz=timezone.utc
                ).isoformat()
                row.generation_state = state
                session.flush()
                return _manuscript_payload(row)

    def project_library_papers(self, owner_id: str, project_id: str) -> dict[str, Any]:
        """The project's papers that are also indexed library documents, oldest first.

        A project paper and a library document are the same paper when their PDFs have the same
        SHA-256 (papers picked in the research chat are handed over as the library's own file).
        Returns {"document_ids": [...], "unindexed": [filename, ...]}; unindexed papers were
        uploaded from elsewhere and have no searchable text in the library.
        """
        resolved = self.resolve_project(owner_id, str(project_id))
        pid = _maybe_uuid(resolved["id"]) if resolved else None
        if pid is None:
            return {"document_ids": [], "unindexed": []}
        with self._session_factory() as session:
            insp = sa_inspect(session.bind)
            if not (insp.has_table("research_project_papers") and insp.has_table("documents")):
                return {"document_ids": [], "unindexed": []}
            papers = session.scalars(
                select(ResearchProjectPaper)
                .where(ResearchProjectPaper.project_id == pid)
                .order_by(asc(ResearchProjectPaper.created_at))
            ).all()
            hashes = [p.file_hash for p in papers if p.file_hash]
            by_hash: dict[str, str] = {}
            if hashes:
                for doc_id, file_hash in session.execute(
                    select(Document.id, Document.file_hash).where(Document.file_hash.in_(hashes))
                ).all():
                    by_hash[file_hash] = str(doc_id)
            document_ids: list[str] = []
            unindexed: list[str] = []
            for paper in papers:
                doc_id = by_hash.get(paper.file_hash)
                if doc_id is None:
                    unindexed.append(paper.filename)
                elif doc_id not in document_ids:
                    document_ids.append(doc_id)
            return {"document_ids": document_ids, "unindexed": unindexed}

    def get_library_documents(self, document_ids: list[str]) -> dict[str, dict[str, Any]]:
        """Bibliographic metadata of indexed library papers (public library, not owner-scoped)."""
        ids = [u for u in (_maybe_uuid(d) for d in document_ids) if u is not None]
        if not ids:
            return {}
        with self._session_factory() as session:
            rows = session.scalars(select(Document).where(Document.id.in_(ids))).all()
            return {
                str(r.id): {
                    "id": str(r.id),
                    "title": r.title,
                    "authors": list(r.authors or []),
                    "published_date": r.published_date.isoformat() if r.published_date else None,
                    "source_name": r.source_name,
                    "doi": r.doi,
                    "source_url": r.source_url,
                    "external_id": r.external_id,
                    "abstract": r.abstract,
                }
                for r in rows
            }

    def update_manuscript(self, owner_id: str, manuscript_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        mid = _maybe_uuid(manuscript_id)
        if mid is None:
            return None
        with self._session_factory() as session:
            with session.begin():
                row = session.scalar(
                    select(ResearchManuscript).where(ResearchManuscript.owner_id == owner_id, ResearchManuscript.id == mid)
                )
                if row is None:
                    return None
                for key in (
                    "title",
                    "abstract",
                    "research_area",
                    "manuscript_type",
                    "target_venue",
                    "citation_style",
                    "language",
                    "status",
                    "evidence_snapshot_digest",
                    "evidence_snapshot",
                    "generation_state",
                ):
                    if key in updates and updates[key] is not None:
                        setattr(row, key, updates[key])
                if "current_version_id" in updates:
                    row.current_version_id = _maybe_uuid(updates["current_version_id"])
                row.updated_at = datetime.now(timezone.utc)
                session.flush()
                return _manuscript_payload(row)

    # ---- Sections & Outline ----

    def replace_outline_sections(
        self, owner_id: str, manuscript_id: str, sections_spec: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        mid = _uuid(manuscript_id)
        with self._session_factory() as session:
            with session.begin():
                existing = {
                    str(s.id): s
                    for s in session.scalars(
                        select(ManuscriptSection).where(
                            ManuscriptSection.owner_id == owner_id, ManuscriptSection.manuscript_id == mid
                        )
                    ).all()
                }
                kept_ids: set[str] = set()
                results: list[ManuscriptSection] = []
                for idx, spec in enumerate(sections_spec):
                    sid = str(spec.get("section_id") or spec.get("id") or "")
                    if sid and sid in existing:
                        row = existing[sid]
                        row.section_type = spec["section_type"]
                        row.heading = spec["heading"]
                        row.sort_order = idx
                        if "evidence_references" in spec:
                            row.evidence_references = list(spec["evidence_references"])
                        kept_ids.add(sid)
                        results.append(row)
                    else:
                        row = ManuscriptSection(
                            owner_id=owner_id,
                            manuscript_id=mid,
                            section_type=spec["section_type"],
                            heading=spec["heading"],
                            sort_order=idx,
                            content=spec.get("content") or "",
                            status=spec.get("status") or "pending",
                            version=1,
                            ai_generated=bool(spec.get("ai_generated", False)),
                            evidence_references=list(spec.get("evidence_references") or []),
                            citation_references=list(spec.get("citation_references") or []),
                            reviewer_comments=[],
                            revision_history=[],
                            generation_metadata=dict(spec.get("generation_metadata") or {}),
                        )
                        session.add(row)
                        session.flush()
                        kept_ids.add(str(row.id))
                        results.append(row)

                for sid, row in existing.items():
                    if sid not in kept_ids:
                        session.delete(row)
                session.flush()
                results.sort(key=lambda r: r.sort_order)
                return [_section_payload(r) for r in results]

    def list_sections(self, owner_id: str, manuscript_id: str) -> list[dict[str, Any]]:
        mid = _maybe_uuid(manuscript_id)
        if mid is None:
            return []
        with self._session_factory() as session:
            rows = session.scalars(
                select(ManuscriptSection)
                .where(ManuscriptSection.owner_id == owner_id, ManuscriptSection.manuscript_id == mid)
                .order_by(asc(ManuscriptSection.sort_order), asc(ManuscriptSection.created_at))
            ).all()
            return [_section_payload(r) for r in rows]

    def get_section(self, owner_id: str, manuscript_id: str, section_id: str) -> dict[str, Any] | None:
        mid = _maybe_uuid(manuscript_id)
        sid = _maybe_uuid(section_id)
        if mid is None or sid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(ManuscriptSection).where(
                    ManuscriptSection.owner_id == owner_id,
                    ManuscriptSection.manuscript_id == mid,
                    ManuscriptSection.id == sid,
                )
            )
            return _section_payload(row) if row else None

    def update_section(
        self, owner_id: str, manuscript_id: str, section_id: str, updates: dict[str, Any], *, actor: str = "researcher"
    ) -> dict[str, Any] | None:
        mid = _maybe_uuid(manuscript_id)
        sid = _maybe_uuid(section_id)
        if mid is None or sid is None:
            return None
        with self._session_factory() as session:
            with session.begin():
                row = session.scalar(
                    select(ManuscriptSection).where(
                        ManuscriptSection.owner_id == owner_id,
                        ManuscriptSection.manuscript_id == mid,
                        ManuscriptSection.id == sid,
                    )
                )
                if row is None:
                    return None

                if "content" in updates and updates["content"] is not None and updates["content"] != row.content:
                    hist = list(row.revision_history or [])
                    hist.append(
                        {
                            "version": int(row.version),
                            "content": row.content,
                            "status": row.status,
                            "ai_generated": bool(row.ai_generated),
                            "changed_by": actor,
                            "recorded_at": datetime.now(timezone.utc).isoformat(),
                        }
                    )
                    row.revision_history = hist[-25:]
                    row.version = int(row.version) + 1
                    row.content = updates["content"]

                for key in (
                    "heading",
                    "status",
                    "ai_generated",
                    "pending_suggestion",
                    "suggestion_metadata",
                    "evidence_references",
                    "citation_references",
                    "reviewer_comments",
                    "generation_metadata",
                    "sort_order",
                ):
                    if key in updates:
                        if key in {"pending_suggestion"}:
                            setattr(row, key, updates[key])
                        elif updates[key] is not None:
                            setattr(row, key, updates[key])

                row.updated_at = datetime.now(timezone.utc)
                session.flush()
                return _section_payload(row)

    # ---- Immutable Versions ----

    def create_manuscript_version(
        self,
        *,
        owner_id: str,
        manuscript_id: str,
        title: str,
        status_at_snapshot: str,
        structured_content: dict[str, Any],
        source_snapshot: dict[str, Any],
        generation_metadata: dict[str, Any],
        change_summary: str,
        created_by: str,
    ) -> dict[str, Any]:
        mid = _uuid(manuscript_id)
        with self._session_factory() as session:
            with session.begin():
                manuscript = session.scalar(
                    select(ResearchManuscript).where(
                        ResearchManuscript.owner_id == owner_id, ResearchManuscript.id == mid
                    )
                )
                if manuscript is None:
                    raise ResearchInputValidationError("Manuscript not found.")
                existing_versions = session.scalars(
                    select(ManuscriptVersion)
                    .where(ManuscriptVersion.manuscript_id == mid)
                    .order_by(desc(ManuscriptVersion.version_number))
                ).all()
                next_num = (existing_versions[0].version_number + 1) if existing_versions else 1
                checksum = canonical_checksum(
                    {
                        "title": title,
                        "structured_content": structured_content,
                        "source_snapshot": source_snapshot,
                    }
                )
                row = ManuscriptVersion(
                    owner_id=owner_id,
                    manuscript_id=mid,
                    version_number=next_num,
                    title=title,
                    status_at_snapshot=status_at_snapshot,
                    structured_content=structured_content,
                    source_snapshot=source_snapshot,
                    generation_metadata=generation_metadata,
                    content_checksum=checksum,
                    change_summary=change_summary,
                    created_by=created_by,
                )
                session.add(row)
                session.flush()
                manuscript.current_version_id = row.id
                manuscript.updated_at = datetime.now(timezone.utc)
                session.flush()
                return _version_payload(row)

    def list_manuscript_versions(self, owner_id: str, manuscript_id: str) -> list[dict[str, Any]]:
        mid = _maybe_uuid(manuscript_id)
        if mid is None:
            return []
        with self._session_factory() as session:
            rows = session.scalars(
                select(ManuscriptVersion)
                .where(ManuscriptVersion.owner_id == owner_id, ManuscriptVersion.manuscript_id == mid)
                .order_by(desc(ManuscriptVersion.version_number))
            ).all()
            return [_version_payload(r) for r in rows]

    def get_manuscript_version(self, owner_id: str, manuscript_id: str, version_id: str) -> dict[str, Any] | None:
        mid = _maybe_uuid(manuscript_id)
        vid = _maybe_uuid(version_id)
        if mid is None or vid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(ManuscriptVersion).where(
                    ManuscriptVersion.owner_id == owner_id,
                    ManuscriptVersion.manuscript_id == mid,
                    ManuscriptVersion.id == vid,
                )
            )
            return _version_payload(row) if row else None

    # ---- Claims ----

    def replace_manuscript_claims(
        self, owner_id: str, manuscript_id: str, claims: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        mid = _uuid(manuscript_id)
        with self._session_factory() as session:
            with session.begin():
                existing = session.scalars(
                    select(ManuscriptClaim).where(
                        ManuscriptClaim.owner_id == owner_id, ManuscriptClaim.manuscript_id == mid
                    )
                ).all()
                for row in existing:
                    session.delete(row)
                session.flush()
                created: list[ManuscriptClaim] = []
                for c in claims:
                    row = ManuscriptClaim(
                        owner_id=owner_id,
                        manuscript_id=mid,
                        section_id=_uuid(c["section_id"]),
                        claim_text=c["claim_text"],
                        claim_type=c["claim_type"],
                        evidence_references=list(c.get("evidence_references") or []),
                        validation_status=c.get("validation_status") or "pending_validation",
                        confidence_or_support_level=c.get("confidence_or_support_level") or "unverified",
                        explanation=c.get("explanation") or "",
                        issues=list(c.get("issues") or []),
                        reviewer_status=c.get("reviewer_status") or "pending",
                    )
                    session.add(row)
                    created.append(row)
                session.flush()
                return [_claim_payload(r) for r in created]

    def list_manuscript_claims(self, owner_id: str, manuscript_id: str) -> list[dict[str, Any]]:
        mid = _maybe_uuid(manuscript_id)
        if mid is None:
            return []
        with self._session_factory() as session:
            rows = session.scalars(
                select(ManuscriptClaim)
                .where(ManuscriptClaim.owner_id == owner_id, ManuscriptClaim.manuscript_id == mid)
                .order_by(asc(ManuscriptClaim.created_at))
            ).all()
            return [_claim_payload(r) for r in rows]

    # ---- Citations ----

    def upsert_citations(
        self, owner_id: str, manuscript_id: str, citations: list[dict[str, Any]], *, replace_all: bool = False
    ) -> list[dict[str, Any]]:
        mid = _uuid(manuscript_id)
        with self._session_factory() as session:
            with session.begin():
                existing_rows = session.scalars(
                    select(ManuscriptCitation).where(
                        ManuscriptCitation.owner_id == owner_id, ManuscriptCitation.manuscript_id == mid
                    )
                ).all()
                if replace_all:
                    for row in existing_rows:
                        session.delete(row)
                    session.flush()
                    existing_by_key: dict[str, ManuscriptCitation] = {}
                else:
                    existing_by_key = {r.citation_key: r for r in existing_rows}

                for item in citations:
                    key = item["citation_key"]
                    row = existing_by_key.get(key)
                    if row is None:
                        row = ManuscriptCitation(
                            owner_id=owner_id,
                            manuscript_id=mid,
                            paper_id=item.get("paper_id"),
                            citation_key=key,
                            citation_style=item.get("citation_style") or "IEEE",
                            bibliographic_metadata=dict(item.get("bibliographic_metadata") or {}),
                            source_url=item.get("source_url"),
                            doi=item.get("doi"),
                            verification_status=item.get("verification_status") or "metadata_exists",
                            formatted_reference=item.get("formatted_reference") or "",
                            reference_number=item.get("reference_number"),
                            missing_fields=list(item.get("missing_fields") or []),
                        )
                        session.add(row)
                    else:
                        for attr in (
                            "paper_id",
                            "citation_style",
                            "bibliographic_metadata",
                            "source_url",
                            "doi",
                            "verification_status",
                            "formatted_reference",
                            "reference_number",
                            "missing_fields",
                        ):
                            if attr in item:
                                setattr(row, attr, item[attr])
                session.flush()
                final_rows = session.scalars(
                    select(ManuscriptCitation)
                    .where(ManuscriptCitation.owner_id == owner_id, ManuscriptCitation.manuscript_id == mid)
                    .order_by(asc(ManuscriptCitation.reference_number), asc(ManuscriptCitation.citation_key))
                ).all()
                return [_citation_payload(r) for r in final_rows]

    def get_citation(self, owner_id: str, manuscript_id: str, citation_id: str) -> dict[str, Any] | None:
        mid = _maybe_uuid(manuscript_id)
        cid = _maybe_uuid(citation_id)
        if mid is None or cid is None:
            return None
        with self._session_factory() as session:
            row = session.scalar(
                select(ManuscriptCitation).where(
                    ManuscriptCitation.owner_id == owner_id,
                    ManuscriptCitation.manuscript_id == mid,
                    ManuscriptCitation.id == cid,
                )
            )
            return _citation_payload(row) if row else None

    def update_citation(
        self, owner_id: str, manuscript_id: str, citation_id: str, updates: dict[str, Any]
    ) -> dict[str, Any] | None:
        mid = _maybe_uuid(manuscript_id)
        cid = _maybe_uuid(citation_id)
        if mid is None or cid is None:
            return None
        with self._session_factory() as session:
            with session.begin():
                row = session.scalar(
                    select(ManuscriptCitation).where(
                        ManuscriptCitation.owner_id == owner_id,
                        ManuscriptCitation.manuscript_id == mid,
                        ManuscriptCitation.id == cid,
                    )
                )
                if row is None:
                    return None
                for attr in (
                    "bibliographic_metadata",
                    "source_url",
                    "doi",
                    "verification_status",
                    "formatted_reference",
                    "missing_fields",
                ):
                    if attr in updates:
                        setattr(row, attr, updates[attr])
                session.flush()
                return _citation_payload(row)

    def list_citations(self, owner_id: str, manuscript_id: str) -> list[dict[str, Any]]:
        mid = _maybe_uuid(manuscript_id)
        if mid is None:
            return []
        with self._session_factory() as session:
            rows = session.scalars(
                select(ManuscriptCitation)
                .where(ManuscriptCitation.owner_id == owner_id, ManuscriptCitation.manuscript_id == mid)
                .order_by(asc(ManuscriptCitation.reference_number), asc(ManuscriptCitation.citation_key))
            ).all()
            return [_citation_payload(r) for r in rows]

    # ---- Figures & Tables ----

    def create_manuscript_artifact(self, data: dict[str, Any]) -> dict[str, Any]:
        checksum = data.get("checksum") or ""
        mid = _uuid(data["manuscript_id"])
        with self._session_factory() as session:
            with session.begin():
                if checksum:
                    if session.bind is not None and session.bind.dialect.name == "postgresql":
                        lock_key = f"ms_art:{data['manuscript_id']}:{data['artifact_kind']}:{data['artifact_type']}:{checksum}"
                        session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": lock_key})
                    existing = session.scalar(
                        select(ManuscriptArtifact)
                        .where(
                            ManuscriptArtifact.owner_id == data["owner_id"],
                            ManuscriptArtifact.manuscript_id == mid,
                            ManuscriptArtifact.artifact_kind == data["artifact_kind"],
                            ManuscriptArtifact.artifact_type == data["artifact_type"],
                            ManuscriptArtifact.checksum == checksum,
                        )
                        .order_by(asc(ManuscriptArtifact.created_at))
                    )
                    if existing is not None:
                        return _artifact_payload(existing)
                row = ManuscriptArtifact(
                    owner_id=data["owner_id"],
                    manuscript_id=mid,
                    artifact_kind=data["artifact_kind"],
                    artifact_type=data["artifact_type"],
                    title=data["title"],
                    caption=data.get("caption") or "",
                    illustrative=bool(data.get("illustrative", False)),
                    source_artifact_ids=list(data.get("source_artifact_ids") or []),
                    structured_payload=dict(data.get("structured_payload") or {}),
                    rendered_markdown=data.get("rendered_markdown") or "",
                    rendered_latex=data.get("rendered_latex") or "",
                    storage_uri=data.get("storage_uri") or "",
                    checksum=checksum,
                )
                session.add(row)
                session.flush()
                return _artifact_payload(row)

    def list_manuscript_artifacts(
        self, owner_id: str, manuscript_id: str, *, artifact_kind: str | None = None
    ) -> list[dict[str, Any]]:
        mid = _maybe_uuid(manuscript_id)
        if mid is None:
            return []
        with self._session_factory() as session:
            stmt = select(ManuscriptArtifact).where(
                ManuscriptArtifact.owner_id == owner_id, ManuscriptArtifact.manuscript_id == mid
            )
            if artifact_kind:
                stmt = stmt.where(ManuscriptArtifact.artifact_kind == artifact_kind)
            rows = session.scalars(stmt.order_by(asc(ManuscriptArtifact.created_at))).all()
            return [_artifact_payload(r) for r in rows]

    # ---- Exports ----

    def create_manuscript_export(self, data: dict[str, Any]) -> dict[str, Any]:
        mid = _uuid(data["manuscript_id"])
        vid = _uuid(data["manuscript_version_id"])
        venue = (data.get("target_venue") or "").strip()
        exp_status = data.get("export_status") or "completed"
        with self._session_factory() as session:
            with session.begin():
                if exp_status == "completed":
                    if session.bind is not None and session.bind.dialect.name == "postgresql":
                        lock_key = f"ms_exp:{data['manuscript_id']}:{data['manuscript_version_id']}:{data['export_format']}:{venue}"
                        session.execute(text("SELECT pg_advisory_xact_lock(hashtext(:k))"), {"k": lock_key})
                    existing = session.scalar(
                        select(ManuscriptExport)
                        .where(
                            ManuscriptExport.owner_id == data["owner_id"],
                            ManuscriptExport.manuscript_id == mid,
                            ManuscriptExport.manuscript_version_id == vid,
                            ManuscriptExport.export_format == data["export_format"],
                            ManuscriptExport.target_venue == venue,
                            ManuscriptExport.export_status == "completed",
                        )
                        .order_by(asc(ManuscriptExport.created_at))
                    )
                    if existing is not None:
                        return _export_payload(existing)
                row = ManuscriptExport(
                    owner_id=data["owner_id"],
                    manuscript_id=mid,
                    manuscript_version_id=vid,
                    export_format=data["export_format"],
                    target_venue=venue,
                    storage_reference=data.get("storage_reference") or "",
                    filename=data.get("filename") or "",
                    size_bytes=int(data.get("size_bytes") or 0),
                    checksum=data.get("checksum") or "",
                    export_status=exp_status,
                    error_message=data.get("error_message") or "",
                )
                session.add(row)
                session.flush()
                return _export_payload(row)

    def list_manuscript_exports(self, owner_id: str, manuscript_id: str) -> list[dict[str, Any]]:
        mid = _maybe_uuid(manuscript_id)
        if mid is None:
            return []
        with self._session_factory() as session:
            rows = session.scalars(
                select(ManuscriptExport)
                .where(ManuscriptExport.owner_id == owner_id, ManuscriptExport.manuscript_id == mid)
                .order_by(desc(ManuscriptExport.created_at))
            ).all()
            return [_export_payload(r) for r in rows]
