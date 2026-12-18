"""Typed state contract for the bounded research ReAct agent."""

from typing import Any, TypedDict


class ResearchAgentState(TypedDict, total=False):
    user_message: str
    history: list[dict[str, str]]
    context: dict[str, Any]
    observations: list[dict[str, Any]]
    events: list[dict[str, Any]]
    failed_tool_calls: list[str]
    source_ledger: list[dict[str, Any]]
    web_search_exhausted: bool
    invalid_query_attempts: int
    action: str
    tool_name: str
    tool_arguments: dict[str, Any]
    answer: str
    iterations: int
    status: str
