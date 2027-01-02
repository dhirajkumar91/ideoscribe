"""Orchestration service for the 7-stage Verified Gap Research Development Workspace."""

from __future__ import annotations

from datetime import datetime, timezone
import threading
from typing import TYPE_CHECKING, Any

from api.schemas.evaluation import EvaluationCreateInput
from database.models.experiment_tracking import ResearchExperiment
from database.models.research_code_workspace import ResearchCodeProject
from database.models.research_lifecycle import (
    ResearchHypothesis,
    ResearchMethodology,
    SolutionDesign,
)
from database.models.research_model_design import ModelDesign
from execution.code_workspace.project_manager import CodeWorkspaceProjectManager
from execution.jobs import ExecutionJobManager
from research_core.exceptions import (
    AnalysisNotFoundError,
    ResearchCoreError,
    ResearchInputValidationError,
)
from research_core.ownership import OwnershipContext
from research_core.providers.llm.base import LLMProvider
from research_core.schemas.experiment_tracking import (
    ExperimentCreateInput,
    ExperimentRunSubmitInput,
)
from research_core.schemas.lifecycle import (
    GapVerificationReportData,
    HypothesisData,
    MethodologyData,
    SolutionDesignData,
)
from research_core.services.code_generation import CodeGenerationService
from research_core.services.evaluation import EvaluationRegistry
from research_core.services.experiment_tracking import ExperimentRegistry
from research_core.services.gap_development.eligibility import (
    DEVELOPMENT_STAGES,
    STAGE_SEQUENCE,
    EligibleGapBundle,
    VerifiedGapEligibilityService,
    default_stage_statuses,
)
from research_core.services.hypothesis import HypothesisService
from research_core.services.methodology import MethodologyService
from research_core.services.model_management import ModelDesignService
from research_core.services.solution_design import SolutionDesignService

if TYPE_CHECKING:
    from adapters.persistence.postgres_gap_development import PostgresGapDevelopmentRepository


class DuplicateGenerationError(ResearchCoreError):
    """Raised when an identical/concurrent hypothesis generation request is already running."""


