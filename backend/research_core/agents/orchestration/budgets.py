"""Execution budgets and infinite-loop prevention for hierarchical LangGraph supervisors."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class BudgetLimits:
    max_depth: int = 4
    max_iterations: int = 12
    max_tool_calls: int = 20
    max_retries: int = 2
    task_timeout_seconds: float = 300.0
    max_tokens: int = 100000
    max_requests: int = 30

    @classmethod
    def from_settings(cls) -> "BudgetLimits":
        from research_core.config import PlatformSettings

        s = PlatformSettings.from_env()
        return cls(
            max_depth=s.agents.max_depth,
            max_iterations=s.agents.max_iterations,
            max_tool_calls=s.agents.max_tool_calls,
            max_retries=s.agents.max_retries,
            task_timeout_seconds=s.agents.task_timeout_seconds,
            max_tokens=s.gateway.max_task_token_budget,
            max_requests=s.gateway.max_task_requests,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_depth": self.max_depth,
            "max_iterations": self.max_iterations,
            "max_tool_calls": self.max_tool_calls,
            "max_retries": self.max_retries,
            "task_timeout_seconds": self.task_timeout_seconds,
            "max_tokens": self.max_tokens,
            "max_requests": self.max_requests,
        }


def check_execution_budget(
    *,
    iterations: int,
    tool_calls: int = 0,
    tokens_used: int = 0,
    requests_used: int = 0,
    started_monotonic: float | None = None,
    limits: BudgetLimits | None = None,
) -> tuple[bool, str | None]:
    """Return (within_budget, reason_if_exceeded)."""
    lim = limits or BudgetLimits.from_settings()
    if iterations >= lim.max_iterations:
        return False, f"Reached maximum node transitions ({lim.max_iterations})."
    if tool_calls >= lim.max_tool_calls:
        return False, f"Reached maximum tool calls ({lim.max_tool_calls})."
    if tokens_used > lim.max_tokens:
        return False, f"Exceeded task token budget ({tokens_used} > {lim.max_tokens})."
    if requests_used >= lim.max_requests:
        return False, f"Reached maximum model requests ({lim.max_requests})."
    if started_monotonic is not None and (time.monotonic() - started_monotonic) > lim.task_timeout_seconds:
        return False, f"Exceeded execution deadline ({lim.task_timeout_seconds}s)."
    return True, None
