"""Typed LangGraph orchestration state schema with parallel-safe reducers."""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict


def _merge_dicts(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    out = dict(left or {})
    if right:
        out.update(right)
    return out


class OrchestrationState(TypedDict, total=False):
    task_id: str
    correlation_id: str
    user_id: str
    project_id: str | None

    intent: str
    domain: str

    input_payload: dict[str, Any]
    context_package_id: str | None
    context_package_version: int | None
    context_snapshot_digest: str | None
    context_package: dict[str, Any]

    selected_supervisor: str | None
    selected_agents: Annotated[list[str], operator.add]

    execution_plan: list[dict[str, Any]]
    completed_steps: Annotated[list[str], operator.add]
    failed_steps: Annotated[list[dict[str, Any]], operator.add]

    paper_ids: list[str]
    analysis_report_ids: Annotated[list[str], operator.add]
    gap_report_id: str | None
    comparison_report_id: str | None

    search_queries: list[str]
    evidence_references: Annotated[list[dict[str, Any]], operator.add]
    citations: Annotated[list[dict[str, Any]], operator.add]

    provider_usage: Annotated[list[dict[str, Any]], operator.add]
    token_budget: dict[str, Any]
    execution_budget: dict[str, Any]

    intermediate_results: Annotated[dict[str, Any], _merge_dicts]
    final_result: dict[str, Any] | None

    approval_required: bool
    approval_status: str | None

    iterations: int
    tool_calls: int
    status: str  # queued | running | completed | partial | failed | cancelled | needs_approval
    errors: Annotated[list[dict[str, Any]], operator.add]
