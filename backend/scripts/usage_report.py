"""Show how many AI tokens the app used, from the ai_usage table.

    python scripts/usage_report.py                  # last 7 days, per action
    python scripts/usage_report.py --days 30
    python scripts/usage_report.py --by step        # or: model, day
    python scripts/usage_report.py --recent 10      # the latest single actions
"""

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(BACKEND_DIR / ".env")

from sqlalchemy import Date, cast, distinct, func, select  # noqa: E402
from sqlalchemy.exc import ProgrammingError  # noqa: E402

from database.models.ai_usage import AIUsage  # noqa: E402

GROUPS = {
    "action": [AIUsage.action],
    "step": [AIUsage.action, AIUsage.step],
    "model": [AIUsage.model],
    "day": [cast(AIUsage.created_at, Date)],
}

TOKEN_SUMS = [
    func.sum(AIUsage.input_tokens),
    func.sum(AIUsage.output_tokens),
    func.sum(AIUsage.thinking_tokens),
    func.sum(AIUsage.total_tokens),
]


def usage_by(session, group, since):
    """Rows of (label, times used, AI calls, input, output, thinking, total,
    average per use, any estimated), largest total first (days: newest first)."""
    columns = GROUPS[group]
    times = func.count(distinct(AIUsage.action_id))
    total = func.sum(AIUsage.total_tokens)
    order = columns[0].desc() if group == "day" else total.desc()
    rows = session.execute(
        select(*columns, times, func.count(), *TOKEN_SUMS, func.bool_or(AIUsage.estimated))
        .where(AIUsage.created_at >= since)
        .group_by(*columns)
        .order_by(order)
    ).all()
    result = []
    for row in rows:
        labels, numbers = row[:len(columns)], row[len(columns):]
        *counts, estimated = numbers
        label = " / ".join(str(value) for value in labels)
        result.append((label, *counts, round(counts[-1] / counts[0]), estimated))
    return result


def recent_actions(session, since, limit):
    """The latest actions: (label, AI calls, input, output, thinking, total, estimated)."""
    started = func.min(AIUsage.created_at)
    rows = session.execute(
        select(started, AIUsage.action, func.count(), *TOKEN_SUMS, func.bool_or(AIUsage.estimated))
        .where(AIUsage.created_at >= since)
        .group_by(AIUsage.action_id, AIUsage.action)
        .order_by(started.desc())
        .limit(limit)
    ).all()
    return [(f"{row[0].astimezone():%Y-%m-%d %H:%M} {row[1]}", *row[2:]) for row in rows]


def format_table(headers, rows):
    """Aligned text table; the last value of each row marks estimates with ~."""
    lines = [headers]
    for *values, estimated in rows:
        cells = [str(values[0]), *(f"{int(value):,}" for value in values[1:])]
        cells[headers.index("Total")] += "~" if estimated else " "
        lines.append(cells)
    widths = [max(len(line[i]) for line in lines) for i in range(len(headers))]
    return "\n".join(
        "  ".join(
            cell.ljust(width) if i == 0 else cell.rjust(width)
            for i, (cell, width) in enumerate(zip(line, widths))
        )
        for line in lines
    )


def build_report(session, days=7, by="action", recent=None):
    since = datetime.now(timezone.utc) - timedelta(days=days)
    if recent:
        headers = ["Action", "AI calls", "Input", "Output", "Thinking", "Total"]
        rows = recent_actions(session, since, recent)
    else:
        headers = [by.capitalize(), "Times used", "AI calls", "Input", "Output", "Thinking", "Total", "Avg per use"]
        rows = usage_by(session, by, since)
    if not rows:
        return f"No AI usage recorded in the last {days} day(s)."
    text = f"AI tokens used in the last {days} day(s)\n\n{format_table(headers, rows)}"
    if any(row[-1] for row in rows):
        text += "\n\n~ includes counts estimated from text length (the provider returned none)"
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument("--by", choices=GROUPS, default="action")
    parser.add_argument("--recent", type=int, metavar="N", help="list the latest N actions")
    args = parser.parse_args()

    from database.session import SessionLocal

    try:
        with SessionLocal() as session:
            print(build_report(session, args.days, args.by, args.recent))
    except ProgrammingError:
        sys.exit("The ai_usage table does not exist yet. Run: python -m alembic upgrade head")


if __name__ == "__main__":
    main()
