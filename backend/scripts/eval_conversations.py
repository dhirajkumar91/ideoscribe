"""Run the example research-chat conversations against the real AI model.

Every case in conversation/eval_conversations.json is planned the way the
chat plans a turn (rules first, then the model), checked, and timed. Use it
after changing the planner prompt, the model, or the rules.

    python scripts/eval_conversations.py                 # every case
    python scripts/eval_conversations.py --only compare-hash --only simpler
    python scripts/eval_conversations.py --rules-only    # no model, no cost
    python scripts/eval_conversations.py --min-pass 0.9  # exit 1 below 90%

Each case that reaches the model is one small AI call (about 30 in all).
"""

import argparse
import statistics
import sys
import time
from datetime import date
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(BACKEND_DIR / ".env")

from conversation.evaluation import load_cases, problems  # noqa: E402
from conversation.turn_planner import MODEL_TIMEOUT_SECONDS, plan_turn  # noqa: E402


def _percentile(values, share):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(share * (len(ordered) - 1))))]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", action="append", default=[], help="run only this case id (repeatable)")
    parser.add_argument("--rules-only", action="store_true", help="plan without the model")
    parser.add_argument("--min-pass", type=float, default=0.9, help="lowest acceptable share of passing cases")
    args = parser.parse_args(argv)

    cases = load_cases()
    if args.only:
        unknown = set(args.only) - {case.id for case in cases}
        if unknown:
            parser.error(f"unknown case id(s): {', '.join(sorted(unknown))}")
        cases = [case for case in cases if case.id in args.only]

    today = date.today()
    rows = []
    for case in cases:
        started = time.perf_counter()
        plan = plan_turn(case.message, case.history, allow_model=not args.rules_only, today=today)
        seconds = time.perf_counter() - started
        found = problems(plan, case.expect)
        rows.append((case, plan, seconds, found))
        mark = "ok  " if not found else "FAIL"
        print(f"{mark} {case.id:<30} {plan.method:<8} {seconds:5.1f}s  {plan.kind:<6} {plan.query!r}"
              + (f" papers={plan.papers}" if plan.kind == "papers" else "")
              + (f" filters={plan.filters}" if plan.filters else ""))
        for problem in found:
            print(f"     - {problem}")

    if not rows:
        return 0
    passed = sum(1 for *_, found in rows if not found)
    share = passed / len(rows)
    print()
    print(f"Passed {passed}/{len(rows)} ({share:.0%})")
    for kind in ("search", "papers", "chat"):
        group = [found for case, _, _, found in rows if case.expect.get("kind") == kind]
        if group:
            print(f"  {kind:<7} {sum(1 for found in group if not found)}/{len(group)}")
    rule_cases = [found for case, _, _, found in rows if case.rules]
    model_cases = [found for case, _, _, found in rows if not case.rules]
    if rule_cases:
        print(f"  cases the rules handle      {sum(1 for f in rule_cases if not f)}/{len(rule_cases)}")
    if model_cases:
        print(f"  cases that need the model   {sum(1 for f in model_cases if not f)}/{len(model_cases)}")

    asked = [seconds for _, plan, seconds, _ in rows if plan.method in ("model", "fallback") and seconds > 0.05]
    fell_back = sum(1 for _, plan, seconds, _ in rows if plan.method == "fallback" and seconds > 0.05)
    if asked and not args.rules_only:
        print()
        print(f"Model turns: {len(asked)}  median {statistics.median(asked):.1f}s  "
              f"p95 {_percentile(asked, 0.95):.1f}s  max {max(asked):.1f}s  (limit {MODEL_TIMEOUT_SECONDS:g}s)")
        if fell_back:
            print(f"  {fell_back} fell back to the rules (model slow, failing or unusable)")

    if share < args.min_pass:
        print(f"\nBelow the minimum pass rate of {args.min_pass:.0%}.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
