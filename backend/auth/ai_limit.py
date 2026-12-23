"""Daily AI limit per person, counted in tokens.

Every AI call is saved in ``ai_usage`` with who caused it (usage_tracking.py).
Features that use AI call ``check_daily_ai_limit`` first; once today's total
has reached the limit they answer 429 until midnight, India time. Searching
and opening saved work stay available.

* AI_DAILY_TOKENS_PER_USER  - each signed-in user; 0 or empty means no limit
* AI_DAILY_TOKENS_PER_GUEST - each IP address that is not signed in; same

Admins are never limited. The check runs before an action starts, so the last
action of the day can go over the limit. Without a working database the check
lets the request through.
"""

import os
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status

import usage_tracking
from database.models.user import ROLE_ADMIN

INDIA_TIME = timezone(timedelta(hours=5, minutes=30))

USER_MESSAGE = (
    "You've used all of today's AI allowance. It starts again at midnight (India time). "
    "You can still search papers and open your saved work."
)
GUEST_MESSAGE = (
    "You've used all of today's free AI allowance. Sign in or create a free account to continue, "
    "or come back after midnight (India time)."
)


def _limit(name):
    value = os.getenv(name, "").strip()
    try:
        return max(0, int(value or 0))
    except ValueError:
        print(f"[AI LIMIT] {name} must be a whole number; no limit is applied.")
        return 0


def _tokens_used(used_by, since):
    from sqlalchemy import func, select

    from database.models.ai_usage import AIUsage
    from database.session import SessionLocal

    with SessionLocal() as session:
        return session.scalar(
            select(func.coalesce(func.sum(AIUsage.total_tokens), 0))
            .where(AIUsage.used_by == used_by, AIUsage.created_at >= since)
        )


def _limit_reached():
    """(message, seconds until midnight) when today's limit is used up, else None."""
    used_by, user = usage_tracking.current_person()
    if used_by is None or (user and user["role"] == ROLE_ADMIN):
        return None
    limit = _limit("AI_DAILY_TOKENS_PER_USER" if user else "AI_DAILY_TOKENS_PER_GUEST")
    if not limit:
        return None

    now = datetime.now(INDIA_TIME)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    try:
        used = _tokens_used(used_by, midnight)
    except Exception as error:  # noqa: BLE001 - counting must not break the app
        print(f"[AI LIMIT] Could not check ({type(error).__name__}); request allowed.")
        return None
    if used < limit:
        return None
    wait = int((midnight + timedelta(days=1) - now).total_seconds()) + 1
    return (USER_MESSAGE if user else GUEST_MESSAGE), wait


def daily_ai_limit_reached():
    return _limit_reached() is not None


def check_daily_ai_limit():
    """Call before starting AI work for the current request; 429 at the limit."""
    reached = _limit_reached()
    if reached:
        message, wait = reached
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=message,
            headers={"Retry-After": str(wait)},
        )
