"""Injected research capability registry used by agent graphs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable


@dataclass(frozen=True)
class ResearchTool:
    name: str
    description: str
    handler: Callable[..., Any]


class ResearchToolRegistry:
    def __init__(self, tools: list[ResearchTool] | None = None):
        self._tools = {tool.name: tool for tool in tools or []}

    def register(self, tool: ResearchTool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Research tool already registered: {tool.name}")
        self._tools[tool.name] = tool

    def get(self, name: str) -> ResearchTool | None:
        return self._tools.get(name)

    def descriptions(self) -> list[dict[str, str]]:
        return [{"name": tool.name, "description": tool.description} for tool in self._tools.values()]

