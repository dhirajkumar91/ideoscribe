"""Typed state contract for the bounded research ReAct agent."""

from typing import Any, TypedDict


class ResearchAgentState(TypedDict, total=False):
    user_message: str
    history: list[dict[str, str]]
    context: dict[str, Any]
    observations: list[dict[str, Any]]
    events: list[dict[str, Any]]
    action: str
    tool_name: str
    tool_arguments: dict[str, Any]
    answer: str
    iterations: int
    status: str

