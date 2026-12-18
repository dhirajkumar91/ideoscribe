"""Experiment lineage tracking with same-project validation and DAG cycle rejection."""

from __future__ import annotations

from typing import Any

from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.schemas.experiment_tracking import ExperimentLineageInput


class ExperimentLineageService:
    def __init__(self, repository: Any) -> None:
        self._repo = repository

    def list_lineage(self, owner_id: str, experiment_id: str) -> dict[str, Any]:
        exp = self._repo.get_experiment(owner_id, experiment_id)
        if exp is None:
            raise AnalysisNotFoundError(f"Experiment '{experiment_id}' not found.")
        edges = self._repo.list_lineage_edges(owner_id, exp["project_id"])
        parents = [e for e in edges if e["child_experiment_id"] == experiment_id]
        children = [e for e in edges if e["parent_experiment_id"] == experiment_id]
        return {
            "experiment_id": experiment_id,
            "parents": parents,
            "children": children,
            "project_edges": edges,
        }

    def add_lineage_edge(
        self,
        *,
        owner_id: str,
        child_experiment_id: str,
        payload: ExperimentLineageInput,
    ) -> dict[str, Any]:
        child = self._repo.get_experiment(owner_id, child_experiment_id)
        if child is None:
            raise AnalysisNotFoundError(f"Experiment '{child_experiment_id}' not found.")

        parent = self._repo.get_experiment(owner_id, payload.parent_experiment_id)
        if parent is None:
            raise AnalysisNotFoundError(f"Parent experiment '{payload.parent_experiment_id}' not found.")

        if parent["project_id"] != child["project_id"]:
            raise ResearchInputValidationError(
                "Cross-project lineage links are forbidden; parent and child must belong to the same project."
            )
        if parent["id"] == child["id"]:
            raise ResearchInputValidationError("An experiment cannot be its own parent (self-cycle).")

        # Detect indirect cycle: starting from parent, can we already reach child via ancestors?
        edges = self._repo.list_lineage_edges(owner_id, child["project_id"])
        ancestors_of_parent: dict[str, list[str]] = {}
        for edge in edges:
            ancestors_of_parent.setdefault(edge["child_experiment_id"], []).append(edge["parent_experiment_id"])

        visited: set[str] = set()
        stack = [parent["id"]]
        while stack:
            node = stack.pop()
            if node == child["id"]:
                raise ResearchInputValidationError(
                    "Adding this lineage edge would introduce a cycle in the experiment DAG."
                )
            if node in visited:
                continue
            visited.add(node)
            stack.extend(ancestors_of_parent.get(node, []))

        return self._repo.create_lineage_edge({
            "owner_id": owner_id,
            "project_id": child["project_id"],
            "parent_experiment_id": parent["id"],
            "child_experiment_id": child["id"],
            "relationship_type": payload.relationship_type,
            "rationale": payload.rationale,
        })
