"""Fix spelling mistakes in a discovery topic before the sources are searched.

"dyserthria detection" finds no paper about dysarthria: every source then
returns papers that only match "detection". Two steps fix the spelling
without ever changing the topic:

1. Suggestions: Datamuse's free spelling service, word by word
   ("dyserthria" -> "dysarthria"); when it has none, the AI model. Only
   suggestions that change spelling and nothing else are kept (same words,
   same order, each one a close variant).
2. OpenAlex says how many works use each suggestion and the topic as typed.
   A suggestion is used only when the literature clearly prefers it
   ("dysarthria": 88,000 works; "dyserthria": 3). This also catches the
   model's own mistakes ("dyserythria": 0 works).

Anything slow, failing or unclear leaves the topic as typed.
"""

from __future__ import annotations

import os
import re
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher

import requests

SPELLING_TIMEOUT_SECONDS = float(os.getenv("DISCOVERY_SPELLING_TIMEOUT_SECONDS", "5"))
COUNT_TIMEOUT_SECONDS = 6
MIN_WORD_SIMILARITY = 0.7
MAX_CANDIDATES = 3
# A suggestion must be used by at least this many works, and this many
# times more than the topic as typed.
MIN_CANDIDATE_WORKS = 20
MIN_PREFERENCE_RATIO = 10

OPENALEX_WORKS_URL = "https://api.openalex.org/works"
DATAMUSE_SUGGEST_URL = "https://api.datamuse.com/sug"

_WORD = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*|\d+|[^\w\s]", re.UNICODE)


def build_prompt(topic: str) -> str:
    return (
        "You check the spelling of search topics for an academic paper search.\n"
        "Find misspelled words (often medical, scientific or technical terms typed wrongly) "
        "and suggest the most likely correct spellings, as used in research papers. "
        "Do not add, remove, reorder, translate or replace words with synonyms, and keep "
        "acronyms, names and correctly spelled words exactly as they are.\n\n"
        f"Topic: {topic}\n\n"
        f"Return only JSON with up to {MAX_CANDIDATES} corrected versions of the whole topic, "
        'most likely first, or an empty list if nothing is misspelled: {"candidates": ["..."]}'
    )


def _words(text: str) -> list[str]:
    return _WORD.findall(text or "")


def _letters(word: str) -> str:
    return re.sub(r"[^\w]|\d|_", "", word.lower())


def is_spelling_fix(original: str, corrected: str) -> bool:
    """Whether corrected differs from original only by the spelling of some words."""
    before, after = _words(original), _words(corrected)
    if not before or len(before) != len(after):
        return False
    changed = False
    for old, new in zip(before, after):
        if old.lower() == new.lower():
            continue
        old_letters, new_letters = _letters(old), _letters(new)
        if not old_letters.isalpha() or not new_letters.isalpha() or len(old_letters) < 4:
            return False  # numbers, punctuation and short words are never "corrected"
        if SequenceMatcher(None, old_letters, new_letters).ratio() < MIN_WORD_SIMILARITY:
            return False
        changed = True
    return changed


def _default_ask(prompt: str):
    from conversation.turn_planner import _ask_providers  # noqa: PLC0415 - loads provider clients lazily
    from usage_tracking import track_step  # noqa: PLC0415

    with track_step("discovery_spelling"):
        return _ask_providers(prompt, step="discovery_spelling")


def count_works(topic: str) -> int | None:
    """How many works OpenAlex finds for topic (None when it cannot say)."""
    try:
        response = requests.get(
            OPENALEX_WORKS_URL,
            params={"search": topic, "per-page": 1, "select": "id"},
            timeout=COUNT_TIMEOUT_SECONDS,
        )
        response.raise_for_status()
        count = response.json().get("meta", {}).get("count")
    except (requests.RequestException, ValueError):
        return None
    return count if isinstance(count, int) else None


KNOWN = "known"        # suggest_word: the word is spelled correctly
UNKNOWN = "unknown"    # not a known word, and no close spelling either
UNAVAILABLE = None     # Datamuse could not be asked


