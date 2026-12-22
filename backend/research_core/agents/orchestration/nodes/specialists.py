"""Explicit allowlisted specialist nodes delegating to existing Ideoscribe services."""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any

from adapters.persistence.postgres_gap_development import PostgresGapDevelopmentRepository
from adapters.persistence.postgres_orchestration import PostgresOrchestrationRepository
from adapters.persistence.postgres_research import PostgresResearchRepository
from research_core.agents.orchestration.budgets import check_execution_budget
from research_core.agents.orchestration.state import OrchestrationState
from research_core.agents.orchestration.telemetry import OrchestrationTelemetryEmitter
from research_core.services.context_handoff import ResearchContextHandoffService
from research_core.services.copilot.research_search import EvidenceExtractionService
from research_core.services.gap_development import GapDevelopmentService
from research_core.services.hierarchical_synthesis import HierarchicalSynthesisService
from research_core.services.paper_batch import PaperBatchService

if TYPE_CHECKING:
    from research_core.services.copilot.service import ResearchCopilotService
    from research_core.services.search_orchestrator import ResearchSearchOrchestrator

logger = logging.getLogger(__name__)


class SpecialistServicesBundle:
    """Dependency bundle shared across LangGraph supervisor nodes (supports test overrides cleanly)."""

    def __init__(
        self,
        *,
        orch_repo: PostgresOrchestrationRepository | None = None,
        research_repo: PostgresResearchRepository | None = None,
        batch_service: PaperBatchService | None = None,
        synthesis_service: HierarchicalSynthesisService | None = None,
        search_orchestrator: ResearchSearchOrchestrator | None = None,
        context_handoff: ResearchContextHandoffService | None = None,
        gap_dev_service: GapDevelopmentService | None = None,
        copilot_service: ResearchCopilotService | None = None,
        telemetry: OrchestrationTelemetryEmitter | None = None,
    ) -> None:
        self.orch_repo = orch_repo or PostgresOrchestrationRepository()
        self.research_repo = research_repo or PostgresResearchRepository()
        self.batch_service = batch_service or PaperBatchService(
            orchestration_repo=self.orch_repo,
            research_repo=self.research_repo,
        )
        self.synthesis_service = synthesis_service or HierarchicalSynthesisService(
            research_repo=self.research_repo,
            batch_service=self.batch_service,
        )
        if search_orchestrator is None:
            from research_core.services.search_orchestrator import ResearchSearchOrchestrator

            search_orchestrator = ResearchSearchOrchestrator()
        self.search_orchestrator = search_orchestrator
        self.context_handoff = context_handoff or ResearchContextHandoffService(
            orchestration_repo=self.orch_repo,
            research_repo=self.research_repo,
        )
        self._gap_dev_service = gap_dev_service
        self._copilot_service = copilot_service
        self.telemetry = telemetry

    def gap_dev_service(self) -> GapDevelopmentService:
        if self._gap_dev_service is None:
            self._gap_dev_service = GapDevelopmentService(PostgresGapDevelopmentRepository())
        return self._gap_dev_service

    def copilot_service(self) -> ResearchCopilotService:
        if self._copilot_service is None:
            # Imported here: postgres_copilot itself imports the co-pilot package.
            from adapters.persistence.postgres_copilot import PostgresCopilotRepository
            from research_core.services.copilot.service import ResearchCopilotService

            self._copilot_service = ResearchCopilotService(PostgresCopilotRepository())
        return self._copilot_service

    def emit(self, event_type: str, payload: dict[str, Any] | None = None) -> None:
        if self.telemetry is not None:
            self.telemetry.emit(event_type, payload)


# Strict specialist allowlist (no dynamic function lookup from LLM strings).
ALLOWED_SPECIALISTS: frozenset[str] = frozenset(
    {
        "paper_analyst",
        "gap_researcher",
        "cross_paper_analyst",
        "web_researcher",
        "evidence_reviewer",
        "development_planner",
        "methodology_agent",
        "architecture_agent",
        "coding_agent",
        "experiment_agent",
    }
)


