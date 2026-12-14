"""Injected research capability registry used by agent graphs."""

from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import Any, Callable


def _json_type_for_annotation(annotation: Any) -> str:
    if annotation is int:
        return "integer"
    if annotation is float:
        return "number"
    if annotation is bool:
        return "boolean"
    if annotation in (list, tuple, set):
        return "array"
    if annotation is dict:
        return "object"
    origin = getattr(annotation, "__origin__", None)
    if origin in (list, tuple, set):
        return "array"
    if origin is dict:
        return "object"
    return "string"


def _infer_parameters(handler: Callable[..., Any]) -> dict[str, Any]:
    properties: dict[str, dict[str, Any]] = {}
    required: list[str] = []
    try:
        signature = inspect.signature(handler)
    except (TypeError, ValueError):
        return {"type": "object", "properties": {}, "required": []}

    for name, param in signature.parameters.items():
        if param.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD):
            continue
        json_type = _json_type_for_annotation(param.annotation)
        prop: dict[str, Any] = {"type": json_type}
        if json_type == "array":
            prop["items"] = {"type": "string"}
        properties[name] = prop
        if param.default is inspect.Parameter.empty:
            required.append(name)

    return {"type": "object", "properties": properties, "required": required}


@dataclass(frozen=True)
class ResearchTool:
    name: str
    description: str
    handler: Callable[..., Any]
    parameters: dict[str, Any] | None = None

    def parameter_schema(self) -> dict[str, Any]:
        if isinstance(self.parameters, dict):
            return {
                "type": "object",
                "properties": dict(self.parameters.get("properties") or {}),
                "required": list(self.parameters.get("required") or []),
            }
        return _infer_parameters(self.handler)


class ResearchToolRegistry:
    def __init__(self, tools: list[ResearchTool] | None = None):
        self._tools = {tool.name: tool for tool in tools or []}

    def register(self, tool: ResearchTool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Research tool already registered: {tool.name}")
        self._tools[tool.name] = tool

    def get(self, name: str) -> ResearchTool | None:
        return self._tools.get(name)

    def descriptions(self) -> list[dict[str, Any]]:
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.parameter_schema(),
            }
            for tool in self._tools.values()
        ]

    def merged_argument_properties(self) -> dict[str, dict[str, Any]]:
        """Collect all parameter property schemas across registered tools."""
        merged: dict[str, dict[str, Any]] = {}
        for tool in self._tools.values():
            props = tool.parameter_schema().get("properties") or {}
            for key, schema in props.items():
                if not isinstance(schema, dict):
                    continue
                if key not in merged:
                    merged[key] = dict(schema)
                else:
                    # Combine descriptions if different tools reuse a parameter name.
                    existing_desc = merged[key].get("description", "")
                    next_desc = schema.get("description", "")
                    if next_desc and next_desc not in existing_desc:
                        merged[key] = {
                            **merged[key],
                            "description": f"{existing_desc}; {next_desc}".strip("; "),
                        }
        return merged
