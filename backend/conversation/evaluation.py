"""The example conversations in eval_conversations.json, and how a turn plan is checked against them.

tests/test_conversation_eval.py runs the cases the rules must handle on their
own; scripts/eval_conversations.py runs every case with the real model.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from conversation.turn_planner import HistoryTurn, TurnPlan

CASES_FILE = Path(__file__).with_name("eval_conversations.json")


@dataclass
class Case:
    id: str
    message: str
    history: list[HistoryTurn]
    expect: dict[str, Any]
    rules: bool


def load_cases(path: Path = CASES_FILE) -> list[Case]:
    data = json.loads(path.read_text(encoding="utf-8"))
    histories = data.get("histories") or {}
    cases = []
    for raw in data["cases"]:
        name = raw.get("history")
        if name is not None and name not in histories:
            raise ValueError(f"case {raw['id']}: unknown history {name!r}")
        turns = [
            HistoryTurn(
                message=turn["message"],
                searched_for=turn["searched_for"],
                titles=list(turn.get("titles") or []),
                filters=dict(turn.get("filters") or {}),
                id=f"{raw['id']}-turn-{index}",
                numbers=list(turn.get("numbers") or []),
            )
            for index, turn in enumerate(histories.get(name) or [], start=1)
        ]
        cases.append(Case(raw["id"], raw["message"], turns, raw["expect"], bool(raw.get("rules"))))
    ids = [case.id for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("case ids must be unique")
    return cases


def problems(plan: TurnPlan, expect: dict[str, Any]) -> list[str]:
    """What the plan got wrong ([] when it matches every expectation)."""
    found = []
    if "kind" in expect and plan.kind != expect["kind"]:
        found.append(f"kind {plan.kind!r}, expected {expect['kind']!r}")
    query = (plan.query or "").lower()
    for text in expect.get("query_has") or []:
        if text.lower() not in query:
            found.append(f"query {plan.query!r} lacks {text!r}")
    for text in expect.get("query_lacks") or []:
        if text.lower() in query:
            found.append(f"query {plan.query!r} should not contain {text!r}")
    if "filters" in expect and (plan.filters or {}) != expect["filters"]:
        found.append(f"filters {plan.filters!r}, expected {expect['filters']!r}")
    if "papers" in expect and list(plan.papers or []) != expect["papers"]:
        found.append(f"papers {plan.papers!r}, expected {expect['papers']!r}")
    if "follow_up" in expect and bool(plan.follow_up) != expect["follow_up"]:
        found.append(f"follow_up {plan.follow_up!r}, expected {expect['follow_up']!r}")
    return found