def run_paper_analyst_node(state: OrchestrationState, svc: SpecialistServicesBundle) -> dict[str, Any]:
    svc.emit("agent_started", {"agent": "paper_analyst", "supervisor": "research_supervisor"})
    payload = state.get("input_payload") or {}
    owner_id = state.get("user_id") or ""
    analysis_ids = list(payload.get("analysis_ids") or [])
    papers = list(payload.get("papers") or [])
    allow_partial = bool(payload.get("allow_partial", False))

    if not analysis_ids and not papers:
        return {
            "selected_agents": ["paper_analyst"],
            "completed_steps": ["paper_analyst_skipped"],
            "intermediate_results": {"resolved_analyses": []},
            "iterations": int(state.get("iterations") or 0) + 1,
        }

    try:
        resolved, meta = svc.synthesis_service.resolve_paper_analyses(
            owner_id=owner_id,
            analysis_ids=analysis_ids,
            papers=papers,
            project_id=state.get("project_id"),
            allow_partial=allow_partial,
        )
        r_ids = [
            str((r.get("metadata") or {}).get("analysis_id"))
            for r in resolved
            if (r.get("metadata") or {}).get("analysis_id")
        ]
        prov_entries = [
            {
                "agent": "paper_analyst",
                "analysis_id": (r.get("metadata") or {}).get("analysis_id"),
                "provider": ((r.get("metadata") or {}).get("provider") or {}).get("provider"),
                "model": ((r.get("metadata") or {}).get("provider") or {}).get("model"),
            }
            for r in resolved
        ]
        return {
            "selected_agents": ["paper_analyst"],
            "completed_steps": ["paper_analyst"],
            "analysis_report_ids": r_ids,
            "provider_usage": prov_entries,
            "intermediate_results": {
                "resolved_analyses": resolved,
                "paper_resolution_meta": meta,
            },
            "iterations": int(state.get("iterations") or 0) + 1,
        }
    except Exception as exc:
        logger.warning("paper_analyst failed cleanly: %s", exc)
        return {
            "selected_agents": ["paper_analyst"],
            "failed_steps": [{"agent": "paper_analyst", "error": str(exc)[:300]}],
            "errors": [{"stage": "paper_analyst", "message": str(exc)[:300]}],
            "status": "partial",
            "iterations": int(state.get("iterations") or 0) + 1,
        }


def run_web_researcher_query_slice(
    state: dict[str, Any],
    svc: SpecialistServicesBundle,
) -> dict[str, Any]:
    """Executed concurrently via LangGraph Send() for independent search queries."""
    query = str(state.get("query") or "").strip()
    mode = str(state.get("mode") or "standard")
    include_academic = bool(state.get("include_academic", True))
    if not query:
        return {"completed_steps": [], "citations": [], "evidence_references": []}

    svc.emit("search_provider_started", {"agent": "web_researcher", "query": query, "mode": mode})
    resp = svc.search_orchestrator.search(
        query,
        mode=mode,
        include_academic=include_academic,
    )
    if resp.fallback_triggered:
        svc.emit("fallback_triggered", {"query": query, "providers": resp.providers_invoked})
    svc.emit(
        "search_provider_completed",
        {
            "query": query,
            "providers": resp.providers_invoked,
            "result_count": len(resp.results),
            "adequate": resp.coverage.adequate,
            "errors": resp.errors,
        },
    )
    citations = svc.search_orchestrator.to_evidence_citations(resp)
    cit_dicts = [c.model_dump(mode="json") for c in citations]
    return {
        "selected_agents": ["web_researcher"],
        "completed_steps": [f"web_search:{query[:40]}"],
        "citations": cit_dicts,
        "evidence_references": cit_dicts,
        "tool_calls": 1,
    }


def run_gap_researcher_node(state: OrchestrationState, svc: SpecialistServicesBundle) -> dict[str, Any]:
    svc.emit("agent_started", {"agent": "gap_researcher", "supervisor": "research_supervisor"})
    svc.emit("synthesis_started", {"kind": "research_gap"})
    payload = state.get("input_payload") or {}
    inter = state.get("intermediate_results") or {}
    analyses = list(inter.get("resolved_analyses") or [])

    if not analyses:
        return {
            "selected_agents": ["gap_researcher"],
            "failed_steps": [{"agent": "gap_researcher", "error": "No valid paper analyses resolved for gap synthesis."}],
            "errors": [{"stage": "gap_researcher", "message": "Missing analyzed papers for gap synthesis."}],
            "iterations": int(state.get("iterations") or 0) + 1,
        }

    try:
        gap_out = svc.synthesis_service.synthesize_gaps(
            owner_id=state.get("user_id") or "",
            analyses=analyses,
            configuration=payload.get("gap_config"),
            allow_partial=bool(payload.get("allow_partial", False)),
            resolution_meta=inter.get("paper_resolution_meta"),
        )
        rep = gap_out.get("gap_report") or {}
        gid = (rep.get("metadata") or {}).get("analysis_id")
        prov = gap_out.get("provider_provenance") or {}
        return {
            "selected_agents": ["gap_researcher"],
            "completed_steps": ["gap_researcher"],
            "gap_report_id": gid,
            "provider_usage": [{"agent": "gap_researcher", **prov}],
            "intermediate_results": {"gap_synthesis": gap_out},
            "iterations": int(state.get("iterations") or 0) + 1,
        }
    except Exception as exc:
        logger.warning("gap_researcher failed cleanly: %s", exc)
        return {
            "selected_agents": ["gap_researcher"],
            "failed_steps": [{"agent": "gap_researcher", "error": str(exc)[:300]}],
            "errors": [{"stage": "gap_researcher", "message": str(exc)[:300]}],
            "iterations": int(state.get("iterations") or 0) + 1,
        }