def suggest_word(word: str):
    """Datamuse's verdict on one word: KNOWN, a close spelling to use instead,
    UNKNOWN, or UNAVAILABLE."""
    try:
        response = requests.get(DATAMUSE_SUGGEST_URL, params={"s": word, "max": 5}, timeout=COUNT_TIMEOUT_SECONDS)
        response.raise_for_status()
        suggestions = [str(item.get("word") or "") for item in response.json() if isinstance(item, dict)]
    except (requests.RequestException, ValueError):
        return UNAVAILABLE
    lowered = word.lower()
    if any(suggestion.lower() == lowered for suggestion in suggestions):
        return KNOWN
    for suggestion in suggestions:
        if " " in suggestion or not suggestion:
            continue
        if SequenceMatcher(None, lowered, suggestion.lower()).ratio() >= MIN_WORD_SIMILARITY:
            return suggestion
        break  # the best suggestion is not close: leave the word alone
    return UNKNOWN


def dictionary_candidate(topic: str, *, suggest=None) -> tuple[str | None, bool]:
    """(the topic with misspelled words replaced, or None; whether the AI
    model should still be asked: Datamuse was unreachable or did not know
    a word and had no close spelling for it)."""
    suggest = suggest or suggest_word
    parts = re.split(r"(\s+)", topic)
    words = [(index, part) for index, part in enumerate(parts)
             if len(part) >= 4 and part.isalpha()]
    if not words:
        return None, False
    with ThreadPoolExecutor(max_workers=min(6, len(words))) as pool:
        verdicts = list(pool.map(lambda item: suggest(item[1]), words))
    changed = False
    for (index, original), verdict in zip(words, verdicts):
        if verdict not in (KNOWN, UNKNOWN, UNAVAILABLE):
            parts[index] = verdict if not original[:1].isupper() else verdict[:1].upper() + verdict[1:]
            changed = True
    ask_model = not changed and any(verdict in (UNKNOWN, UNAVAILABLE) for verdict in verdicts)
    return ("".join(parts) if changed else None), ask_model


def _candidates(parsed, topic: str) -> list[str]:
    raw = parsed.get("candidates") if isinstance(parsed, dict) else None
    if isinstance(parsed, dict) and not isinstance(raw, list) and parsed.get("query"):
        raw = [parsed["query"]]
    found = []
    for value in raw or []:
        candidate = re.sub(r"\s+", " ", str(value or "")).strip().strip("\"'")
        if candidate and candidate != topic and candidate not in found and is_spelling_fix(topic, candidate):
            found.append(candidate)
    return found[:MAX_CANDIDATES]


def correct_spelling(topic: str, *, ask=None, count=None, suggest=None,
                     timeout: float = SPELLING_TIMEOUT_SECONDS) -> str | None:
    """The topic with its spelling corrected, or None to search it as typed."""
    from conversation.turn_planner import _ask_with_deadline  # noqa: PLC0415

    topic = re.sub(r"\s+", " ", str(topic or "")).strip()
    if len(topic) < 3:
        return None
    suggestion, ask_model = dictionary_candidate(topic, suggest=suggest)
    candidates = _candidates({"candidates": [suggestion]}, topic)
    if not candidates and ask_model:
        candidates = _candidates(_ask_with_deadline(ask or _default_ask, build_prompt(topic), timeout), topic)
    if not candidates:
        return None

    count = count or count_works
    with ThreadPoolExecutor(max_workers=len(candidates) + 1) as pool:
        typed_count, *candidate_counts = pool.map(count, [topic, *candidates])
    if typed_count is None:
        return None  # OpenAlex cannot confirm anything: keep the topic as typed
    best, best_count = None, -1
    for candidate, works in zip(candidates, candidate_counts):
        if works is not None and works > best_count:
            best, best_count = candidate, works
    if best is None or best_count < MIN_CANDIDATE_WORKS or best_count < MIN_PREFERENCE_RATIO * max(typed_count, 1):
        return None
    return best