_HYP_GEN_LOCK = threading.Lock()
_IN_FLIGHT_HYP_GEN: set[tuple[str, str]] = set()
_IDEMPOTENCY_HYP_CACHE: dict[tuple[str, str, str], list[str]] = {}
_MAX_IDEMPOTENCY_ENTRIES = 512


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class GapDevelopmentService:
    """Coordinates Stages 1-7 starting strictly from verified, immutable gap snapshots."""

    def __init__(
        self,
        repository: "PostgresGapDevelopmentRepository | None" = None,
        *,
        provider: LLMProvider | None = None,
        workspace_manager: CodeWorkspaceProjectManager | None = None,
    ) -> None:
        from adapters.persistence.postgres_code_workspace import PostgresCodeWorkspaceRepository
        from adapters.persistence.postgres_dataset import PostgresDatasetRepository
        from adapters.persistence.postgres_environment import PostgresEnvironmentRepository
        from adapters.persistence.postgres_evaluation import PostgresEvaluationRepository
        from adapters.persistence.postgres_execution import PostgresExecutionRepository
        from adapters.persistence.postgres_experiment_tracking import PostgresExperimentTrackingRepository
        from adapters.persistence.postgres_gap_development import PostgresGapDevelopmentRepository
        from adapters.persistence.postgres_lifecycle import PostgresLifecycleRepository
        from adapters.persistence.postgres_model_design import PostgresModelDesignRepository

        self.repo = repository or PostgresGapDevelopmentRepository()
        self.provider = provider
        self.workspace_manager = workspace_manager
        sf = self.repo._session_factory
        self.eligibility = VerifiedGapEligibilityService(session_factory=sf)
        self.lifecycle_repo = PostgresLifecycleRepository(session_factory=sf)
        self.model_repo = PostgresModelDesignRepository(session_factory=sf)
        self.dataset_repo = PostgresDatasetRepository(session_factory=sf)
        self.env_repo = PostgresEnvironmentRepository(session_factory=sf)
        self.code_repo = PostgresCodeWorkspaceRepository(session_factory=sf)
        self.exec_repo = PostgresExecutionRepository(session_factory=sf)
        self.exp_repo = PostgresExperimentTrackingRepository(session_factory=sf)
        self.eval_repo = PostgresEvaluationRepository(session_factory=sf)

    def _require_eligible_for_workspace(
        self,
        owner_id: str,
        workspace_id: str,
    ) -> tuple[dict[str, Any], EligibleGapBundle]:
        ws = self.repo.get_workspace_record(owner_id, workspace_id)
        bundle = self.eligibility.verify_gap_eligible_for_development(
            owner_id,
            ws["research_gap_id"],
            project_id=ws["project_id"],
            expected_snapshot_id=ws["finalized_snapshot_id"],
        )
        if ws["snapshot_digest"] != bundle.snapshot_digest:
            raise ResearchInputValidationError(
                "Workspace snapshot digest does not match the approved immutable snapshot."
            )
        return ws, bundle

    @staticmethod
    def _history(
        action: str,
        *,
        from_stage: str | None,
        to_stage: str | None,
        actor: str,
        note: str = "",
    ) -> dict[str, Any]:
        return {
            "timestamp": _utc_now_iso(),
            "action": action,
            "from_stage": from_stage,
            "to_stage": to_stage,
            "actor": actor,
            "note": note,
        }

    def start_development(self, owner_id: str, gap_id: str) -> dict[str, Any]:
        """Validate all 8 eligibility rules and initialize/open the snapshot-bound workspace."""
        bundle = self.eligibility.verify_gap_eligible_for_development(owner_id, gap_id)
        workspace, created = self.repo.get_or_create_workspace(owner_id, bundle)
        return {"created": created, "workspace": workspace}

    def get_workspace(self, owner_id: str, workspace_id: str) -> dict[str, Any]:
        return self.repo.hydrate_workspace(owner_id, workspace_id)

    def get_workspace_for_gap(self, owner_id: str, gap_id: str) -> dict[str, Any]:
        ws = self.repo.get_workspace_for_gap(owner_id, gap_id)
        if ws is None:
            raise AnalysisNotFoundError(
                "No development workspace exists yet for this research gap."
            )
        return ws

    def list_project_workspaces(self, owner_id: str, project_id: str) -> list[dict[str, Any]]:
        return self.repo.list_project_workspaces(owner_id, project_id)

    def transition_stage(
        self,
        owner_id: str,
        workspace_id: str,
        target_stage: str,
        *,
        note: str = "",
    ) -> dict[str, Any]:
        if target_stage not in DEVELOPMENT_STAGES:
            raise ResearchInputValidationError(f"Unsupported development stage '{target_stage}'.")
        ws, _bundle = self._require_eligible_for_workspace(owner_id, workspace_id)
        current = ws["current_stage"]
        statuses = dict(ws.get("stage_statuses") or default_stage_statuses())
        idx_current = DEVELOPMENT_STAGES.index(current) if current in DEVELOPMENT_STAGES else 0
        idx_target = DEVELOPMENT_STAGES.index(target_stage)

        action = "stage_advanced" if idx_target >= idx_current else "stage_revised"
        if target_stage == "completed":
            if not (ws.get("selected_evaluation_id") or ws.get("selected_experiment_id")):
                raise ResearchInputValidationError(
                    "Completing the development workflow requires at least one experiment or evaluation."
                )
            statuses["evaluation"] = "completed"
            ws_status = "completed"
        else:
            if statuses.get(target_stage) in {None, "not_started"}:
                statuses[target_stage] = "in_progress"
            elif idx_target < idx_current and statuses.get(target_stage) == "completed":
                statuses[target_stage] = "in_progress"
            ws_status = "active"

        return self.repo.update_workspace_state(
            owner_id,
            workspace_id,
            current_stage=target_stage,
            stage_statuses_patch=statuses,
            status=ws_status,
            history_entry=self._history(
                action,
                from_stage=current,
                to_stage=target_stage,
                actor=owner_id,
                note=note or f"Moved development stage from '{current}' to '{target_stage}'.",
            ),
        )

    # ---- Stage 1: Hypothesis Generation & Approval ----
    def create_hypothesis(
        self,
        owner_id: str,
        workspace_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        ws, bundle = self._require_eligible_for_workspace(owner_id, workspace_id)
        ctx = OwnershipContext(owner_id=owner_id, project_id=bundle.project_id, scope="project")
        latest_ver = bundle.verification_reports[0] if bundle.verification_reports else None
        svc = HypothesisService(self.provider)
        hyp = svc.create_hypothesis(
            {
                **payload,
                "project_id": bundle.project_id,
                "source_gap_id": bundle.external_gap_key,
                "research_gap_id": bundle.gap_id,
                "gap_version_id": bundle.gap_version_id,
                "finalized_snapshot_id": bundle.finalized_snapshot_id,
                "snapshot_digest": bundle.snapshot_digest,
                "development_workspace_id": ws["id"],
                "verification_report_id": payload.get("verification_report_id")
                or (latest_ver["id"] if latest_ver else None),
                # Require explicit human approval step rather than auto-approving at creation.
                "status": "proposed" if payload.get("status") == "approved" else (payload.get("status") or "proposed"),
            },
            owner_id=owner_id,
            ownership_context=ctx,
        )
        saved = self.lifecycle_repo.save_hypothesis(hyp)
        saved = self.repo.stamp_provenance(
            owner_id=owner_id,
            model_cls=ResearchHypothesis,
            record_id=saved["id"],
            bundle=bundle,
            workspace_id=ws["id"],
        ) or {
            **saved,
            "research_gap_id": bundle.gap_id,
            "finalized_snapshot_id": bundle.finalized_snapshot_id,
            "snapshot_digest": bundle.snapshot_digest,
            "development_workspace_id": ws["id"],
        }
        hydrated = self.repo.update_workspace_state(
            owner_id,
            ws["id"],
            stage_statuses_patch={"hypothesis": "in_progress"},
            history_entry=self._history(
                "hypothesis_created",
                from_stage=ws["current_stage"],
                to_stage="hypothesis",
                actor=owner_id,
                note=f"Created manual hypothesis '{saved['title']}'.",
            ),
        )
        return {"hypothesis": saved, "workspace": hydrated}

    def generate_hypotheses(
        self,
        owner_id: str,
        workspace_id: str,
        *,
        count: int = 2,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        if self.provider is None:
            raise ResearchInputValidationError(
                "LLM provider is not configured for AI hypothesis generation."
            )
        ws, bundle = self._require_eligible_for_workspace(owner_id, workspace_id)
        norm_key = (idempotency_key or "").strip()[:128] or None

        with _HYP_GEN_LOCK:
            if norm_key:
                cached_ids = _IDEMPOTENCY_HYP_CACHE.get((owner_id, ws["id"], norm_key))
                if cached_ids:
                    hydrated = self.repo.hydrate_workspace(owner_id, ws["id"])
                    existing_by_id = {
                        h["id"]: h for h in (hydrated.get("artifacts") or {}).get("hypotheses") or []
                    }
                    matched = [existing_by_id[hid] for hid in cached_ids if hid in existing_by_id]
                    if matched:
                        return {"hypotheses": matched, "workspace": hydrated, "deduplicated": True}
            flight_key = (owner_id, ws["id"])
            if flight_key in _IN_FLIGHT_HYP_GEN:
                raise DuplicateGenerationError(
                    "Hypothesis generation is already in progress for this development workspace."
                )
            _IN_FLIGHT_HYP_GEN.add(flight_key)

        try:
            ctx = OwnershipContext(owner_id=owner_id, project_id=bundle.project_id, scope="project")
            snap = bundle.snapshot
            latest_ver = bundle.verification_reports[0] if bundle.verification_reports else None

            # Preserve the actual verification report fields as a flexible dict without crashing on
            # interactive vs Phase-1 literal enum differences (e.g. 'verified' vs 'verified_open').
            verification_summary = {
                "id": latest_ver["id"] if latest_ver else None,
                "project_id": bundle.project_id,
                "gap_id": bundle.external_gap_key,
                "gap_title": snap["title"],
                "gap_description": snap["description"],
                "verification_status": (
                    latest_ver.get("verification_status")
                    if latest_ver
                    else (bundle.gap_summary.get("verification_status") or "inconclusive")
                ),
                "novelty_verdict": (
                    latest_ver.get("novelty_verdict")
                    if latest_ver
                    else "requires_further_verification"
                ),
                "summary": (
                    latest_ver.get("summary")
                    if latest_ver and latest_ver.get("summary")
                    else snap.get("final_notes") or snap["description"]
                ),
                "supporting_count": len(snap.get("supporting_evidence") or []),
                "contradicting_count": len(snap.get("contradicting_evidence") or []),
                "already_solved_papers": (latest_ver or {}).get("already_solved_papers") or [],
                "competing_approaches": (latest_ver or {}).get("competing_approaches") or [],
                "alternative_explanations": (latest_ver or {}).get("alternative_explanations") or [],
                "limitations": (latest_ver or {}).get("limitations") or snap.get("known_limitations") or [],
                "evidence": ((latest_ver or {}).get("evidence") or [])[:8],
            }
            snapshot_context = {
                "snapshot_id": bundle.finalized_snapshot_id,
                "snapshot_digest": bundle.snapshot_digest,
                "gap_version_id": bundle.gap_version_id,
                "gap_version_number": bundle.gap_version_number,
                "research_gap_id": bundle.gap_id,
                "development_workspace_id": ws["id"],
                "research_question": snap.get("research_question") or "",
                "primary_dimension": snap.get("primary_dimension") or "general",
                "originating_papers": list(snap.get("originating_papers") or [])[:12],
                "supporting_evidence": list(snap.get("supporting_evidence") or [])[:10],
                "contradicting_evidence": list(snap.get("contradicting_evidence") or [])[:10],
                "known_limitations": list(snap.get("known_limitations") or [])[:10],
                "unresolved_assumptions": list(snap.get("unresolved_assumptions") or [])[:10],
                "final_notes": snap.get("final_notes") or "",
            }

            svc = HypothesisService(self.provider)
            generated = svc.generate_hypotheses(
                project_id=bundle.project_id,
                owner_id=owner_id,
                source_gap_id=bundle.external_gap_key,
                gap_title=snap["title"],
                gap_description=snap["description"],
                verification_report=verification_summary,
                snapshot_context=snapshot_context,
                count=count,
                ownership_context=ctx,
            )
            enriched = [
                hyp.model_copy(
                    update={
                        "research_gap_id": bundle.gap_id,
                        "gap_version_id": bundle.gap_version_id,
                        "finalized_snapshot_id": bundle.finalized_snapshot_id,
                        "snapshot_digest": bundle.snapshot_digest,
                        "development_workspace_id": ws["id"],
                        "verification_report_id": latest_ver["id"] if latest_ver else None,
                        "status": "proposed",  # Never auto-approve AI hypotheses
                    }
                )
                for hyp in generated
            ]
            saved_items, hydrated = self.repo.save_hypotheses_batch(
                owner_id,
                ws["id"],
                hypotheses=enriched,
                bundle=bundle,
                history_entry=self._history(
                    "hypotheses_generated",
                    from_stage=ws["current_stage"],
                    to_stage="hypothesis",
                    actor=owner_id,
                    note=(
                        f"Generated {len(enriched)} candidate hypotheses from immutable snapshot "
                        f"v{bundle.gap_version_number} ({bundle.finalized_snapshot_id[:8]})."
                    ),
                ),
            )
            if norm_key and saved_items:
                with _HYP_GEN_LOCK:
                    if len(_IDEMPOTENCY_HYP_CACHE) >= _MAX_IDEMPOTENCY_ENTRIES:
                        oldest = next(iter(_IDEMPOTENCY_HYP_CACHE))
                        _IDEMPOTENCY_HYP_CACHE.pop(oldest, None)
                    _IDEMPOTENCY_HYP_CACHE[(owner_id, ws["id"], norm_key)] = [
                        item["id"] for item in saved_items
                    ]
            return {"hypotheses": saved_items, "workspace": hydrated}
        finally:
            with _HYP_GEN_LOCK:
                _IN_FLIGHT_HYP_GEN.discard((owner_id, ws["id"]))

    def update_hypothesis(
        self,
        owner_id: str,
        workspace_id: str,
        hypothesis_id: str,
        patch: dict[str, Any],
    ) -> dict[str, Any]:
        ws, bundle = self._require_eligible_for_workspace(owner_id, workspace_id)
        existing = self.lifecycle_repo.get_hypothesis(owner_id, hypothesis_id)
        if existing is None or existing["project_id"] != bundle.project_id:
            raise AnalysisNotFoundError("Hypothesis was not found in this workspace.")
        if (
            existing.get("finalized_snapshot_id")
            and existing["finalized_snapshot_id"] != bundle.finalized_snapshot_id
        ):
            raise ResearchInputValidationError("Hypothesis belongs to a different gap snapshot.")

        ctx = OwnershipContext(owner_id=owner_id, project_id=bundle.project_id, scope="project")
        updated_model = HypothesisService.apply_update(
            HypothesisData.model_validate(existing),
            patch,
            ownership_context=ctx,
        )
        saved = self.lifecycle_repo.update_hypothesis(
            owner_id,
            hypothesis_id,
            updated_model,
        )
        if saved is None:
            raise AnalysisNotFoundError("Hypothesis was not found in this workspace.")
        selected_updates: dict[str, str | None] = {}
        stage_patch: dict[str, str] = {}
        next_stage: str | None = None
        if saved.get("status") == "approved":
            selected_updates["selected_hypothesis_id"] = saved["id"]
            stage_patch["hypothesis"] = "completed"
            if (ws.get("stage_statuses") or {}).get("solution_design") in {None, "not_started"}:
                stage_patch["solution_design"] = "in_progress"
            if ws["current_stage"] == "hypothesis":
                next_stage = "solution_design"

        hydrated = self.repo.update_workspace_state(
            owner_id,
            ws["id"],
            current_stage=next_stage,
            stage_statuses_patch=stage_patch or None,
            selected_updates=selected_updates or None,
            history_entry=self._history(
                "hypothesis_updated",
                from_stage=ws["current_stage"],
                to_stage=next_stage or "hypothesis",
                actor=owner_id,
                note=f"Hypothesis '{saved['title']}' status={saved['status']}.",
            ),
        )
        return {"hypothesis": saved, "workspace": hydrated}

    # ---- Stage 2: Solution Design ----
    def _require_approved_hypothesis(
        self,
        owner_id: str,
        bundle: EligibleGapBundle,
        hypothesis_id: str | None,
    ) -> dict[str, Any]:
        if not hypothesis_id:
            raise ResearchInputValidationError("Select or approve a hypothesis before solution design.")
        hyp = self.lifecycle_repo.get_hypothesis(owner_id, hypothesis_id)
        if hyp is None or hyp["project_id"] != bundle.project_id:
            raise AnalysisNotFoundError("Hypothesis was not found in this workspace.")
        if hyp.get("status") != "approved":
            raise ResearchInputValidationError(
                "Only an approved hypothesis can enter solution design."
            )
        return hyp

    def create_solution(
        self,
        owner_id: str,
        workspace_id: str,
        hypothesis_id: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        ws, bundle = self._require_eligible_for_workspace(owner_id, workspace_id)
        hyp = self._require_approved_hypothesis(owner_id, bundle, hypothesis_id)
        ctx = OwnershipContext(owner_id=owner_id, project_id=bundle.project_id, scope="project")
        sol = SolutionDesignService(self.provider).create_solution(
            {
                **payload,
                "project_id": bundle.project_id,
                "hypothesis_id": hyp["id"],
                "status": "proposed" if payload.get("status") == "approved" else (payload.get("status") or "proposed"),
            },
            owner_id=owner_id,
            ownership_context=ctx,
        )
        saved = {
            **self.lifecycle_repo.save_solution_design(sol),
            "research_gap_id": bundle.gap_id,
            "finalized_snapshot_id": bundle.finalized_snapshot_id,
            "snapshot_digest": bundle.snapshot_digest,
            "development_workspace_id": ws["id"],
        }
        self.repo.stamp_provenance(
            owner_id=owner_id,
            model_cls=SolutionDesign,
            record_id=saved["id"],
            bundle=bundle,
            workspace_id=ws["id"],
        )
        hydrated = self.repo.update_workspace_state(
            owner_id,
            ws["id"],
            stage_statuses_patch={"solution_design": "in_progress"},
            selected_updates={"selected_hypothesis_id": hyp["id"]},
            history_entry=self._history(
                "solution_created",
                from_stage=ws["current_stage"],
                to_stage="solution_design",
                actor=owner_id,
                note=f"Created {saved['model_strategy']} solution design '{saved['title']}'.",
            ),
        )
        return {"solution_design": saved, "workspace": hydrated}

    def generate_solutions(
        self,
        owner_id: str,
        workspace_id: str,
        hypothesis_id: str,
        *,
        domain_id: str = "general",
        strategies: list[str] | None = None,
        pretrained_justification: str = "",
    ) -> dict[str, Any]:
        if self.provider is None:
            raise ResearchInputValidationError(
                "LLM provider is not configured for AI solution generation."
            )
        ws, bundle = self._require_eligible_for_workspace(owner_id, workspace_id)
        hyp = self._require_approved_hypothesis(owner_id, bundle, hypothesis_id)
        ctx = OwnershipContext(owner_id=owner_id, project_id=bundle.project_id, scope="project")
        generated = SolutionDesignService(self.provider).generate_solutions(
            HypothesisData.model_validate(hyp),
            domain_id=domain_id,
            strategies=strategies,
            pretrained_justification=pretrained_justification,
            ownership_context=ctx,
        )
        saved_items: list[dict[str, Any]] = []
        for sol in generated:
            saved = self.lifecycle_repo.save_solution_design(
                sol.model_copy(update={"status": "proposed"})
            )
            self.repo.stamp_provenance(
                owner_id=owner_id,
                model_cls=SolutionDesign,
                record_id=saved["id"],
                bundle=bundle,
                workspace_id=ws["id"],
            )
            saved_items.append(saved)

        hydrated = self.repo.update_workspace_state(
            owner_id,
            ws["id"],
            stage_statuses_patch={"solution_design": "in_progress"},
            selected_updates={"selected_hypothesis_id": hyp["id"]},
            history_entry=self._history(
                "solutions_generated",
                from_stage=ws["current_stage"],
                to_stage="solution_design",
                actor=owner_id,
                note=f"Generated {len(saved_items)} candidate solutions for approved hypothesis.",
            ),
        )
        return {"solution_designs": saved_items, "workspace": hydrated}

    def update_solution(
        self,
        owner_id: str,
        workspace_id: str,
        solution_id: str,
        patch: dict[str, Any],
    ) -> dict[str, Any]:
        ws, bundle = self._require_eligible_for_workspace(owner_id, workspace_id)
        existing = self.lifecycle_repo.get_solution_design(owner_id, solution_id)
        if existing is None or existing["project_id"] != bundle.project_id:
            raise AnalysisNotFoundError("Solution design was not found in this workspace.")

        ctx = OwnershipContext(owner_id=owner_id, project_id=bundle.project_id, scope="project")
        updated_model = SolutionDesignService.apply_update(
            SolutionDesignData.model_validate(existing),
            patch,
            ownership_context=ctx,
        )
        saved = self.lifecycle_repo.update_solution_design(
            owner_id,
            solution_id,
            updated_model,
        )
        if saved is None:
            raise AnalysisNotFoundError("Solution design was not found in this workspace.")
        selected_updates: dict[str, str | None] = {}
        stage_patch: dict[str, str] = {}
        next_stage: str | None = None
        if saved.get("status") == "approved":
            selected_updates["selected_solution_id"] = saved["id"]
            stage_patch["solution_design"] = "completed"
            if (ws.get("stage_statuses") or {}).get("methodology") in {None, "not_started"}:
                stage_patch["methodology"] = "in_progress"
            if ws["current_stage"] == "solution_design":
                next_stage = "methodology"

        hydrated = self.repo.update_workspace_state(
            owner_id,
            ws["id"],
            current_stage=next_stage,
            stage_statuses_patch=stage_patch or None,
            selected_updates=selected_updates or None,
            history_entry=self._history(
                "solution_updated",
                from_stage=ws["current_stage"],
                to_stage=next_stage or "solution_design",
                actor=owner_id,
                note=f"Solution '{saved['title']}' status={saved['status']}.",
            ),
        )
        return {"solution_design": saved, "workspace": hydrated}

    # ---- Stage 3: Methodology Design ----
    def _require_approved_solution(
        self,
        owner_id: str,
        bundle: EligibleGapBundle,
        solution_id: str,
    ) -> dict[str, Any]:
        sol = self.lifecycle_repo.get_solution_design(owner_id, solution_id)
        if sol is None or sol["project_id"] != bundle.project_id:
            raise AnalysisNotFoundError("Solution design was not found in this workspace.")
        if sol.get("status") != "approved":
            raise ResearchInputValidationError(
                "Solution design must be approved before creating a methodology."
            )
        return sol

    def create_or_generate_methodology(
        self,
        owner_id: str,
        workspace_id: str,
        solution_id: str,
        *,
        mode: str = "manual",
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        ws, bundle = self._require_eligible_for_workspace(owner_id, workspace_id)
        sol = self._require_approved_solution(owner_id, bundle, solution_id)
        ctx = OwnershipContext(owner_id=owner_id, project_id=bundle.project_id, scope="project")
        svc = MethodologyService(self.provider)
        sol_model = SolutionDesignData.model_validate(sol)
        if mode == "generate":
            meth = svc.generate_methodology(sol_model, require_approved=True, ownership_context=ctx)
        else:
            meth = svc.create_methodology(
                {
                    **(payload or {}),
                    "project_id": bundle.project_id,
                    "solution_design_id": sol["id"],
                },
                owner_id=owner_id,
                solution_design=sol_model,
                require_approved_solution=True,
                ownership_context=ctx,
            )
        saved = {
            **self.lifecycle_repo.save_or_replace_methodology(meth),
            "research_gap_id": bundle.gap_id,
            "finalized_snapshot_id": bundle.finalized_snapshot_id,
            "snapshot_digest": bundle.snapshot_digest,
            "development_workspace_id": ws["id"],
        }
        self.repo.stamp_provenance(
            owner_id=owner_id,
            model_cls=ResearchMethodology,
            record_id=saved["id"],
            bundle=bundle,
            workspace_id=ws["id"],
        )
        hydrated = self.repo.update_workspace_state(
            owner_id,
            ws["id"],
            stage_statuses_patch={"methodology": "completed", "architecture": "in_progress"}
            if mode == "manual" and payload and payload.get("approve")
            else {"methodology": "in_progress"},
            selected_updates={"selected_solution_id": sol["id"], "selected_methodology_id": saved["id"]},
            history_entry=self._history(
                "methodology_saved",
                from_stage=ws["current_stage"],
                to_stage="methodology",
                actor=owner_id,
                note=f"Saved methodology '{saved['title']}' (v{saved['version']}).",
            ),
        )
        return {"methodology": saved, "workspace": hydrated}

    def update_or_approve_methodology(
        self,
        owner_id: str,
        workspace_id: str,
        methodology_id: str,
        patch: dict[str, Any] | None = None,
        *,
        approve: bool = False,
    ) -> dict[str, Any]:
        ws, bundle = self._require_eligible_for_workspace(owner_id, workspace_id)
        existing = self.lifecycle_repo.get_methodology(owner_id, methodology_id)
        if existing is None or existing["project_id"] != bundle.project_id:
            raise AnalysisNotFoundError("Methodology was not found in this workspace.")

        saved = existing
        if patch and any(k != "approve" and v is not None for k, v in patch.items()):
            ctx = OwnershipContext(owner_id=owner_id, project_id=bundle.project_id, scope="project")
            updated_model = MethodologyService(self.provider).apply_update(
                MethodologyData.model_validate(existing),
                {**patch, "change_summary": patch.get("change_summary") or "Researcher methodology revision"},
                ownership_context=ctx,
            )
            saved = self.lifecycle_repo.save_or_replace_methodology(updated_model)

        self.repo.stamp_provenance(
            owner_id=owner_id,
            model_cls=ResearchMethodology,
            record_id=saved["id"],
            bundle=bundle,
            workspace_id=ws["id"],
        )

        stage_patch: dict[str, str] = {"methodology": "completed" if approve else "in_progress"}
        next_stage: str | None = None
        if approve:
            if (ws.get("stage_statuses") or {}).get("architecture") in {None, "not_started"}:
                stage_patch["architecture"] = "in_progress"
            if ws["current_stage"] == "methodology":
                next_stage = "architecture"

        hydrated = self.repo.update_workspace_state(
            owner_id,
            ws["id"],
            current_stage=next_stage,
            stage_statuses_patch=stage_patch,
            selected_updates={"selected_methodology_id": saved["id"]},
            history_entry=self._history(
                "methodology_approved" if approve else "methodology_updated",
                from_stage=ws["current_stage"],
                to_stage=next_stage or "methodology",
                actor=owner_id,
                note=f"Methodology '{saved['title']}' (v{saved['version']}).",
            ),
        )
        return {"methodology": saved, "workspace": hydrated}

    # ---- Stage 4: Model Architecture Design ----
    def create_or_generate_architecture(
        self,
        owner_id: str,
        workspace_id: str,
        *,
        mode: str = "manual",
        architecture_spec: dict[str, Any] | None = None,
        solution_id: str | None = None,
        methodology_id: str | None = None,
        dataset_version_id: str | None = None,
        environment_id: str | None = None,
        domain_id: str = "general",
        framework: str = "pytorch",
        strategies: list[str] | None = None,
        count: int = 2,
    ) -> dict[str, Any]:
        ws, bundle = self._require_eligible_for_workspace(owner_id, workspace_id)
        svc = ModelDesignService(
            self.model_repo,
            provider=self.provider if mode == "generate" else None,
        )
        created_items: list[dict[str, Any]] = []
        if mode == "generate":
            sol_id = solution_id or ws.get("selected_solution_id")
            if not sol_id:
                raise ResearchInputValidationError("An approved solution design is required to generate architectures.")
            snap = bundle.snapshot
            snapshot_context = {
                "snapshot_id": bundle.finalized_snapshot_id,
                "snapshot_digest": bundle.snapshot_digest,
                "gap_version_id": bundle.gap_version_id,
                "gap_version_number": bundle.gap_version_number,
                "research_gap_id": bundle.gap_id,
                "development_workspace_id": ws["id"],
                "title": snap["title"],
                "description": snap["description"],
                "research_question": snap.get("research_question") or "",
                "primary_dimension": snap.get("primary_dimension") or "general",
                "originating_papers": list(snap.get("originating_papers") or [])[:10],
                "supporting_evidence": list(snap.get("supporting_evidence") or [])[:8],
                "contradicting_evidence": list(snap.get("contradicting_evidence") or [])[:8],
                "known_limitations": list(snap.get("known_limitations") or [])[:8],
            }
            effective_methodology_id = (
                methodology_id
                if methodology_id is not None
                else (
                    ws.get("selected_methodology_id")
                    if sol_id == ws.get("selected_solution_id")
                    else None
                )
            )
            created_items = svc.generate_candidates(
                owner_id=owner_id,
                solution_id=sol_id,
                methodology_id=effective_methodology_id,
                dataset_version_id=dataset_version_id or ws.get("selected_dataset_version_id"),
                environment_id=environment_id or ws.get("selected_environment_id"),
                snapshot_context=snapshot_context,
                domain_id=domain_id,
                framework=framework,
                strategies=strategies,
                count=count,
                strict_validation=True,
            )
        else:
            if not architecture_spec:
                raise ResearchInputValidationError("architecture_spec is required for manual model design.")
            item = svc.create_model_design(
                owner_id=owner_id,
                project_id=bundle.project_id,
                spec_data=architecture_spec,
                dataset_version_id=dataset_version_id or ws.get("selected_dataset_version_id"),
                environment_id=environment_id or ws.get("selected_environment_id"),
                review_status="proposed",
                require_approvals=True,
            )
            created_items = [item]

        for item in created_items:
            self.repo.stamp_provenance(
                owner_id=owner_id,
                model_cls=ModelDesign,
                record_id=item["id"],
                bundle=bundle,
                workspace_id=ws["id"],
            )
            item["research_gap_id"] = bundle.gap_id
            item["finalized_snapshot_id"] = bundle.finalized_snapshot_id
            item["snapshot_digest"] = bundle.snapshot_digest
            item["development_workspace_id"] = ws["id"]

        hydrated = self.repo.update_workspace_state(
            owner_id,
            ws["id"],
            stage_statuses_patch={"architecture": "in_progress"},
            history_entry=self._history(
                "architecture_designed",
                from_stage=ws["current_stage"],
                to_stage="architecture",
                actor=owner_id,
                note=f"Created {len(created_items)} model architecture design(s).",
            ),
        )
        return {"model_designs": created_items, "workspace": hydrated}

    def review_architecture(
        self,
        owner_id: str,
        workspace_id: str,
        model_design_id: str,
        *,
        status: str,
        review_notes: str = "",
    ) -> dict[str, Any]:
        ws, bundle = self._require_eligible_for_workspace(owner_id, workspace_id)
        design = self.model_repo.get_model_design(owner_id, model_design_id)
        if design is None or design["project_id"] != bundle.project_id:
            raise AnalysisNotFoundError("Model design was not found in this workspace.")

        updated = ModelDesignService(self.model_repo).review_model_design(
            owner_id=owner_id,
            model_design_id=model_design_id,
            status=status,
            review_notes=review_notes,
        )
        selected_updates: dict[str, str | None] = {}
        stage_patch: dict[str, str] = {}
        next_stage: str | None = None
        if updated.get("review_status") == "approved":
            vers = self.model_repo.list_versions(owner_id, updated["id"])
            latest_arch_ver_id = vers[-1]["id"] if vers else updated.get("latest_version_id")
            updated = {**updated, "latest_version_id": latest_arch_ver_id}
            selected_updates["selected_model_design_id"] = updated["id"]
            selected_updates["selected_architecture_version_id"] = latest_arch_ver_id
            stage_patch["architecture"] = "completed"
            if (ws.get("stage_statuses") or {}).get("experiment_planning") in {None, "not_started"}:
                stage_patch["experiment_planning"] = "in_progress"
            if ws["current_stage"] == "architecture":
                next_stage = "experiment_planning"

        hydrated = self.repo.update_workspace_state(
            owner_id,
            ws["id"],
            current_stage=next_stage,
            stage_statuses_patch=stage_patch or None,
            selected_updates=selected_updates or None,
            history_entry=self._history(
                "architecture_reviewed",
                from_stage=ws["current_stage"],
                to_stage=next_stage or "architecture",
                actor=owner_id,
                note=f"Architecture '{updated.get('model_name') or updated.get('name') or model_design_id}' status={updated['review_status']}.",
            ),
        )
        return {"model_design": updated, "workspace": hydrated}

    # ---- Stage 5: Experiment Planning (Dataset, Split, Environment) ----
    def save_experiment_plan(
        self,
        owner_id: str,
        workspace_id: str,
        *,
        dataset_version_id: str | None = None,
        dataset_split_id: str | None = None,
        environment_id: str,
        mark_completed: bool = True,
    ) -> dict[str, Any]:
        """Bind the dataset, split and computer to the workspace.

        Locking the plan (mark_completed) needs all three. Without it, the
        computer can be saved on its own, so the generated code can be
        test-run on synthetic data before a dataset exists.
        """
        ws, bundle = self._require_eligible_for_workspace(owner_id, workspace_id)
        if mark_completed and not (dataset_version_id and dataset_split_id):
            raise ResearchInputValidationError("Locking the experiment plan needs a dataset version and a split.")
        if bool(dataset_version_id) != bool(dataset_split_id):
            raise ResearchInputValidationError("Choose both a dataset version and a split, or neither.")

        # Verify approved model architecture linkage before locking Stage 5.
        model_design_id = ws.get("selected_model_design_id")
        if model_design_id:
            design = self.model_repo.get_model_design(owner_id, str(model_design_id))
            if design is None or design["project_id"] != bundle.project_id:
                raise AnalysisNotFoundError("Selected model architecture was not found in this project.")
            if design.get("review_status") != "approved":
                raise ResearchInputValidationError(
                    "Selected model architecture must be approved before locking the experiment plan."
                )

        dver = split = None
        if dataset_version_id:
            # Verify immutable dataset version belongs to this project.
            dver = self.dataset_repo.get_version(owner_id, dataset_version_id)
            if dver is None or dver["project_id"] != bundle.project_id:
                raise AnalysisNotFoundError("Dataset version was not found in this project.")

            # Verify split belongs to the selected version, is approved, and passed leakage checks.
            split = self.dataset_repo.get_split(owner_id, dataset_split_id)
            if split is None or split["project_id"] != bundle.project_id or split["version_id"] != dver["id"]:
                raise ResearchInputValidationError("Dataset split does not belong to the selected dataset version.")
            if split.get("status") != "approved":
                raise ResearchInputValidationError(
                    "Dataset split must be approved before locking the experiment plan."
                )
            if split.get("leakage_check_passed") is not True:
                raise ResearchInputValidationError(
                    "Dataset split failed leakage checks and cannot be used in an experiment plan."
                )

        # Verify compute environment ownership/project scope and explicit validation policy.
        env = self.env_repo.get(owner_id, environment_id)
        if (
            env is None
            or env.get("owner_id") != owner_id
            or (env.get("project_id") and env["project_id"] != bundle.project_id)
        ):
            raise AnalysisNotFoundError("Research environment was not found for this project.")

        env_status = str(env.get("validation_status") or "").strip().lower()
        if env_status not in {"valid", "valid_with_warnings"}:
            env_report = env.get("validation_report") or {}
            env_errors = env_report.get("errors") or []
            err_hint = f" ({len(env_errors)} blocking error(s))" if env_errors else ""
            raise ResearchInputValidationError(
                f"Research environment validation status '{env_status or 'unknown'}' is not eligible{err_hint}. "
                "Resolve validation errors and re-validate before locking the experiment plan."
            )
        warning_count = len((env.get("validation_report") or {}).get("warnings") or [])

        # Record previous selection clearly if overwriting an existing bound/completed plan.
        prev_selection = {
            "dataset_version_id": ws.get("selected_dataset_version_id"),
            "dataset_split_id": ws.get("selected_dataset_split_id"),
            "environment_id": ws.get("selected_environment_id"),
            "model_design_id": model_design_id,
        }
        was_bound = any(
            prev_selection.get(k) for k in ("dataset_version_id", "dataset_split_id", "environment_id")
        )
        new_dver_id = dver["id"] if dver is not None else prev_selection["dataset_version_id"]
        new_split_id = split["id"] if split is not None else prev_selection["dataset_split_id"]
        changed = (
            prev_selection["dataset_version_id"] != new_dver_id
            or prev_selection["dataset_split_id"] != new_split_id
            or prev_selection["environment_id"] != env["id"]
        )
        action = "experiment_plan_updated" if (was_bound and changed) else "experiment_plan_saved"

        already_locked = (ws.get("stage_statuses") or {}).get("experiment_planning") == "completed"
        stage_patch: dict[str, str] = {
            # Changing only the computer must not unlock a plan that was already locked.
            "experiment_planning": "completed" if (mark_completed or already_locked) else "in_progress"
        }
        next_stage: str | None = None
        if mark_completed:
            if (ws.get("stage_statuses") or {}).get("implementation") in {None, "not_started"}:
                stage_patch["implementation"] = "in_progress"
            if ws["current_stage"] == "experiment_planning":
                next_stage = "implementation"

        selected_updates: dict[str, Any] = {"selected_environment_id": env["id"]}
        warn_suffix = f" ({warning_count} env warning(s))" if env_status == "valid_with_warnings" else ""
        if dver is not None and split is not None:
            selected_updates["selected_dataset_version_id"] = dver["id"]
            selected_updates["selected_dataset_split_id"] = split["id"]
            note = (
                f"Bound dataset v{dver['version_number']} ({dver['id']}), "
                f"split '{split['name']}' ({split['id']}), "
                f"env '{env['environment_name']}' ({env['id']}, status={env_status}{warn_suffix})"
                + (f", model {model_design_id}" if model_design_id else "")
                + "."
            )
        else:
            note = f"Chose computer '{env['environment_name']}' ({env['id']}, status={env_status}{warn_suffix})."
        history_entry = self._history(
            action,
            from_stage=ws["current_stage"],
            to_stage=next_stage or "experiment_planning",
            actor=owner_id,
            note=note,
        )
        history_entry["bindings"] = {
            "dataset_version_id": new_dver_id,
            "dataset_split_id": new_split_id,
            "environment_id": env["id"],
            "model_design_id": model_design_id,
            "environment_validation_status": env_status,
            "environment_warning_count": warning_count,
        }
        if was_bound and changed:
            history_entry["previous_bindings"] = prev_selection

        hydrated = self.repo.update_workspace_state(
            owner_id,
            ws["id"],
            current_stage=next_stage,
            stage_statuses_patch=stage_patch,
            selected_updates=selected_updates,
            history_entry=history_entry,
        )
        return {"workspace": hydrated}

    # ---- Stage 6: Code Generation & Workspace Approval ----
    def generate_code(
        self,
        owner_id: str,
        workspace_id: str,
        model_design_id: str,
        *,
        project_name: str | None = None,
        dataset_split_id: str | None = None,
        framework_version: str | None = None,
        task_type: str | None = None,
    ) -> dict[str, Any]:
        ws, bundle = self._require_eligible_for_workspace(owner_id, workspace_id)
        design = self.model_repo.get_model_design(owner_id, model_design_id)
        if design is None or design["project_id"] != bundle.project_id:
            raise AnalysisNotFoundError("Model design was not found in this workspace.")

        svc = CodeGenerationService(
            self.code_repo,
            workspace_manager=self.workspace_manager or CodeWorkspaceProjectManager(),
            provider=self.provider,
        )
        gen_result = svc.generate_from_approved_model(
            owner_id=owner_id,
            model_design_id=model_design_id,
            project_name=project_name,
            dataset_version_id=ws.get("selected_dataset_version_id"),
            dataset_split_id=dataset_split_id or ws.get("selected_dataset_split_id"),
            framework_version=framework_version,
            task_type=task_type,
        )
        cp = gen_result.get("code_project", gen_result) if isinstance(gen_result, dict) else gen_result
        ver = gen_result.get("version") or {} if isinstance(gen_result, dict) else {}
        ver_id = ver.get("id") or cp.get("latest_version_id") or cp.get("current_version_id")

        self.repo.stamp_provenance(
            owner_id=owner_id,
            model_cls=ResearchCodeProject,
            record_id=cp["id"],
            bundle=bundle,
            workspace_id=ws["id"],
        )
        cp = {
            **cp,
            "research_gap_id": bundle.gap_id,
            "finalized_snapshot_id": bundle.finalized_snapshot_id,
            "snapshot_digest": bundle.snapshot_digest,
            "development_workspace_id": ws["id"],
            "latest_version_id": ver_id,
        }
        hydrated = self.repo.update_workspace_state(
            owner_id,
            ws["id"],
            stage_statuses_patch={"implementation": "in_progress"},
            selected_updates={
                "selected_code_project_id": cp["id"],
                "selected_code_version_id": ver_id,
            },
            history_entry=self._history(
                "code_generated",
                from_stage=ws["current_stage"],
                to_stage="implementation",
                actor=owner_id,
                note=f"Generated {cp['framework']} code project '{cp['name']}'.",
            ),
        )
        return {"code_project": cp, "version": ver, "workspace": hydrated}

    def approve_code_project(
        self,
        owner_id: str,
        workspace_id: str,
        code_project_id: str,
        *,
        review_notes: str = "",
    ) -> dict[str, Any]:
        ws, bundle = self._require_eligible_for_workspace(owner_id, workspace_id)
        cp = self.code_repo.get_code_project(owner_id, code_project_id)
        if cp is None or cp["project_id"] != bundle.project_id:
            raise AnalysisNotFoundError("Research code project was not found in this workspace.")

        approved = CodeGenerationService(
            self.code_repo,
            workspace_manager=self.workspace_manager or CodeWorkspaceProjectManager(),
        ).approve_code_project(
            owner_id=owner_id,
            code_project_id=code_project_id,
            review_notes=review_notes,
        )
        ver_list = self.code_repo.list_versions(owner_id, approved["id"])
        latest_ver_id = (
            ver_list[-1]["id"]
            if ver_list
            else approved.get("latest_version_id") or ws.get("selected_code_version_id")
        )
        stage_patch: dict[str, str] = {"implementation": "completed"}
        next_stage: str | None = None
        if (ws.get("stage_statuses") or {}).get("evaluation") in {None, "not_started"}:
            stage_patch["evaluation"] = "in_progress"
        if ws["current_stage"] == "implementation":
            next_stage = "evaluation"

        hydrated = self.repo.update_workspace_state(
            owner_id,
            ws["id"],
            current_stage=next_stage,
            stage_statuses_patch=stage_patch,
            selected_updates={
                "selected_code_project_id": approved["id"],
                "selected_code_version_id": latest_ver_id,
            },
            history_entry=self._history(
                "code_approved",
                from_stage=ws["current_stage"],
                to_stage=next_stage or "implementation",
                actor=owner_id,
                note=f"Approved code project '{approved['name']}'.",
            ),
        )
        return {"code_project": approved, "workspace": hydrated}

    # ---- Stage 7: Experiment Execution & Evaluation ----
    def create_experiment(
        self,
        owner_id: str,
        workspace_id: str,
        payload: ExperimentCreateInput,
    ) -> dict[str, Any]:
        ws, bundle = self._require_eligible_for_workspace(owner_id, workspace_id)
        exp = ExperimentRegistry(self.exp_repo).experiments.create_experiment(
            owner_id=owner_id,
            project_id=bundle.project_id,
            payload=payload,
        )
        self.repo.stamp_provenance(
            owner_id=owner_id,
            model_cls=ResearchExperiment,
            record_id=exp["id"],
            bundle=bundle,
            workspace_id=ws["id"],
        )
        exp = {
            **exp,
            "research_gap_id": bundle.gap_id,
            "finalized_snapshot_id": bundle.finalized_snapshot_id,
            "snapshot_digest": bundle.snapshot_digest,
            "development_workspace_id": ws["id"],
        }
        hydrated = self.repo.update_workspace_state(
            owner_id,
            ws["id"],
            stage_statuses_patch={"evaluation": "in_progress"},
            selected_updates={"selected_experiment_id": exp["id"]},
            history_entry=self._history(
                "experiment_created",
                from_stage=ws["current_stage"],
                to_stage="evaluation",
                actor=owner_id,
                note=f"Created experiment '{exp['name']}'.",
            ),
        )
        return {"experiment": exp, "workspace": hydrated}

    def submit_experiment_run(
        self,
        owner_id: str,
        workspace_id: str,
        experiment_id: str,
        payload: ExperimentRunSubmitInput,
    ) -> dict[str, Any]:
        """Dispatch run into Phase 6 durable execution queue (never executes inside FastAPI)."""
        ws, bundle = self._require_eligible_for_workspace(owner_id, workspace_id)
        exp = self.exp_repo.get_experiment(owner_id, experiment_id)
        if exp is None or exp["project_id"] != bundle.project_id:
            raise AnalysisNotFoundError("Experiment was not found in this workspace.")

        exec_mgr = ExecutionJobManager(repository=self.exec_repo)
        run = ExperimentRegistry(self.exp_repo, execution_manager=exec_mgr).runs.submit_run(
            owner_id=owner_id,
            experiment_id=experiment_id,
            payload=payload,
        )
        hydrated = self.repo.update_workspace_state(
            owner_id,
            ws["id"],
            stage_statuses_patch={"evaluation": "in_progress"},
            selected_updates={
                "selected_experiment_id": experiment_id,
                "selected_experiment_run_id": run["id"],
            },
            history_entry=self._history(
                "experiment_run_submitted",
                from_stage=ws["current_stage"],
                to_stage="evaluation",
                actor=owner_id,
                note=f"Dispatched sandboxed run {run['id']} via durable queue.",
            ),
        )
        return {"run": run, "workspace": hydrated}

    def evaluate_run(
        self,
        owner_id: str,
        workspace_id: str,
        run_id: str,
        payload: EvaluationCreateInput,
    ) -> dict[str, Any]:
        ws, bundle = self._require_eligible_for_workspace(owner_id, workspace_id)
        exec_mgr = ExecutionJobManager(repository=self.exec_repo)
        evaluation = EvaluationRegistry(self.eval_repo, execution_manager=exec_mgr).evaluations.evaluate_run(
            owner_id=owner_id,
            run_id=run_id,
            payload=payload,
        )
        if evaluation["project_id"] != bundle.project_id:
            raise ResearchInputValidationError("Evaluation does not belong to this workspace's project.")

        hydrated = self.repo.update_workspace_state(
            owner_id,
            ws["id"],
            stage_statuses_patch={"evaluation": "completed"},
            selected_updates={"selected_evaluation_id": evaluation["id"]},
            history_entry=self._history(
                "evaluation_recorded",
                from_stage=ws["current_stage"],
                to_stage="evaluation",
                actor=owner_id,
                note=f"Evaluated run {run_id} on split '{evaluation['split_name']}'.",
            ),
        )
        return {"evaluation": evaluation, "workspace": hydrated}
