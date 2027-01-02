"""Research Evidence Aggregation Engine for Phase 9 Manuscript Generation.

Collects verified and unverified project evidence across Phases 0-8, preserving
exact source identifiers, version numbers, researcher vs execution provenance,
and failed/conflicting outcomes without fabricating missing stages.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from research_core.exceptions import AnalysisNotFoundError
from research_core.ownership import OwnershipContext, ResourceOwnershipRecord, authorize_resource_access
from research_core.services.manuscript.schemas import (
    EvidenceCoverageReport,
    EvidenceRecord,
    SectionCoverageItem,
)

SECTION_EVIDENCE_REQUIREMENTS: dict[str, tuple[str, list[str]]] = {
    "abstract": ("Abstract", ["research_gap", "hypothesis", "methodology"]),
    "introduction": ("Introduction", ["literature", "research_gap", "hypothesis"]),
    "related_work": ("Related Work", ["literature"]),
    "problem_statement": ("Problem Statement", ["research_gap"]),
    "research_objectives": ("Research Objectives", ["hypothesis"]),
    "contributions": ("Contributions", ["solution_design", "hypothesis"]),
    "methodology": ("Methodology", ["methodology", "model_architecture", "dataset"]),
    "experimental_setup": ("Experimental Setup", ["experiment", "dataset"]),
    "results": ("Results", ["evaluation"]),
    "statistical_analysis": ("Statistical Analysis", ["statistical"]),
    "ablation_study": ("Ablation Study", ["ablation"]),
    "robustness_analysis": ("Robustness Analysis", ["robustness"]),
    "discussion": ("Discussion", ["evaluation", "literature"]),
    "limitations": ("Limitations", ["research_gap", "evaluation"]),
    "conclusion": ("Conclusion", ["hypothesis", "evaluation"]),
    "references": ("References", ["literature"]),
    "appendices": ("Appendices", ["reproducibility"]),
}

ALL_EVIDENCE_CATEGORIES = (
    "literature",
    "research_gap",
    "hypothesis",
    "methodology",
    "dataset",
    "model_architecture",
    "implementation",
    "experiment",
    "evaluation",
    "statistical",
    "ablation",
    "robustness",
    "reproducibility",
)


def _digest_payload(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class EvidenceAggregatorService:
    """Aggregates Phase 0-8 artifacts for one project into typed, traceable EvidenceRecords."""

    def __init__(self, repository: Any) -> None:
        self._repo = repository

    def aggregate_project_evidence(
        self,
        *,
        owner_id: str,
        project_id: str,
        ownership_context: OwnershipContext | None = None,
    ) -> dict[str, Any]:
        raw = self._repo.collect_project_artifacts_for_evidence(owner_id, project_id)
        project = raw.get("project")
        if project is None:
            raise AnalysisNotFoundError(f"Project '{project_id}' not found for owner.")

        ctx = ownership_context or OwnershipContext(owner_id=owner_id, project_id=project["id"], scope="project")
        authorize_resource_access(
            ctx,
            ResourceOwnershipRecord(
                resource_type="research_project",
                resource_id=project["id"],
                owner_id=project["owner_id"],
                project_id=project["id"],
            ),
        )

        records: list[EvidenceRecord] = []

        # 1. Literature evidence
        for p in raw.get("papers") or []:
            missing_meta: list[str] = []
            if not p.get("authors"):
                missing_meta.append("authors")
            if not p.get("published_date"):
                missing_meta.append("year")
            if not p.get("source_name"):
                missing_meta.append("venue")
            if not p.get("doi"):
                missing_meta.append("doi")
            # A paper_title extracted from analysis alone does NOT make bibliographic metadata verified.
            has_bib_anchor = bool(p.get("authors") or p.get("doi") or p.get("source_url"))
            records.append(
                EvidenceRecord(
                    evidence_id=f"lit:{p['id']}",
                    evidence_type="literature",
                    source_entity_id=p["id"],
                    source_version=p.get("file_hash"),
                    source_location=f"research_project_papers/{p['id']}",
                    origin="literature_reported",
                    content_summary=p.get("title") or p.get("filename") or "Uploaded paper",
                    raw_value_reference=p,
                    provenance={
                        "external_id": p.get("external_id"),
                        "doi": p.get("doi"),
                        "source_url": p.get("source_url"),
                        "title_source": p.get("title_source"),
                        "missing_metadata": missing_meta,
                    },
                    verification_status="verified" if has_bib_anchor else "unverified",
                    timestamp=p.get("created_at"),
                )
            )

        # 2. Research gap verification & solution/report evidence
        for rep in raw.get("reports") or []:
            body = rep.get("report") or {}
            records.append(
                EvidenceRecord(
                    evidence_id=f"rep:{rep['id']}",
                    evidence_type="research_gap" if rep.get("analysis_type") == "gap_analysis" else "literature",
                    source_entity_id=rep["id"],
                    source_location=f"analysis_reports/{rep['id']}",
                    origin="derived_analysis",
                    content_summary=str(body.get("summary") or rep.get("analysis_type") or "Analysis report")[:400],
                    raw_value_reference=rep,
                    provenance={"analysis_type": rep.get("analysis_type")},
                    verification_status="unverified",
                    timestamp=rep.get("created_at"),
                )
            )

        for fg in raw.get("finalized_gaps") or []:
            records.append(
                EvidenceRecord(
                    evidence_id=f"fgap:{fg['id']}",
                    evidence_type="research_gap",
                    source_entity_id=fg["id"],
                    source_version=fg.get("gap_version_id"),
                    source_location=f"gap_finalized_snapshots/{fg['id']}",
                    origin="researcher_entered",
                    content_summary=f"Finalized Gap: {fg.get('title')} — {str(fg.get('description') or '')[:260]}",
                    raw_value_reference=fg,
                    provenance={
                        "research_gap_id": fg.get("research_gap_id"),
                        "content_checksum": fg.get("content_checksum"),
                        "approved_by": fg.get("approved_by"),
                    },
                    verification_status="verified",
                    timestamp=fg.get("approved_at"),
                )
            )

        raw_gvs = sorted(
            list(raw.get("gap_verifications") or []),
            key=lambda g: str(g.get("created_at") or ""),
            reverse=True,
        )
        latest_gv_by_gap: dict[str, str] = {}
        for gv in raw_gvs:
            gid = str(gv.get("gap_id") or gv.get("gap_title") or gv.get("id") or "")
            if gid and gid not in latest_gv_by_gap:
                latest_gv_by_gap[gid] = str(gv["id"])

        seen_gap_evidence_keys: set[str] = set()
        for gv in raw_gvs:
            gv_id = str(gv["id"])
            gid = str(gv.get("gap_id") or gv.get("gap_title") or gv_id)
            is_latest = latest_gv_by_gap.get(gid) == gv_id
            gv_status = str(gv.get("verification_status") or "inconclusive")
            gv_verdict = str(gv.get("novelty_verdict") or "inconclusive")
            sup_n = int(gv.get("supporting_count") or 0)
            con_n = int(gv.get("contradicting_count") or 0)
            pot_n = int(gv.get("potentially_solved_count") or 0)

            if con_n > 0:
                status = "conflicting"
            elif gv_status in {"verified", "verified_open"} and pot_n == 0:
                status = "verified"
            else:
                status = "inconclusive"

            gv_evidence = list(gv.get("evidence") or [])
            unique_sup = len({
                str(ge.get("source_title") or ge.get("source_identifier") or ge.get("id")).strip().lower()
                for ge in gv_evidence
                if (ge.get("stance") or ge.get("classification")) == "supporting"
            }) or sup_n
            unique_con = len({
                str(ge.get("source_title") or ge.get("source_identifier") or ge.get("id")).strip().lower()
                for ge in gv_evidence
                if (ge.get("stance") or ge.get("classification")) == "contradicting"
            }) or con_n
            unique_pot = len({
                str(ge.get("source_title") or ge.get("source_identifier") or ge.get("id")).strip().lower()
                for ge in gv_evidence
                if (ge.get("stance") or ge.get("classification")) == "potentially_solved"
            }) or pot_n

            report_label = "latest verification" if is_latest else "historical verification"
            records.append(
                EvidenceRecord(
                    evidence_id=f"gapv:{gv_id}",
                    evidence_type="research_gap",
                    source_entity_id=gv_id,
                    source_location=f"gap_verification_reports/{gv_id}",
                    origin="derived_analysis",
                    content_summary=(
                        f"{gv.get('gap_title')} ({report_label}, status: {gv_status}, verdict: {gv_verdict}; "
                        f"{unique_sup} supporting, {unique_con} contradicting, {unique_pot} potentially overlapping prior works)"
                    ),
                    raw_value_reference=gv,
                    provenance={
                        "gap_id": gv.get("gap_id"),
                        "is_latest_for_gap": is_latest,
                        "verification_status": gv_status,
                        "novelty_verdict": gv_verdict,
                        "supporting_count": unique_sup,
                        "contradicting_count": unique_con,
                        "potentially_solved_count": unique_pot,
                        "evidence": gv_evidence,
                    },
                    verification_status=status,
                    timestamp=gv.get("created_at"),
                )
            )
            for ge in gv_evidence:
                stance = str(ge.get("stance") or ge.get("classification") or "")
                norm_key = str(ge.get("source_title") or ge.get("source_identifier") or ge.get("id")).strip().lower()
                dedup_key = f"{gid}:{stance}:{norm_key}"
                is_dup = dedup_key in seen_gap_evidence_keys
                seen_gap_evidence_keys.add(dedup_key)

                if stance == "contradicting":
                    ev_ver_status = "conflicting"
                    overlap_type = "direct_contradiction"
                elif stance == "potentially_solved":
                    # Partial prior-work overlap is NOT equivalent to direct contradiction.
                    ev_ver_status = "inconclusive"
                    overlap_type = "prior_work_overlap"
                elif stance == "supporting":
                    ev_ver_status = "verified"
                    overlap_type = "supporting"
                else:
                    ev_ver_status = "unverified"
                    overlap_type = "related"

                records.append(
                    EvidenceRecord(
                        evidence_id=f"gapev:{ge['id']}",
                        evidence_type="research_gap",
                        source_entity_id=ge["id"],
                        source_location=f"gap_evidence/{ge['id']}",
                        origin="literature_reported",
                        content_summary=f"[{stance}] {ge.get('source_title')}: {ge.get('explanation')}",
                        raw_value_reference=ge,
                        provenance={
                            "verification_report_id": gv_id,
                            "gap_id": gv.get("gap_id"),
                            "stance": stance,
                            "overlap_type": overlap_type,
                            "is_latest_report": is_latest,
                            "is_duplicate_across_reports": is_dup,
                            "normalized_source_key": norm_key,
                        },
                        verification_status=ev_ver_status,
                        timestamp=gv.get("created_at"),
                    )
                )

        # 3. Hypothesis evidence (researcher-approved vs draft)
        for h in raw.get("hypotheses") or []:
            records.append(
                EvidenceRecord(
                    evidence_id=f"hyp:{h['id']}",
                    evidence_type="hypothesis",
                    source_entity_id=h["id"],
                    source_location=f"research_hypotheses/{h['id']}",
                    origin="researcher_entered",
                    content_summary=f"{h.get('title')}: {h.get('hypothesis_statement')}",
                    raw_value_reference=h,
                    provenance={"source_gap_id": h.get("source_gap_id"), "status": h.get("status")},
                    verification_status="verified" if h.get("status") == "approved" else "unverified",
                    timestamp=h.get("created_at"),
                )
            )

        # 4. Methodology & Solution designs
        for s in raw.get("solution_designs") or []:
            records.append(
                EvidenceRecord(
                    evidence_id=f"sol:{s['id']}",
                    evidence_type="methodology",
                    source_entity_id=s["id"],
                    source_location=f"solution_designs/{s['id']}",
                    origin="researcher_entered",
                    content_summary=f"Solution ({s.get('strategy')}): {s.get('title')} — {s.get('proposed_approach')}",
                    raw_value_reference=s,
                    provenance={"hypothesis_id": s.get("hypothesis_id"), "status": s.get("status")},
                    verification_status="verified" if s.get("status") == "approved" else "unverified",
                    timestamp=s.get("created_at"),
                )
            )
        for m in raw.get("methodologies") or []:
            records.append(
                EvidenceRecord(
                    evidence_id=f"meth:{m['id']}",
                    evidence_type="methodology",
                    source_entity_id=m["id"],
                    source_version=f"v{m.get('version', 1)}",
                    source_location=f"research_methodologies/{m['id']}",
                    origin="researcher_entered",
                    content_summary=f"Methodology v{m.get('version', 1)} ({m.get('title')}): {m.get('proposed_method')}",
                    raw_value_reference=m,
                    provenance={"solution_design_id": m.get("solution_design_id"), "status": m.get("status")},
                    verification_status="verified" if m.get("status") == "approved" else "unverified",
                    timestamp=m.get("created_at"),
                )
            )

        # 5. Datasets, versions, splits
        for d in raw.get("datasets") or []:
            records.append(
                EvidenceRecord(
                    evidence_id=f"ds:{d['id']}",
                    evidence_type="dataset",
                    source_entity_id=d["id"],
                    source_location=f"research_datasets/{d['id']}",
                    origin="researcher_entered",
                    content_summary=f"Dataset '{d.get('name')}' ({d.get('domain')}, {d.get('modality')})",
                    raw_value_reference=d,
                    provenance={"status": d.get("status")},
                    verification_status="verified" if d.get("status") in {"validated", "approved", "active"} else "unverified",
                    timestamp=d.get("created_at"),
                )
            )
        for dv in raw.get("dataset_versions") or []:
            records.append(
                EvidenceRecord(
                    evidence_id=f"dsv:{dv['id']}",
                    evidence_type="dataset",
                    source_entity_id=dv["id"],
                    source_version=f"v{dv.get('version_number')}",
                    source_location=f"dataset_versions/{dv['id']}",
                    origin="derived_analysis",
                    content_summary=f"DatasetVersion v{dv.get('version_number')} checksum={str(dv.get('checksum') or '')[:12]}",
                    raw_value_reference=dv,
                    provenance={"dataset_id": dv.get("dataset_id"), "checksum": dv.get("checksum")},
                    verification_status="verified" if dv.get("status") == "approved" else "unverified",
                    timestamp=dv.get("created_at"),
                )
            )
        for sp in raw.get("dataset_splits") or []:
            records.append(
                EvidenceRecord(
                    evidence_id=f"split:{sp['id']}",
                    evidence_type="dataset",
                    source_entity_id=sp["id"],
                    source_location=f"dataset_splits/{sp['id']}",
                    origin="derived_analysis",
                    content_summary=(
                        f"Split strategy={sp.get('split_strategy')} ratios={sp.get('ratios')} seed={sp.get('random_seed')}"
                    ),
                    raw_value_reference=sp,
                    provenance={"dataset_version_id": sp.get("dataset_version_id"), "is_approved": sp.get("is_approved")},
                    verification_status="verified" if sp.get("is_approved") else "unverified",
                    timestamp=sp.get("created_at"),
                )
            )

        # 6. Model Architectures
        for mav in raw.get("architecture_versions") or []:
            spec = mav.get("architecture_spec") or {}
            records.append(
                EvidenceRecord(
                    evidence_id=f"arch:{mav['id']}",
                    evidence_type="model_architecture",
                    source_entity_id=mav["id"],
                    source_version=f"v{mav.get('version_number')}",
                    source_location=f"model_architecture_versions/{mav['id']}",
                    origin="researcher_entered",
                    content_summary=(
                        f"Architecture v{mav.get('version_number')} strategy={mav.get('strategy')} framework={mav.get('framework')} "
                        f"components={len(spec.get('components') or [])}"
                    ),
                    raw_value_reference=mav,
                    provenance={"model_design_id": mav.get("model_design_id"), "review_status": mav.get("review_status")},
                    verification_status="verified" if mav.get("review_status") == "approved" else "unverified",
                    timestamp=mav.get("created_at"),
                )
            )

        # 7. Code generation provenance
        for cv in raw.get("code_versions") or []:
            records.append(
                EvidenceRecord(
                    evidence_id=f"code:{cv['id']}",
                    evidence_type="implementation",
                    source_entity_id=cv["id"],
                    source_version=f"v{cv.get('version_number')}",
                    source_location=f"code_generation_versions/{cv['id']}",
                    origin="derived_analysis",
                    content_summary=f"CodeVersion v{cv.get('version_number')} checksum={str(cv.get('manifest_checksum') or '')[:12]}",
                    raw_value_reference=cv,
                    provenance={"code_project_id": cv.get("code_project_id"), "review_status": cv.get("review_status")},
                    verification_status="verified" if cv.get("review_status") == "approved" else "unverified",
                    timestamp=cv.get("created_at"),
                )
            )

        # 8. Experiment configurations & runs (preserve failed runs honestly!)
        for env in raw.get("environments") or []:
            records.append(
                EvidenceRecord(
                    evidence_id=f"env:{env['id']}",
                    evidence_type="experiment",
                    source_entity_id=env["id"],
                    source_location=f"research_environments/{env['id']}",
                    origin="derived_analysis",
                    content_summary=(
                        f"Environment {env.get('environment_name')} ({env.get('operating_system')}, "
                        f"Python {env.get('python_version')}, {env.get('framework')} {env.get('framework_version') or ''}, {env.get('device_type')})"
                    ),
                    raw_value_reference=env,
                    provenance={"validation_status": env.get("validation_status")},
                    verification_status="verified" if env.get("validation_status") == "valid" else "unverified",
                    timestamp=env.get("created_at"),
                )
            )
        for ex in raw.get("experiments") or []:
            records.append(
                EvidenceRecord(
                    evidence_id=f"exp:{ex['id']}",
                    evidence_type="experiment",
                    source_entity_id=ex["id"],
                    source_location=f"research_experiments/{ex['id']}",
                    origin="researcher_entered",
                    content_summary=f"Experiment '{ex.get('name')}': {ex.get('research_objective') or ex.get('description')}",
                    raw_value_reference=ex,
                    provenance={"framework": ex.get("framework"), "status": ex.get("status")},
                    verification_status="verified" if ex.get("status") in {"completed", "active"} else "unverified",
                    timestamp=ex.get("created_at"),
                )
            )
        for run in raw.get("experiment_runs") or []:
            r_status = str(run.get("status") or "")
            ver_status = (
                "verified"
                if r_status == "succeeded"
                else ("failed" if r_status in {"failed", "cancelled", "timed_out"} else "unverified")
            )
            records.append(
                EvidenceRecord(
                    evidence_id=f"run:{run['id']}",
                    evidence_type="experiment",
                    source_entity_id=run["id"],
                    source_version=f"run-{run.get('run_number')}",
                    source_location=f"experiment_runs/{run['id']}",
                    origin="execution_generated",
                    content_summary=(
                        f"Run #{run.get('run_number')} status={r_status} seed={run.get('random_seed')} "
                        f"error={run.get('error_summary') or 'none'}"
                    ),
                    raw_value_reference=run,
                    provenance={"experiment_id": run.get("experiment_id"), "execution_job_id": run.get("execution_job_id")},
                    verification_status=ver_status,  # type: ignore[arg-type]
                    timestamp=run.get("created_at"),
                )
            )

        # 9. Evaluation results
        for ev in raw.get("evaluations") or []:
            metric_str = ", ".join(f"{m['metric_name']}={m['metric_value']}" for m in (ev.get("metrics") or [])[:6])
            records.append(
                EvidenceRecord(
                    evidence_id=f"eval:{ev['id']}",
                    evidence_type="evaluation",
                    source_entity_id=ev["id"],
                    source_version=ev.get("reproducibility_fingerprint") or None,
                    source_location=f"model_evaluations/{ev['id']}",
                    origin="execution_generated",
                    content_summary=(
                        f"Evaluation split={ev.get('split_name')} n={ev.get('sample_count')} "
                        f"final_test={ev.get('is_final_test_evaluation')}: {metric_str}"
                    ),
                    raw_value_reference=ev,
                    provenance={
                        "run_id": ev.get("run_id"),
                        "split_name": ev.get("split_name"),
                        "is_final_test_evaluation": ev.get("is_final_test_evaluation"),
                    },
                    verification_status="verified" if ev.get("verification_status") == "verified" else "unverified",
                    timestamp=ev.get("created_at"),
                )
            )

        # 10. Statistical analyses
        for st in raw.get("statistical_analyses") or []:
            records.append(
                EvidenceRecord(
                    evidence_id=f"stat:{st['id']}",
                    evidence_type="statistical",
                    source_entity_id=st["id"],
                    source_location=f"statistical_analysis_reports/{st['id']}",
                    origin="derived_analysis",
                    content_summary=(
                        f"Stat test {st.get('test_method')} on {st.get('metric_name')}: "
                        f"p={st.get('adjusted_p_value') or st.get('p_value')}, significant={st.get('statistically_significant')}, "
                        f"effect_size={st.get('effect_size')}"
                    ),
                    raw_value_reference=st,
                    provenance={
                        "candidate_evaluation_id": st.get("candidate_evaluation_id"),
                        "baseline_evaluation_id": st.get("baseline_evaluation_id"),
                    },
                    verification_status="verified",
                    timestamp=st.get("created_at"),
                )
            )

        # 11. Ablation studies
        for ab in raw.get("ablation_studies") or []:
            records.append(
                EvidenceRecord(
                    evidence_id=f"abl:{ab['id']}",
                    evidence_type="ablation",
                    source_entity_id=ab["id"],
                    source_location=f"ablation_studies/{ab['id']}",
                    origin="derived_analysis",
                    content_summary=f"Ablation '{ab.get('name')}' target={ab.get('target_metric')} variants={len(ab.get('variants') or [])}",
                    raw_value_reference=ab,
                    provenance={"experiment_id": ab.get("experiment_id"), "confounders_detected": ab.get("confounders_detected")},
                    verification_status="verified" if not ab.get("confounders_detected") else "conflicting",
                    timestamp=ab.get("created_at"),
                )
            )

        # 12. Robustness & error analyses
        for er in raw.get("error_reports") or []:
            records.append(
                EvidenceRecord(
                    evidence_id=f"err:{er['id']}",
                    evidence_type="evaluation",
                    source_entity_id=er["id"],
                    source_location=f"error_analysis_reports/{er['id']}",
                    origin="derived_analysis",
                    content_summary=f"Error analysis for evaluation {er.get('evaluation_id')}: {er.get('summary')}",
                    raw_value_reference=er,
                    provenance={"evaluation_id": er.get("evaluation_id")},
                    verification_status="verified",
                    timestamp=er.get("created_at"),
                )
            )
        for rb in raw.get("robustness_evaluations") or []:
            records.append(
                EvidenceRecord(
                    evidence_id=f"rob:{rb['id']}",
                    evidence_type="robustness",
                    source_entity_id=rb["id"],
                    source_location=f"robustness_evaluations/{rb['id']}",
                    origin="execution_generated",
                    content_summary=(
                        f"Robustness {rb.get('transformation_id')} (severity={rb.get('severity_level')}): "
                        f"{rb.get('degradation_summary')}"
                    ),
                    raw_value_reference=rb,
                    provenance={"baseline_evaluation_id": rb.get("baseline_evaluation_id")},
                    verification_status="verified",
                    timestamp=rb.get("created_at"),
                )
            )

        # 13. Reproducibility manifests
        for rp in raw.get("reproducibility_manifests") or []:
            records.append(
                EvidenceRecord(
                    evidence_id=f"repro:{rp['id']}",
                    evidence_type="reproducibility",
                    source_entity_id=rp["id"],
                    source_version=rp.get("fingerprint"),
                    source_location=f"experiment_reproducibility_manifests/{rp['id']}",
                    origin="derived_analysis",
                    content_summary=f"Reproducibility fingerprint={str(rp.get('fingerprint') or '')[:16]} reproducible={rp.get('is_reproducible')}",
                    raw_value_reference=rp,
                    provenance={"run_id": rp.get("run_id")},
                    verification_status="verified" if rp.get("is_reproducible") else "unverified",
                    timestamp=rp.get("created_at"),
                )
            )

        snapshot_digest = _digest_payload(
            [{"id": r.evidence_id, "v": r.source_version, "s": r.verification_status} for r in records]
        )

        by_cat: dict[str, list[EvidenceRecord]] = {}
        for rec in records:
            by_cat.setdefault(rec.evidence_type, []).append(rec)

        present = [cat for cat in ALL_EVIDENCE_CATEGORIES if by_cat.get(cat)]
        missing = [cat for cat in ALL_EVIDENCE_CATEGORIES if not by_cat.get(cat)]

        section_coverage: list[SectionCoverageItem] = []
        generatable: list[str] = []
        needing_input: list[str] = []

        for sec_type, (heading, req_cats) in SECTION_EVIDENCE_REQUIREMENTS.items():
            avail_ids: list[str] = []
            missing_cats: list[str] = []
            for rc in req_cats:
                mapped = "methodology" if rc == "solution_design" else rc
                cat_recs = by_cat.get(mapped) or []
                if cat_recs:
                    avail_ids.extend(r.evidence_id for r in cat_recs)
                else:
                    missing_cats.append(rc)

            if not missing_cats:
                readiness = "generatable"
                generatable.append(sec_type)
            elif avail_ids:
                readiness = "partial"
                generatable.append(sec_type)
                needing_input.append(sec_type)
            else:
                readiness = "missing_evidence"
                needing_input.append(sec_type)

            section_coverage.append(
                SectionCoverageItem(
                    section_type=sec_type,
                    heading=heading,
                    readiness=readiness,  # type: ignore[arg-type]
                    available_evidence_ids=sorted(set(avail_ids)),
                    missing_inputs=missing_cats,
                )
            )

        coverage = EvidenceCoverageReport(
            project_id=project_id,
            snapshot_digest=snapshot_digest,
            total_records=len(records),
            verified_records=sum(1 for r in records if r.verification_status == "verified"),
            unverified_records=sum(1 for r in records if r.verification_status == "unverified"),
            conflicting_records=sum(1 for r in records if r.verification_status == "conflicting"),
            failed_or_inconclusive_records=sum(
                1 for r in records if r.verification_status in {"failed", "inconclusive"}
            ),
            categories_present=present,
            categories_missing=missing,
            section_coverage=section_coverage,
            generatable_sections=generatable,
            sections_needing_input=needing_input,
        )

        return {
            "project": project,
            "records": [r.model_dump(mode="json") for r in records],
            "coverage": coverage.model_dump(mode="json"),
            "snapshot_digest": snapshot_digest,
            "raw": raw,
        }