def run_cross_paper_analyst_node(state: OrchestrationState, svc: SpecialistServicesBundle) -> dict[str, Any]:
    svc.emit("agent_started", {"agent": "cross_paper_analyst", "supervisor": "research_supervisor"})
    svc.emit("synthesis_started", {"kind": "cross_paper"})
    inter = state.get("intermediate_results") or {}
    analyses = list(inter.get("resolved_analyses") or [])
    if len(analyses) < 2:
        return {
            "selected_agents": ["cross_paper_analyst"],
            "failed_steps": [{"agent": "cross_paper_analyst", "error": "Requires at least 2 distinct paper analyses."}],
            "errors": [{"stage": "cross_paper_analyst", "message": "Cross-paper analysis requires >= 2 papers."}],
            "iterations": int(state.get("iterations") or 0) + 1,
        }
    try:
        comp_out = svc.synthesis_service.compare_papers(analyses=analyses)
        comp = comp_out.get("comparison") or {}
        cid = (comp.get("metadata") or {}).get("analysis_id")
        prov = comp_out.get("provider_provenance") or {}
        return {
            "selected_agents": ["cross_paper_analyst"],
            "completed_steps": ["cross_paper_analyst"],
            "comparison_report_id": cid,
            "provider_usage": [{"agent": "cross_paper_analyst", **prov}],
            "intermediate_results": {"cross_paper_result": comp_out},
            "iterations": int(state.get("iterations") or 0) + 1,
        }
    except Exception as exc:
        logger.warning("cross_paper_analyst failed cleanly: %s", exc)
        return {
            "selected_agents": ["cross_paper_analyst"],
            "failed_steps": [{"agent": "cross_paper_analyst", "error": str(exc)[:300]}],
            "errors": [{"stage": "cross_paper_analyst", "message": str(exc)[:300]}],
            "iterations": int(state.get("iterations") or 0) + 1,
        }


def run_evidence_reviewer_node(state: OrchestrationState, svc: SpecialistServicesBundle) -> dict[str, Any]:
    svc.emit("agent_started", {"agent": "evidence_reviewer", "supervisor": "research_supervisor"})
    citations = list(state.get("citations") or [])
    # Verify all citations have URL/DOI and classify contradictions honestly without deleting them.
    verified_citations: list[dict[str, Any]] = []
    supporting = 0
    contradicting = 0
    contra_tokens = ("contradict", "fail", "limitation", "negative result", "already solved")
    for c in citations:
        if not c.get("url") and not c.get("doi"):
            continue
        item = dict(c)
        text = f"{item.get('source_title', '')} {item.get('extracted_passage', '')}".lower()
        if item.get("stance") == "contradicting" or any(tok in text for tok in contra_tokens):
            item["stance"] = "contradicting"
            item["evidence_type"] = "contradictory_finding"
            contradicting += 1
        else:
            supporting += 1
        verified_citations.append(item)

    inter = state.get("intermediate_results") or {}
    failed = list(state.get("failed_steps") or [])
    review = {
        "verified_citation_count": len(verified_citations),
        "supporting_count": supporting,
        "contradicting_count": contradicting,
        "failed_steps_count": len(failed),
        "completeness_ok": len(failed) == 0,
        "requires_human_approval": bool(inter.get("gap_synthesis")),
    }
    svc.emit("evidence_extracted", {"count": len(verified_citations), "contradicting": contradicting})
    svc.emit("review_completed", review)

    status = "partial" if failed and (inter.get("resolved_analyses") or verified_citations) else ("failed" if failed else "completed")
    return {
        "selected_agents": ["evidence_reviewer"],
        "completed_steps": ["evidence_reviewer"],
        "intermediate_results": {"evidence_review": review, "reviewed_citations": verified_citations},
        "status": status,
        "iterations": int(state.get("iterations") or 0) + 1,
    }


