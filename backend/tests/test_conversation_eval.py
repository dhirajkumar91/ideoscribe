"""The example conversations: every case the rules must handle, without the AI model.

The cases that need the model are run by scripts/eval_conversations.py.
"""

from __future__ import annotations

from datetime import date

import pytest

from conversation.evaluation import load_cases, problems
from conversation.turn_planner import TurnPlan, plan_turn

TODAY = date(2026, 12, 29)
CASES = load_cases()
RULE_CASES = [case for case in CASES if case.rules]


def test_the_case_file_is_well_formed():
    assert len(CASES) >= 25
    assert len(RULE_CASES) >= 15
    kinds = {case.expect.get("kind") for case in CASES}
    assert kinds == {"search", "papers", "chat"}


@pytest.mark.parametrize("case", RULE_CASES, ids=[case.id for case in RULE_CASES])
def test_the_rules_understand(case):
    plan = plan_turn(case.message, case.history, allow_model=False, today=TODAY)
    assert problems(plan, case.expect) == []


def test_a_wrong_plan_is_reported():
    plan = TurnPlan("search", "machine learning", "x", "rules", {"year_from": 2020}, papers=[])
    assert problems(plan, {"kind": "papers", "query_has": ["speech"], "query_lacks": ["machine"],
                           "filters": {}, "papers": [1], "follow_up": True}) == [
        "kind 'search', expected 'papers'",
        "query 'machine learning' lacks 'speech'",
        "query 'machine learning' should not contain 'machine'",
        "filters {'year_from': 2020}, expected {}",
        "papers [], expected [1]",
        "follow_up False, expected True",
    ]
