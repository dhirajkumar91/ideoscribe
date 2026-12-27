"""Bring loosely formatted AI answers back to the shape the code stores.

Gemini is given an enforced response schema. The backup providers (Groq,
OpenAI) only see the format in the prompt, so their answers drift: a wrapper
key named differently, "Hybrid Architecture" for hybrid_architecture, a
sentence where a list was asked for, code wrapped in markdown fences. The
generators use these helpers so such answers are accepted, not rejected.
"""

from __future__ import annotations

import re
from typing import Any, Iterable

_BULLET_CHARS = " -*•\t"
_FENCE = re.compile(r"^\s*```[\w+-]*\s*\n(?P<body>.*?)\n?\s*```\s*$", re.DOTALL)


def as_text(value: Any) -> str:
    """One readable string from a string, number, list or dict."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        return "; ".join(f"{key}: {as_text(item)}" for key, item in value.items() if as_text(item))
    if isinstance(value, (list, tuple)):
        return "; ".join(text for text in (as_text(item) for item in value) if text)
    return str(value).strip()


def as_list(value: Any) -> list[str]:
    """A list of non-empty strings.

    A string is split on new lines and semicolons (bullets removed), so a
    sentence never turns into a list of single characters.
    """
    if value is None or value == "":
        return []
    if isinstance(value, str):
        parts = [part.strip(_BULLET_CHARS) for part in value.replace(";", "\n").splitlines()]
        return [part for part in parts if part]
    if isinstance(value, dict):
        return [text for text in (as_text({key: item}) for key, item in value.items()) if text]
    if isinstance(value, (list, tuple)):
        return [text for text in (as_text(item) for item in value) if text]
    return [as_text(value)]


def as_dict(value: Any, *, text_key: str = "summary") -> dict[str, Any]:
    """A dict; other values are kept under `text_key`."""
    if isinstance(value, dict):
        return value
    text = as_text(value)
    return {text_key: text} if text else {}


def pick_items(parsed: Any, keys: Iterable[str], *, required: Iterable[str] = (), limit: int = 6) -> list[dict[str, Any]]:
    """The list of candidate objects in an answer.

    Accepts `{"<key>": [...]}` for any of `keys`, a bare list, or a single
    object that has at least one of the `required` fields.
    """
    if isinstance(parsed, dict):
        for key in keys:
            if isinstance(parsed.get(key), list):
                parsed = parsed[key]
                break
        else:
            for key in keys:
                if isinstance(parsed.get(key), dict):
                    parsed = [parsed[key]]
                    break
            else:
                parsed = [parsed] if any(parsed.get(field) for field in required) else []
    if not isinstance(parsed, list):
        return []
    return [item for item in parsed if isinstance(item, dict)][:limit]


def unwrap_object(parsed: Any, keys: Iterable[str]) -> Any:
    """The inner object when the answer wraps it, e.g. {"methodology": {...}}."""
    if isinstance(parsed, list) and len(parsed) == 1 and isinstance(parsed[0], dict):
        parsed = parsed[0]
    if isinstance(parsed, dict):
        for key in keys:
            if isinstance(parsed.get(key), dict) and len(parsed) <= 2:
                return parsed[key]
    return parsed


def normalize_model_strategy(value: Any) -> str:
    """custom_from_scratch, hybrid_architecture or pretrained_adaptation."""
    text = as_text(value).lower().replace("-", "_").replace(" ", "_")
    if any(token in text for token in ("pretrain", "fine_tun", "finetun", "transfer", "adapt")):
        return "pretrained_adaptation"
    if "hybrid" in text:
        return "hybrid_architecture"
    return "custom_from_scratch"


def normalize_complexity(value: Any) -> str:
    """low, medium or high."""
    text = as_text(value).lower()
    if text.startswith("low") or text in {"simple", "easy"}:
        return "low"
    if text.startswith(("high", "very high")) or text in {"complex", "hard"}:
        return "high"
    return "medium"


def strip_code_fences(code: Any) -> str:
    """Source code without a surrounding ```python ... ``` fence."""
    text = code if isinstance(code, str) else as_text(code)
    match = _FENCE.match(text)
    return match.group("body") if match else text


def first_value(item: dict[str, Any], *keys: str) -> Any:
    """The first present, non-empty value among `keys`."""
    for key in keys:
        value = item.get(key)
        if value not in (None, "", [], {}):
            return value
    return None