def run_development_planner_node(state: OrchestrationState, svc: SpecialistServicesBundle) -> dict[str, Any]:
    """Recovers immutable context package & dispatches bounded development operations without bypassing approval gates."""
    svc.emit("agent_started", {"agent": "development_planner", "supervisor": "development_supervisor"})
    owner_id = state.get("user_id") or ""
    pkg_id = state.get("context_package_id")
    pkg_ver = state.get("context_package_version")
    pkg_digest = state.get("context_snapshot_digest")
    payload = state.get("input_payload") or {}

    recovered_pkg: dict[str, Any] | None = state.get("context_package") or None
    if pkg_id:
        try:
            recovered_pkg = svc.context_handoff.verify_and_recover(
                owner_id=owner_id,
                package_id=pkg_id,
                expected_version=pkg_ver,
                expected_digest=pkg_digest,
            )
        except Exception as exc:
            return {
                "selected_agents": ["development_planner"],
                "failed_steps": [{"agent": "development_planner", "error": f"context_recovery_failed: {exc}"}],
                "errors": [{"stage": "development_planner", "message": str(exc)[:300]}],
                "status": "failed",
                "iterations": int(state.get("iterations") or 0) + 1,
            }

    workspace_id = payload.get("development_workspace_id")
    ws_data: dict[str, Any] | None = None
    if workspace_id:
        try:
            ws_data = svc.gap_dev_service().get_workspace(owner_id, workspace_id)
        except Exception as exc:
            return {
                "selected_agents": ["development_planner"],
                "failed_steps": [{"agent": "development_planner", "error": str(exc)[:300]}],
                "errors": [{"stage": "development_planner", "message": str(exc)[:300]}],
                "status": "failed",
                "iterations": int(state.get("iterations") or 0) + 1,
            }

    return {
        "selected_agents": ["development_planner"],
        "completed_steps": ["development_planner"],
        "context_package": recovered_pkg or {},
        "approval_required": True,
        "approval_status": "awaiting_human_approval",
        "intermediate_results": {
            "recovered_context_package": recovered_pkg,
            "workspace_summary": {
                "id": ws_data.get("id") if ws_data else workspace_id,
                "current_stage": ws_data.get("current_stage") if ws_data else None,
                "stage_statuses": ws_data.get("stage_statuses") if ws_data else {},
            }
            if (ws_data or workspace_id)
            else None,
        },
        "iterations": int(state.get("iterations") or 0) + 1,
    }


def run_development_specialist_node(state: OrchestrationState, svc: SpecialistServicesBundle) -> dict[str, Any]:
    """Routes bounded Stage 1-7 specialist actions cleanly through existing services (never auto-approves or runs FastAPI code)."""
    intent = state.get("intent") or "development_workspace"
    payload = state.get("input_payload") or {}
    owner_id = state.get("user_id") or ""
    ws_id = payload.get("development_workspace_id")

    agent_name = {
        "architecture_design": "architecture_agent",
        "code_generation": "coding_agent",
        "experiment_execution": "experiment_agent",
        "experiment_evaluation": "experiment_agent",
    }.get(intent, "methodology_agent")

    svc.emit("agent_started", {"agent": agent_name, "supervisor": "development_supervisor", "intent": intent})

    # Delegate Co-pilot discussion / revision cleanly if artifact_type + artifact_id supplied
    if ws_id and payload.get("artifact_type") and payload.get("artifact_id"):
        rev_res = svc.copilot_service().propose_revision(
            owner_id,
            ws_id,
            str(payload["artifact_type"]),
            str(payload["artifact_id"]),
            instruction=str(payload.get("query") or payload.get("instruction") or "Propose structured scientific refinement."),
            include_web_search=bool(payload.get("include_web_search", False)),
        )
        return {
            "selected_agents": [agent_name],
            "completed_steps": [agent_name],
            "approval_required": True,
            "approval_status": "awaiting_human_approval",
            "intermediate_results": {"copilot_revision_proposal": rev_res.get("proposal")},
            "status": "completed",
            "iterations": int(state.get("iterations") or 0) + 1,
        }

    # Execution & downstream stages enforce explicit human approval gates & never run code in FastAPI
    dev_action = {
        "delegated_agent": agent_name,
        "intent": intent,
        "workspace_id": ws_id,
        "human_approval_required": True,
        "auto_approved": False,
        "note": (
            f"Prepared {agent_name} action plan under verified context & existing approval gates. "
            "No stage artifact or sandbox execution is auto-approved."
        ),
    }
    return {
        "selected_agents": [agent_name],
        "completed_steps": [agent_name],
        "approval_required": True,
        "approval_status": "awaiting_human_approval",
        "intermediate_results": {"development_action": dev_action},
        "status": "completed",
        "iterations": int(state.get("iterations") or 0) + 1,
    }
