"""Hierarchical multi-paper gap discovery & cross-paper synthesis over saved PaperAnalysis reports."""

from __future__ import annotations

import json
import logging
from typing import Any

from pydantic import ValidationError

from adapters.persistence.postgres_research import PostgresResearchRepository
from research_core.exceptions import (
    InsufficientAnalysisInputError,
    ResearchInputValidationError,
)
from research_core.providers.llm.model_router import RoleBasedModelRouter
from research_core.schemas.common import FlexibleOutput
from research_core.schemas.comparison import CrossPaperGapReport, ResearchGapResult
from research_core.schemas.paper_analysis import PaperAnalysisData
from research_core.schemas.research_gap import ResearchGapConfig
from research_core.services.comparison import ComparisonService
from research_core.services.gap_analysis import GapAnalysisService
from research_core.services.paper_batch.batch_service import PaperBatchService
from research_core.services.paper_batch.context_budget import ContextBudgetManager, estimate_tokens
from research_core.utils.json_parser import parse_json_response

logger = logging.getLogger(__name__)


def semantic_method_groups(
    analyses: list[dict[str, Any]],
    *,
    max_group_tokens: int = 16000,
) -> list[dict[str, Any]]:
    """Group papers semantically by research objective / methodology / model / dataset (never arbitrary slicing)."""
    buckets: dict[str, list[dict[str, Any]]] = {}
    for idx, entry in enumerate(analyses):
        analysis = entry.get("analysis") or {}
        methods = analysis.get("methodology") or []
        algos = analysis.get("algorithms") or []
        datasets = analysis.get("datasets") or []
        key_tokens = []
        for src in (algos[:1], methods[:1], datasets[:1]):
            if src:
                val = src[0]
                label = val.get("name") if isinstance(val, dict) else str(val)
                clean = " ".join(label.lower().split()[:3])
                if clean:
                    key_tokens.append(clean)
        group_key = " | ".join(key_tokens) if key_tokens else f"topic_cluster_{idx % 4}"
        buckets.setdefault(group_key, []).append(entry)

    # Merge very small singleton buckets up to max_group_tokens cleanly while keeping related papers together.
    groups: list[dict[str, Any]] = []
    cur_label_parts: list[str] = []
    cur_entries: list[dict[str, Any]] = []
    cur_tokens = 0

    for label, entries in buckets.items():
        tok = estimate_tokens(json.dumps(entries, default=str))
        if cur_entries and (cur_tokens + tok > max_group_tokens):
            groups.append({"label": "; ".join(cur_label_parts[:3]), "papers": cur_entries, "estimated_tokens": cur_tokens})
            cur_label_parts = []
            cur_entries = []
            cur_tokens = 0
        if tok > max_group_tokens and len(entries) > 1:
            mid = len(entries) // 2
            groups.append({"label": f"{label} (part 1)", "papers": entries[:mid], "estimated_tokens": tok // 2})
            groups.append({"label": f"{label} (part 2)", "papers": entries[mid:], "estimated_tokens": tok // 2})
            continue
        cur_label_parts.append(label)
        cur_entries.extend(entries)
        cur_tokens += tok

    if cur_entries:
        groups.append({"label": "; ".join(cur_label_parts[:3]), "papers": cur_entries, "estimated_tokens": cur_tokens})

    return groups


class HierarchicalSynthesisService:
    """Consumes saved AnalysisReports, handles missing papers, and performs token-aware hierarchical synthesis."""

    def __init__(
        self,
        *,
        research_repo: PostgresResearchRepository | None = None,
        batch_service: PaperBatchService | None = None,
        model_router: RoleBasedModelRouter | None = None,
    ) -> None:
        self.research_repo = research_repo or PostgresResearchRepository()
        self.batch_service = batch_service or PaperBatchService(research_repo=self.research_repo, model_router=model_router)
        self.router = model_router or RoleBasedModelRouter()
        self.budget = ContextBudgetManager()

    def resolve_paper_analyses(
        self,
        *,
        owner_id: str,
        analysis_ids: list[str] | None = None,
        papers: list[dict[str, Any]] | None = None,
        project_id: str | None = None,
        allow_partial: bool = False,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Load saved PaperAnalysis reports cleanly; analyze missing PDFs if supplied."""
        loaded: list[dict[str, Any]] = []
        failed_papers: list[dict[str, Any]] = []
        batch_info: dict[str, Any] | None = None

        for aid in analysis_ids or []:
            rep = self.research_repo.get_paper_analysis(aid)
            if rep is not None:
                loaded.append(rep)
            else:
                failed_papers.append({"analysis_id": aid, "reason": "missing_paper_analysis"})

        if papers:
            batch = self.batch_service.submit_and_run_batch(
                owner_id=owner_id,
                papers=papers,
                project_id=project_id,
                background=False,
            )
            batch_info = batch
            for it in batch.get("items") or []:
                if it.get("analysis_report_id"):
                    rep = self.research_repo.get_paper_analysis(it["analysis_report_id"])
                    if rep is not None:
                        loaded.append(rep)
                    else:
                        failed_papers.append({"filename": it["filename"], "reason": "saved_report_unreadable"})
                else:
                    failed_papers.append(
                        {
                            "filename": it["filename"],
                            "status": it.get("status"),
                            "reason": it.get("error_message") or it.get("error_category") or "analysis_failed",
                        }
                    )

        if failed_papers and not allow_partial:
            raise ResearchInputValidationError(
                f"{len(failed_papers)} paper(s) failed or lacked compatible analyses; set allow_partial=true to synthesize over completed subset."
            )

        # Deduplicate by canonical analysis_id
        deduped: list[dict[str, Any]] = []
        seen: set[str] = set()
        for entry in loaded:
            aid = str((entry.get("metadata") or {}).get("analysis_id") or "")
            if aid and aid in seen:
                continue
            if aid:
                seen.add(aid)
            deduped.append(entry)

        meta = {
            "resolved_count": len(deduped),
            "failed_papers": failed_papers,
            "partial_set": bool(failed_papers),
            "batch": batch_info,
        }
        return deduped, meta

    def synthesize_gaps(
        self,
        *,
        owner_id: str,
        analyses: list[dict[str, Any]],
        configuration: dict[str, Any] | ResearchGapConfig | None = None,
        allow_partial: bool = False,
        resolution_meta: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not analyses:
            raise InsufficientAnalysisInputError("At least one saved paper analysis is required for gap discovery.")

        cfg_model = (
            configuration
            if isinstance(configuration, ResearchGapConfig)
            else ResearchGapConfig.model_validate(configuration or {})
        )
        sel = self.router.select(
            role="gap_researcher",
            task_complexity="high" if len(analyses) >= 5 else "standard",
            requires_structured_output=True,
            output_reserve_tokens=4096,
        )
        serialized_all = json.dumps(analyses, ensure_ascii=False, default=str)
        check = self.budget.check(
            provider=sel.provider_name,
            model=sel.model,
            context_text=serialized_all,
            output_reserve_tokens=4096,
        )

        # Direct delegation to existing GapAnalysisService when within hosted budget
        if check.fits and len(analyses) <= 5:
            gap_svc = GapAnalysisService(sel.provider, self.research_repo)
            result: ResearchGapResult = gap_svc.analyze(analyses, cfg_model)
            return {
                "synthesis_mode": "direct_saved_analyses",
                "gap_report": result.model_dump(mode="json"),
                "resolution": resolution_meta or {},
                "provider_provenance": {"provider": sel.provider_name, "model": sel.model},
            }

        # Hierarchical semantic group synthesis -> cross-group synthesis -> canonical persistence
        groups = semantic_method_groups(
            analyses,
            max_group_tokens=max(4000, min(14000, check.usable_limit // 2)),
        )
        group_summaries: list[dict[str, Any]] = []
        for idx, grp in enumerate(groups, start=1):
            compact_papers = [
                {
                    "analysis_id": (p.get("metadata") or {}).get("analysis_id"),
                    "document_name": p.get("document_name"),
                    "paper_title": (p.get("analysis") or {}).get("paper_title"),
                    "problem_statement": (p.get("analysis") or {}).get("problem_statement"),
                    "methodology": (p.get("analysis") or {}).get("methodology"),
                    "datasets": (p.get("analysis") or {}).get("datasets"),
                    "evaluation_metrics": (p.get("analysis") or {}).get("evaluation_metrics"),
                    "major_findings": (p.get("analysis") or {}).get("major_findings"),
                    "limitations": (p.get("analysis") or {}).get("limitations"),
                    "unanswered_questions": (p.get("analysis") or {}).get("unanswered_questions"),
                    "supporting_evidence": (p.get("analysis") or {}).get("supporting_evidence"),
                }
                for p in grp["papers"]
            ]
            grp_prompt = (
                f"GROUP {idx} ({grp['label']}) SYNTHESIS.\n"
                "Extract candidate methodological/empirical gaps, contradictions across papers, author-stated limitations vs inferred gaps, "
                "and exact source `analysis_id` + `document_name` provenance. Never invent claims or metrics.\n"
                "Return JSON: {\"group_label\": str, \"shared_methods\": [...], \"contradictions\": [...], \"candidate_gaps\": [{\"title\": str, \"supporting_analysis_ids\": [...], \"contradicting_analysis_ids\": [...], \"evidence\": [...], \"author_stated_limitations\": [...], \"inferred_limitations\": [...]}]}.\n\n"
                f"PAPERS:\n{self.budget.ensure_fits_or_trim(json.dumps(compact_papers, ensure_ascii=False, default=str), provider=sel.provider_name, model=sel.model, output_reserve_tokens=2048)}"
            )
            resp, used_sel = self.router.generate_with_fallback(
                grp_prompt,
                role="gap_researcher",
                task_complexity="standard",
                requires_structured_output=True,
                estimated_input_tokens=estimate_tokens(grp_prompt),
                output_reserve_tokens=2048,
                response_mime_type="application/json",
            )
            try:
                parsed_grp = parse_json_response(resp.text)
            except Exception:
                parsed_grp = {"group_label": grp["label"], "raw_summary": resp.text[:1500]}
            parsed_grp["source_analysis_ids"] = [c["analysis_id"] for c in compact_papers if c.get("analysis_id")]
            group_summaries.append(parsed_grp)

        # Cross-group synthesis & canonical validation via CrossPaperGapReport schema
        gap_svc = GapAnalysisService(sel.provider, self.research_repo)
        base_prompt = gap_svc._structured_prompt(gap_svc._prompt(cfg_model, single_paper=False), CrossPaperGapReport)
        final_prompt = (
            f"{base_prompt}\n\n"
            f"HIERARCHICAL GROUP SYNTHESES ({len(groups)} semantic groups spanning {len(analyses)} papers):\n"
            "Synthesize across groups: eliminate candidate gaps already solved in another group, preserve contradictions, "
            "and distinguish author-stated vs inferred limitations.\n"
            + self.budget.ensure_fits_or_trim(
                json.dumps(group_summaries, ensure_ascii=False, default=str),
                provider=sel.provider_name,
                model=sel.model,
                system_prompt=base_prompt,
                output_reserve_tokens=4096,
            )
        )
        final_resp, final_sel = self.router.generate_with_fallback(
            final_prompt,
            role="gap_researcher",
            task_complexity="high",
            requires_structured_output=True,
            estimated_input_tokens=estimate_tokens(final_prompt),
            output_reserve_tokens=4096,
            response_mime_type="application/json",
        )
        report_obj = CrossPaperGapReport.model_validate(parse_json_response(final_resp.text))
        source_ids = [
            str((p.get("metadata") or {}).get("analysis_id"))
            for p in analyses
            if isinstance(p.get("metadata"), dict) and p["metadata"].get("analysis_id")
        ]
        result_payload = ResearchGapResult(
            metadata={"requested_model": final_resp.model, "provider": {"provider": final_sel.provider_name, "model": final_resp.model, "usage": final_resp.usage}},
            source_analysis_ids=list(dict.fromkeys(source_ids)),
            configuration_applied=cfg_model.model_dump(mode="json"),
            report=FlexibleOutput.from_object(report_obj.model_dump(mode="json")),
        )
        if self.research_repo:
            cid = self.research_repo.save_gap_analysis(result_payload.model_dump(mode="json"))
            result_payload.metadata.analysis_id = str(cid)

        return {
            "synthesis_mode": "hierarchical_group_synthesis",
            "group_count": len(groups),
            "partial_warning": (resolution_meta or {}).get("failed_papers") if allow_partial else [],
            "gap_report": result_payload.model_dump(mode="json"),
            "resolution": resolution_meta or {},
            "provider_provenance": {"provider": final_sel.provider_name, "model": final_resp.model},
        }

    def compare_papers(
        self,
        *,
        analyses: list[dict[str, Any]],
    ) -> dict[str, Any]:
        if len(analyses) < 2:
            raise ResearchInputValidationError("Cross-paper comparison requires at least 2 saved paper analyses.")
        sel = self.router.select(
            role="cross_paper_analyst",
            task_complexity="high",
            requires_structured_output=True,
            output_reserve_tokens=4096,
        )
        comp_svc = ComparisonService(sel.provider, self.research_repo)
        res = comp_svc.compare(analyses)
        return {
            "comparison": res.model_dump(mode="json"),
            "provider_provenance": {"provider": sel.provider_name, "model": sel.model},
        }
