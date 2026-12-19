"""Level 0 deterministic instant responses for obvious greetings and acknowledgements."""

from __future__ import annotations

import re

_CLEAN_RE = re.compile(r"[!?.。,，;:\"'`~]+$")
_SPACE_RE = re.compile(r"\s+")

_GREETING_REPLIES = {
    "good morning": "Good morning! How can I help with your research today?",
    "good afternoon": "Good afternoon! What would you like to explore or analyze?",
    "good evening": "Good evening! How can I assist with your work?",
}

_ACK_REPLIES = {
    "thanks": "You're welcome! Let me know if there is anything else you'd like to explore.",
    "thank you": "You're welcome! Happy to help whenever you need.",
    "thanks a lot": "Anytime! Let me know what you'd like to work on next.",
    "thank you very much": "You're very welcome! Feel free to ask your next question.",
    "thx": "You're welcome! Let me know if you need anything else.",
    "ty": "You're welcome! Ready whenever you are.",
}


def generate_instant_response(message: str, *, scope: str = "general") -> str:
    """Return an immediate natural conversational reply without calling any LLM or tool."""
    normalized = _CLEAN_RE.sub("", _SPACE_RE.sub(" ", (message or "").strip().lower())).strip()
    if normalized in _GREETING_REPLIES:
        return _GREETING_REPLIES[normalized]
    if normalized in _ACK_REPLIES or "thank" in normalized or normalized in {"thx", "ty"}:
        return _ACK_REPLIES.get(
            normalized,
            "You're welcome! Let me know what you'd like to look into next.",
        )
    if scope != "general":
        return "Hello! Ask a quick question or tell me which papers, gaps, methodologies, or experiments you'd like to work on."
    return "Hello! How can I help with your questions or research today?"
