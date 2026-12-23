"""
Token usage tracking: one ``ai_usage`` row per AI model call.

Each row says which action caused the call (one search, one processed PDF),
which step it was, and how many tokens it used. View it with::

    python scripts/usage_report.py --days 7

* ``track_action`` names the action. API requests are named automatically
  after their endpoint by :class:`UsageActionMiddleware`.
* ``track_step`` names the step within the action.
* ``set_current_user`` says whose request it is (called at sign-in checks), for
  the daily limit in auth/ai_limit.py. Without it the visitor is a guest.
* ``record_*`` functions are called right after a provider responds.

Recording never fails or noticeably delays the caller: errors are printed and
recording pauses for a minute. Set AI_USAGE_TRACKING=off to disable it.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar

RETRY_AFTER_FAILURE_SECONDS = 60
# Typical for English text; used only when a provider returns no count.
CHARS_PER_TOKEN = 4

_action: ContextVar[dict | None] = ContextVar("ai_usage_action", default=None)
_step: ContextVar[str | None] = ContextVar("ai_usage_step", default=None)
_paused_until = 0.0
# Guests are saved as a scrambled IP address. The key is new at every start and
# never stored, so the address cannot be worked out from the database.
_guest_key = secrets.token_bytes(32)


# --------------------------------------------------
# What the current calls belong to
# --------------------------------------------------


@contextmanager
def track_action(name):
    """Group every AI call made inside this block under one action ID."""
    token = _action.set({"id": uuid.uuid4(), "name": name})
    try:
        yield
    finally:
        _action.reset(token)


@contextmanager
def track_step(name):
    """Label the AI calls made inside this block."""
    token = _step.set(name)
    try:
        yield
    finally:
        _step.reset(token)


class UsageActionMiddleware:
    """Makes each API request one action, named after its endpoint function."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # The endpoint is only known after routing, so keep the scope and
        # read the name when a call is recorded.
        token = _action.set({"id": uuid.uuid4(), "scope": scope})
        try:
            await self.app(scope, receive, send)
        finally:
            _action.reset(token)


def set_current_user(user):
    """Note the signed-in user of the current API request."""
    action = _action.get()
    if action is not None:
        action["user"] = user


def current_person():
    """(ID to count under, user) of the current API request. The user is None
    for a guest; both are None outside a request."""
    action = _action.get() or {}
    user = action.get("user")
    if user:
        return str(user["id"]), user
    client = (action.get("scope") or {}).get("client")
    if not client:
        return None, None
    scrambled = hmac.new(_guest_key, client[0].encode(), hashlib.sha256).hexdigest()
    return f"guest:{scrambled[:32]}", None


def _current_action():
    action = _action.get()
    if action is None:
        return uuid.uuid4(), "other"
    if "name" in action:
        return action["id"], action["name"]
    endpoint = action["scope"].get("endpoint")
    name = getattr(endpoint, "__name__", None) or "other"
    return action["id"], name.removesuffix("_endpoint")


# --------------------------------------------------
# Recording
# --------------------------------------------------


def _count(source, name):
    value = source.get(name) if isinstance(source, dict) else getattr(source, name, None)
    return value if isinstance(value, int) else 0


def record_gemini(response, model, step):
    """Record a Gemini generate_content response (or last stream chunk)."""
    usage = getattr(response, "usage_metadata", None)
    if usage is None:
        return
    record_usage(
        provider="gemini",
        model=model,
        step=step,
        # Content returned by built-in tools (web search) is billed as input.
        input_tokens=_count(usage, "prompt_token_count")
        + _count(usage, "tool_use_prompt_token_count"),
        output_tokens=_count(usage, "candidates_token_count"),
        thinking_tokens=_count(usage, "thoughts_token_count"),
    )


def record_groq(data, model, step):
    """Record a Groq chat completion (parsed JSON body)."""
    usage = data.get("usage") if isinstance(data, dict) else None
    if not isinstance(usage, dict):
        return
    # Groq counts reasoning inside completion_tokens.
    completion = _count(usage, "completion_tokens")
    thinking = min(
        _count(usage.get("completion_tokens_details") or {}, "reasoning_tokens"),
        completion,
    )
    record_usage(
        provider="groq",
        model=model,
        step=step,
        input_tokens=_count(usage, "prompt_tokens"),
        output_tokens=completion - thinking,
        thinking_tokens=thinking,
    )


def record_chat_completion(usage, model, step, provider):
    """Record the ``usage`` object of an OpenAI-style chat completion
    (an object from the SDK, or parsed JSON)."""
    if not usage:
        return
    # Reasoning is counted inside completion_tokens.
    completion = _count(usage, "completion_tokens")
    details = (
        usage.get("completion_tokens_details") if isinstance(usage, dict)
        else getattr(usage, "completion_tokens_details", None)
    )
    thinking = min(_count(details, "reasoning_tokens"), completion)
    record_usage(
        provider=provider,
        model=model,
        step=step,
        input_tokens=_count(usage, "prompt_tokens"),
        output_tokens=completion - thinking,
        thinking_tokens=thinking,
    )


def record_embedding(response, texts, model, step):
    """Record an embedding request; estimated when Gemini gives no count."""
    counts = [
        getattr(getattr(item, "statistics", None), "token_count", None)
        for item in getattr(response, "embeddings", None) or []
    ]
    estimated = not counts or any(count is None for count in counts)
    tokens = (
        sum(max(1, round(len(text) / CHARS_PER_TOKEN)) for text in texts)
        if estimated
        else int(sum(counts))
    )
    record_usage(
        provider="gemini",
        model=model,
        step=step,
        input_tokens=tokens,
        estimated=estimated,
    )


def record_usage(
    *,
    provider,
    model,
    step,
    input_tokens=0,
    output_tokens=0,
    thinking_tokens=0,
    estimated=False,
):
    """Save one row. Never raises."""
    global _paused_until

    if os.getenv("AI_USAGE_TRACKING", "on").strip().lower() in ("off", "0", "false"):
        return
    if time.monotonic() < _paused_until:
        return

    try:
        action_id, action = _current_action()
        _save({
            "action_id": action_id,
            "action": action[:100],
            "used_by": current_person()[0],
            "step": (_step.get() or step)[:50],
            "provider": provider,
            "model": model[:100],
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "thinking_tokens": thinking_tokens,
            "total_tokens": input_tokens + output_tokens + thinking_tokens,
            "estimated": estimated,
        })
    except Exception as error:  # noqa: BLE001 - tracking must not break the app
        _paused_until = time.monotonic() + RETRY_AFTER_FAILURE_SECONDS
        print(
            f"[AI USAGE] Not recorded ({type(error).__name__}); pausing for "
            f"{RETRY_AFTER_FAILURE_SECONDS}s. If the ai_usage table is "
            "missing, run: python -m alembic upgrade head"
        )


def _save(row):
    # Imported here so modules that only label work need no database.
    from database.models.ai_usage import AIUsage
    from database.session import SessionLocal

    with SessionLocal.begin() as session:
        session.add(AIUsage(**row))
