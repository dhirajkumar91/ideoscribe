"""Evidence-grounded Model Optimization Proposal workflow (separates AI hypotheses from verified results)."""

from __future__ import annotations

from typing import Any

from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.schemas.experiment_tracking import ConfigVersionCreateInput
from research_core.services.evaluation.schemas import OptimizationProposalCreateInput, ProposalDecisionInput


class ModelOptimizationProposalService:
    def __init__(self, repository: Any, *, experiment_service: Any | None = None) -> None:
        self._repo = repository
        self._exp_service = experiment_service

    def create_proposal(
        self,
        *,
        owner_id: str,
        evaluation_id: str,
        payload: OptimizationProposalCreateInput,
        origin: str = "researcher_or_agent_hypothesis",
    ) -> dict[str, Any]:
        ev = self._repo.get_evaluation(owner_id, evaluation_id)
        if ev is None:
            raise AnalysisNotFoundError(f"Evaluation '{evaluation_id}' not found.")

        return self._repo.create_optimization_proposal({
            "owner_id": owner_id,
            "project_id": ev["project_id"],
            "evaluation_id": ev["id"],
            "experiment_id": ev["experiment_id"],
            "run_id": ev["run_id"],
            "architecture_version_id": ev["architecture_version_id"],
            "category": payload.category,
            "title": payload.title,
            "origin": origin,
            "proposed_change": dict(payload.proposed_change),
            "observed_evidence": {
                "evaluation_id": ev["id"],
                "split_name": ev["split_name"],
                **dict(payload.observed_evidence or {}),
            },
            "expected_effect_hypothesis": payload.expected_effect_hypothesis,
            "reasoning": payload.reasoning,
            "estimated_resource_implications": dict(payload.estimated_resource_implications),
            "validation_plan": payload.validation_plan,
            "risks": list(payload.risks),
            "approval_status": "pending",
        })

    def list_for_evaluation(self, owner_id: str, evaluation_id: str) -> list[dict[str, Any]]:
        ev = self._repo.get_evaluation(owner_id, evaluation_id)
        if ev is None:
            raise AnalysisNotFoundError(f"Evaluation '{evaluation_id}' not found.")
        return self._repo.list_proposals_for_evaluation(owner_id, ev["id"])

    def approve_proposal(
        self,
        *,
        owner_id: str,
        proposal_id: str,
        decision: ProposalDecisionInput,
    ) -> dict[str, Any]:
        prop = self._repo.get_optimization_proposal(owner_id, proposal_id)
        if prop is None:
            raise AnalysisNotFoundError(f"Optimization proposal '{proposal_id}' not found.")
        if prop["approval_status"] != "pending":
            raise ResearchInputValidationError(f"Proposal already has decision '{prop['approval_status']}'.")

        new_cfg_ver_id = None
        change = dict(prop.get("proposed_change") or {})
        if decision.create_new_experiment_config and self._exp_service is not None and change:
            exp = self._repo.get_experiment(owner_id, prop["experiment_id"])
            if exp and exp.get("current_config_version_id"):
                base_ver = self._repo.get_config_version(owner_id, exp["id"], exp["current_config_version_id"])
                if base_ver:
                    base_cfg = dict(base_ver["configuration_json"])
                    new_cfg = {**base_cfg, "hyperparameters": {**(base_cfg.get("hyperparameters") or {})}}
                    for k, v in change.items():
                        if k in {"learning_rate", "batch_size", "epoch_count", "optimizer", "random_seed"}:
                            new_cfg[k] = v
                        elif k in {"architecture_modification", "feature_extractor_change", "feature_fusion_change"}:
                            new_cfg["training_config"] = {**(new_cfg.get("training_config") or {}), k: v}
                        else:
                            new_cfg["hyperparameters"][k] = v
                    created_cfg = self._exp_service.create_configuration_version(
                        owner_id=owner_id,
                        experiment_id=exp["id"],
                        payload=ConfigVersionCreateInput(
                            configuration=new_cfg,
                            parent_version_id=base_ver["id"],
                            change_summary=f"Approved optimization proposal '{prop['title']}'",
                        ),
                    )
                    new_cfg_ver_id = created_cfg["id"]

        return self._repo.update_optimization_proposal(
            owner_id,
            proposal_id,
            approval_status="approved",
            review_notes=decision.notes,
            resulting_config_version_id=new_cfg_ver_id,
        )

    def reject_proposal(
        self,
        *,
        owner_id: str,
        proposal_id: str,
        decision: ProposalDecisionInput,
    ) -> dict[str, Any]:
        prop = self._repo.get_optimization_proposal(owner_id, proposal_id)
        if prop is None:
            raise AnalysisNotFoundError(f"Optimization proposal '{proposal_id}' not found.")
        if prop["approval_status"] != "pending":
            raise ResearchInputValidationError(f"Proposal already has decision '{prop['approval_status']}'.")
        return self._repo.update_optimization_proposal(
            owner_id,
            proposal_id,
            approval_status="rejected",
            review_notes=decision.notes,
        )
