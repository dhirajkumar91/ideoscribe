"""Understand a chat message in the light of the conversation so far.

The research chat searches the user's indexed library. A follow-up such as
"only papers after 2020" or "what about speech disorders?" means nothing on
its own, so before searching every message is turned into a *plan*:

    kind     "search" (run a library search) or "chat" (a short reply, no search)
    query    a standalone search query that includes the earlier context
    filters  publication years and sources the user asked for

Cheap rules handle greetings, thanks and pure filter follow-ups. Anything
else that needs context goes to a fast model call with a hard time limit.
Whenever the model is unavailable, slow or answers badly, the plan falls back
to searching the user's own words (the chat's behaviour before this module),
so understanding can only ever add to what the chat already did.
"""

from __future__ import annotations

import os
import re
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from contextvars import copy_context
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any, Callable

# Sources as the library names them (retrieval.pipeline.normalize_source_name).
KNOWN_SOURCES = {
    "openalex": "OpenAlex",
    "semantic scholar": "Semantic Scholar",
    "semanticscholar": "Semantic Scholar",
    "arxiv": "arXiv",
    "pubmed": "PubMed",
    "crossref": "Crossref",
    "core": "CORE",
}

MODEL_TIMEOUT_SECONDS = float(os.getenv("TURN_PLANNER_TIMEOUT_SECONDS", "6"))
MAX_HISTORY_TURNS = 6
MAX_PAPERS_LISTED = 10
MAX_QUERY_CHARS = 300
MIN_YEAR = 1900

_GREETINGS = {
    "hi", "hello", "hey", "hi there", "hello there", "hey there", "good morning",
    "good afternoon", "good evening", "greetings", "howdy", "yo",
}
_THANKS = {
    "thanks", "thank you", "thanks a lot", "thank you very much", "thx", "ty", "ok thanks",
    "okay thanks", "got it", "got it thanks", "cool", "great", "nice", "ok", "okay", "perfect",
    "great thanks", "cool thanks", "awesome",
}
_HELP = {
    "help", "what can you do", "what do you do", "who are you", "how does this work",
    "how do i use this", "what are you",
}

REPLY_GREETING = (
    "Hi! Ask me about any research topic and I'll find matching papers in your library. "
    "You can then narrow it down, for example \"only papers after 2020\" or \"what about deep learning?\"."
)
REPLY_THANKS = "You're welcome! Ask a follow-up whenever you're ready, or start a new topic."
REPLY_HELP = (
    "I search your indexed research library. Ask about a topic, then refine it in plain words: "
    "add a focus (\"what about children?\"), limit years (\"since 2019\", \"last 5 years\") or "
    "sources (\"only arXiv\"). Each answer shows what I searched for."
)
REPLY_TOO_SHORT = "Could you say a little more about what you're looking for?"

# Words that only shape a request ("show me only the papers ..."), not its topic.
_FILLER = {
    "only", "just", "show", "me", "the", "a", "an", "ones", "one", "papers", "paper", "articles",
    "article", "studies", "study", "results", "documents", "publications", "published", "from",
    "in", "on", "of", "and", "or", "please", "those", "these", "them", "that", "are", "were",
    "which", "what", "give", "find", "filter", "to", "limit", "it", "can", "you", "could", "now",
    "with", "by", "sources", "source", "source:", "year", "years", "between", "since", "after",
    "before", "until", "up", "till", "last", "past", "recent", "latest", "newer", "older",
    "than", "keep", "restrict", "narrow", "down", "same", "but", "instead", "also", "too",
}


@dataclass
class TurnPlan:
    kind: str                      # "search" | "papers" (about papers already shown) | "chat"
    query: str                     # what to search for, or the standalone question for "papers"
    original: str                  # the user's own words
    method: str                    # "literal" | "rules" | "model" | "fallback"
    filters: dict[str, Any] = field(default_factory=dict)
    follow_up: bool = False
    reply: str | None = None
    # "papers": the card numbers meant (#1, #3); empty means every paper shown.
    papers: list[int] = field(default_factory=list)

    @property
    def rewritten(self) -> bool:
        return _norm(self.query) != _norm(self.original)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["rewritten"] = self.rewritten
        return data


@dataclass
class HistoryTurn:
    message: str                   # what the user typed
    searched_for: str              # the query that was actually searched
    titles: list[str] = field(default_factory=list)
    filters: dict[str, Any] = field(default_factory=dict)
    id: str | None = None          # the saved question
    numbers: list[int] = field(default_factory=list)   # card number of each title (default 1, 2, ...)

    def shown(self) -> list[tuple[int, str]]:
        """(card number, title) of the papers this turn showed."""
        numbers = self.numbers if len(self.numbers) == len(self.titles) else range(1, len(self.titles) + 1)
        return list(zip(numbers, self.titles))[:MAX_PAPERS_LISTED]


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s#]", " ", str(text or "").lower())).strip()


# ---------------------------------------------------------------- filters

_YEAR = r"((?:19|20)\d{2})"


def extract_filters(message: str, *, today: date | None = None) -> dict[str, Any]:
    """Years and sources asked for in plain words."""
    text = str(message or "").lower()
    this_year = (today or date.today()).year
    filters: dict[str, Any] = {}

    if m := re.search(rf"\bbetween\s+{_YEAR}\s+and\s+{_YEAR}\b", text) or re.search(
        rf"\bfrom\s+{_YEAR}\s+(?:to|until|till|-)\s+{_YEAR}\b", text
    ) or re.search(rf"\b{_YEAR}\s*[-–]\s*{_YEAR}\b", text):
        a, b = sorted((int(m.group(1)), int(m.group(2))))
        filters["year_from"], filters["year_to"] = a, b
    else:
        if m := re.search(rf"\b(?:after|newer than|later than)\s+{_YEAR}\b", text):
            filters["year_from"] = int(m.group(1)) + 1
        elif m := re.search(rf"\b(?:since|from|starting(?: in| from)?|onwards? from)\s+{_YEAR}\b", text) or re.search(
            rf"\b{_YEAR}\s+(?:onwards?|and later|or later|and after|or newer)\b", text
        ):
            filters["year_from"] = int(m.group(1))
        if m := re.search(rf"\b(?:before|older than|earlier than|prior to)\s+{_YEAR}\b", text):
            filters["year_to"] = int(m.group(1)) - 1
        elif m := re.search(rf"\b(?:until|till|up to|through)\s+{_YEAR}\b", text) or re.search(
            rf"\b{_YEAR}\s+(?:or earlier|and earlier|or before|and before)\b", text
        ):
            filters["year_to"] = int(m.group(1))
        if m := re.search(r"\b(?:last|past)\s+(\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)\s+years?\b", text):
            words = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
            n = int(m.group(1)) if m.group(1).isdigit() else words[m.group(1)]
            filters["year_from"] = this_year - n
        elif re.search(r"\b(?:last|past)\s+year\b", text):
            filters["year_from"] = this_year - 1
        if m := re.search(rf"\b(?:in|from|published in|during)\s+{_YEAR}\b(?!\s*(?:to|-|–|and|onwards?))", text):
            if "year_from" not in filters and "year_to" not in filters:
                filters["year_from"] = filters["year_to"] = int(m.group(1))

    sources = []
    for key, name in KNOWN_SOURCES.items():
        if key == "core":
            # "core" is an ordinary word: only count it as the CORE source when it reads like one.
            if re.search(r"\bCORE\b", str(message or "")) or re.search(r"\b(?:from|only|on|in)\s+core\b(?!\s+\w)", text):
                sources.append(name)
        elif re.search(rf"\b{re.escape(key)}\b", text) and name not in sources:
            sources.append(name)
    if sources:
        filters["sources"] = sources
    return clean_filters(filters, today=today)


def clean_filters(raw: dict[str, Any] | None, *, today: date | None = None) -> dict[str, Any]:
    """Keep only valid years and known sources."""
    raw = raw or {}
    max_year = (today or date.today()).year + 1
    out: dict[str, Any] = {}
    for key in ("year_from", "year_to"):
        try:
            year = int(raw.get(key))
        except (TypeError, ValueError):
            continue
        if MIN_YEAR <= year <= max_year:
            out[key] = year
    if "year_from" in out and "year_to" in out and out["year_from"] > out["year_to"]:
        out["year_from"], out["year_to"] = out["year_to"], out["year_from"]
    sources = []
    for value in raw.get("sources") or []:
        name = KNOWN_SOURCES.get(str(value).strip().lower())
        if name and name not in sources:
            sources.append(name)
    if sources:
        out["sources"] = sources
    return out


def _strip_filter_words(message: str) -> str:
    text = re.sub(rf"\b{_YEAR}\b", " ", str(message or "").lower())
    text = re.sub(r"\b\d{1,2}\b|\b(?:arxiv|openalex|semantic scholar|semanticscholar|pubmed|crossref)\b", " ", text)
    return " ".join(w for w in re.findall(r"[a-z][a-z'-]*", text) if w not in _FILLER and w != "core")


# ---------------------------------------------------------------- rules

_QUESTION_START = re.compile(
    r"^(?:what|how|why|which|who|whom|whose|when|where|can|could|would|will|should|is|are|do|does|did|"
    r"tell|explain|describe|compare|summari[sz]e|give|show|find|list|i\b|i'm|im\b|please|help|"
    r"search|look|get|any|is there|are there)",
)
_REQUEST_PREFIX = re.compile(
    r"^(?:please\s+)?(?:(?:can|could|would)\s+you\s+(?:please\s+)?)?"
    r"(?:find|show|give|get|search(?:\s+for)?|look\s+(?:up|for)|list|fetch|i(?:'m|\s+am)\s+looking\s+for|"
    r"i\s+(?:want|need|would\s+like))\s+(?:me\s+)?(?:some\s+|any\s+|the\s+)?"
    r"(?:(?:research\s+|recent\s+|relevant\s+)?(?:papers?|articles?|studies|literature|publications?|documents?|"
    r"research|work)\s+)?(?:on|about|regarding|related\s+to|for|into|around)?\s*",
    re.IGNORECASE,
)


_REDIRECT = re.compile(r"^(?:and\s+)?(?:what|how)\s+about\s+(.+)$|^and\s+(?:also\s+)?(?:for\s+)?(.+)$", re.IGNORECASE)


# "hii", "heyyy", "helloo", optionally followed by "there".
_STRETCHED_GREETING = re.compile(r"^(?:h+i+|he+y+|hel+o+|hell+o+)(?:\s+there)?$")


def _chat_reply(message: str) -> str | None:
    key = _norm(message)
    if key in _GREETINGS or _STRETCHED_GREETING.match(key):
        return REPLY_GREETING
    if key in _THANKS:
        return REPLY_THANKS
    if key in _HELP:
        return REPLY_HELP
    return None


def looks_like_keywords(message: str) -> bool:
    """A short topic such as "machine learning healthcare" needs no interpretation."""
    text = _norm(message)
    words = text.split()
    return 0 < len(words) <= 8 and "?" not in str(message) and not _QUESTION_START.match(text)


def rule_based_query(message: str) -> str:
    """Strip request wording: "can you find papers about X?" -> "X"."""
    text = str(message or "").strip()
    stripped = _REQUEST_PREFIX.sub("", text).strip(" ?.!")
    return stripped if len(stripped) >= 3 else text.strip(" ?.!")


# ---------------------------------------------------------------- paper references

_ORDINALS = {
    "first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4,
    "fifth": 5, "5th": 5, "sixth": 6, "6th": 6, "seventh": 7, "7th": 7, "eighth": 8, "8th": 8,
    "ninth": 9, "9th": 9, "tenth": 10, "10th": 10,
}
_PAPER_NOUN = re.compile(r"\b(?:papers?|ones?|stud(?:y|ies)|articles?|results?|works?|documents?|sources?)\b", re.IGNORECASE)
_NUMBER_LIST = r"#?\d{1,2}(?:\s*(?:,|and|&|or|vs\.?|versus)\s*#?\d{1,2})*"
# Words that point at the papers already on screen rather than a new topic.
_ABOUT_SHOWN = re.compile(
    r"\b(?:these|those|them|they|above|listed|both|each of|all of them|which one|which ones|which of|among|"
    r"your answer|you said|that answer|the answer|this answer|explain (?:that|this|it)|simpler|in simple terms|"
    r"summari[sz]e (?:them|these|those|it|that|all)|compare|comparison|difference between|differences between|"
    r"versus|vs\.?)\b",
    re.IGNORECASE,
)


_REFERENCE_WORDS = {
    "compare", "comparison", "paper", "papers", "first", "second", "third", "fourth", "fifth", "sixth",
    "seventh", "eighth", "ninth", "tenth", "last", "one", "ones", "versus", "difference", "differences",
    "between", "summarise", "summarize", "explain", "about", "tell", "more", "simply", "simpler", "your", "answer",
}


# Asks for papers not shown yet, even when it names a shown one: "more papers like #2",
# "similar studies", "any that use transformers instead?".
_WANTS_NEW = re.compile(
    r"\b(?:(?:more|other|similar|related|new|further|additional)\s+(?:papers?|stud(?:y|ies)|articles?|work|research|ones|results)"
    r"|(?:papers?|stud(?:y|ies)|articles?|ones)\s+(?:like|similar\s+to)|similar\s+to|instead)\b",
    re.IGNORECASE,
)

# Words of small talk; a message with two or more other content words is a research question.
_CHAT_WORDS = {
    "thank", "thanks", "much", "help", "helping", "helpful", "hello", "great", "awesome", "cool", "nice",
    "please", "your", "name", "about", "could", "would", "should", "doing", "okay", "good", "morning",
    "evening", "afternoon", "there", "really", "appreciate", "work", "works", "were", "made", "built",
    "yourself", "who", "how", "are", "bye", "goodbye", "later", "again", "sure", "fine", "well", "able",
}

_SELECTING = re.compile(r"\b(?:which|any|among|these|those|them|all|each|every|both)\b", re.IGNORECASE)


def extract_paper_refs(message: str, available: list[int]) -> list[int]:
    """Card numbers the message names: "#2", "papers 1 and 3", "the first and third papers", "the last one"."""
    text = str(message or "")
    found: list[int] = []

    def add(n: int) -> None:
        if n in available and n not in found:
            found.append(n)

    for m in re.finditer(r"#\s*(\d{1,2})\b", text):
        add(int(m.group(1)))
    for m in re.finditer(rf"\b(?:papers?|stud(?:y|ies)|articles?|results?|sources?|nos?\.?|numbers?)\s+({_NUMBER_LIST})\b", text, re.IGNORECASE):
        for n in re.findall(r"\d{1,2}", m.group(1)):
            add(int(n))
    if _PAPER_NOUN.search(text):
        for word in re.findall(r"\b[a-z0-9]+\b", text.lower()):
            if word in _ORDINALS:
                add(_ORDINALS[word])
        if available and re.search(r"\b(?:the\s+)?last\s+(?:paper|one|study|article|result)\b", text, re.IGNORECASE):
            add(max(available))
    return found


def _content_words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z]{3,}", str(text or "").lower()) if w not in _FILLER and w not in _REFERENCE_WORDS]


def _looks_like_research_question(message: str) -> bool:
    return len([w for w in _content_words(message) if w not in _CHAT_WORDS]) >= 2


def _strip_refs(message: str) -> str:
    text = re.sub(r"#\s*\d{1,2}\b", " ", str(message or ""))
    return re.sub(r"\s+", " ", text).strip(" ,.?!") or str(message or "")


# ---------------------------------------------------------------- model

def build_prompt(message: str, history: list[HistoryTurn], *, today: date | None = None) -> str:
    this_year = (today or date.today()).year
    lines = []
    for i, turn in enumerate(history[-MAX_HISTORY_TURNS:], start=1):
        lines.append(f"Turn {i} user: {turn.message}")
        lines.append(f"Turn {i} searched for: {turn.searched_for}"
                     + (f" (filters: {turn.filters})" if turn.filters else ""))
    papers = ""
    if history and history[-1].titles:
        papers = "\n".join(f"#{n} {t}" for n, t in history[-1].shown())
    return (
        "You turn messages in a research-paper search chat into library search queries.\n"
        f"The current year is {this_year}. The library holds academic papers; sources are OpenAlex, "
        "Semantic Scholar, arXiv, PubMed, Crossref and CORE.\n\n"
        "Conversation so far:\n" + ("\n".join(lines) or "(none: this is the first message)") + "\n\n"
        + (f"Papers shown in the last answer:\n{papers}\n\n" if papers else "")
        + f"New message: {message}\n\n"
        "Decide the type:\n"
        "- \"papers\": a question about the papers already shown, answered from them without a new search: "
        "\"which of these use CNNs?\", \"compare #1 and #3\", \"what does the second paper propose?\", "
        "\"summarise them\", \"explain your answer more simply\". Not for asking for more, other or similar "
        "papers (\"more papers like #2\", \"any that use transformers instead?\"): that is \"search\" (for "
        "\"more like #n\", search for that paper's subject). Put the meant card numbers in paper_numbers "
        "(e.g. [1, 3]); use [] when it is about all of them. search_query is then the question rewritten to "
        "stand alone (what to look for inside those papers).\n"
        "- \"search\": anything that needs papers not shown yet (a new topic, or a narrower, wider or "
        "different angle on the topic). A research question (\"what is X?\", \"how does Y work?\") is "
        "\"search\" even when it starts with a word like \"first\", \"ok\" or \"so\".\n"
        "- \"chat\": only small talk or questions about you, never a research question; give a "
        "one-sentence reply.\n\n"
        "For \"search\":\n"
        "- search_query: a standalone keyword query (3 to 12 words) for the library, as a researcher would "
        "type it. Resolve references (it, that topic) using the conversation. Keep the earlier topic when the "
        "new message only narrows, widens or redirects it; drop it when the user changes subject. "
        "Do not put years or source names in the query.\n"
        "- follow_up: true when the query depends on earlier turns.\n"
        "- year_from / year_to: only when the user asks for a time range (e.g. \"after 2020\" -> 2021, "
        "\"last 5 years\" -> current year minus 5). Keep the previous turn's filters when the user is "
        "still refining the same search and does not change them; otherwise null.\n"
        "- sources: only when the user names sources; otherwise null.\n\n"
        'Return only JSON: {"type": "search", "search_query": "...", "follow_up": true, '
        '"paper_numbers": [], "year_from": null, "year_to": null, "sources": null, "reply": null}'
    )


def _default_ask_model(prompt: str) -> dict[str, Any] | None:
    """Fast JSON answer from the configured providers (Groq, then OpenAI backup, then Gemini)."""
    from usage_tracking import track_step  # noqa: PLC0415

    with track_step("turn_understanding"):
        return _ask_providers(prompt)


def _ask_providers(prompt: str, step: str = "turn_understanding") -> dict[str, Any] | None:
    from summarization import summarizer  # noqa: PLC0415 - loads provider clients lazily
    import chat_backup  # noqa: PLC0415

    if summarizer.GROQ_API_KEY and summarizer.GROQ_KEY_POOL:
        try:
            parsed, _model = summarizer._generate_with_groq(prompt, max_tokens=800, reasoning_effort="low")
            if isinstance(parsed, dict):
                return parsed
        except Exception as error:  # noqa: BLE001 - understanding is best-effort
            print(f"[TURN PLANNER] Groq failed: {type(error).__name__}")
    if chat_backup.OPENAI.is_available():
        try:
            answer = chat_backup.OPENAI.generate(
                prompt, step=step, json_output=True, max_tokens=800, reasoning_effort="none",
            )
            parsed = summarizer.parse_json_response(answer.text)
            if isinstance(parsed, dict):
                return parsed
        except Exception as error:  # noqa: BLE001
            print(f"[TURN PLANNER] OpenAI failed: {type(error).__name__}")
    if summarizer.GEMINI_KEY_POOL and summarizer.API_KEY is not None:
        try:
            client = summarizer._create_client()
            if client is not None:
                response, _model = summarizer._generate_with_model_fallback(
                    client=client, contents=[prompt], description="Chat turn understanding",
                )
                parsed = summarizer.parse_json_response(response.text)
                if isinstance(parsed, dict):
                    return parsed
        except Exception as error:  # noqa: BLE001
            print(f"[TURN PLANNER] Gemini failed: {type(error).__name__}")
    return None


_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="turn-planner")


def _ask_with_deadline(ask: Callable[[str], dict[str, Any] | None], prompt: str, timeout: float) -> dict[str, Any] | None:
    ctx = copy_context()  # keeps per-request usage tracking with the call
    future = _executor.submit(ctx.run, ask, prompt)
    try:
        return future.result(timeout=timeout)
    except FutureTimeout:
        print(f"[TURN PLANNER] Model took longer than {timeout:.0f}s; searching the user's words instead.")
    except Exception as error:  # noqa: BLE001
        print(f"[TURN PLANNER] Model call failed: {type(error).__name__}")
    return None


# ---------------------------------------------------------------- planning

def plan_turn(
    message: str,
    history: list[HistoryTurn] | None = None,
    *,
    allow_model: bool = True,
    ask_model: Callable[[str], dict[str, Any] | None] | None = None,
    timeout: float = MODEL_TIMEOUT_SECONDS,
    today: date | None = None,
) -> TurnPlan:
    """Decide what to search for. Never raises."""
    original = re.sub(r"\s+", " ", str(message or "")).strip()
    history = [h for h in (history or []) if h.searched_for][-MAX_HISTORY_TURNS:]
    rule_filters = extract_filters(original, today=today)

    reply = _chat_reply(original)
    if reply:
        return TurnPlan("chat", "", original, "rules", reply=reply)

    previous = history[-1] if history else None
    topic_words = _strip_filter_words(original)
    shown = [n for n, _ in previous.shown()] if previous else []
    refs = extract_paper_refs(original, shown)

    # "only papers after 2020", "just arXiv": same search, new filters.
    if previous and rule_filters and not topic_words:
        merged = {**previous.filters, **rule_filters}
        return TurnPlan("search", previous.searched_for, original, "rules", clean_filters(merged, today=today), True)

    # A new chat that starts with a plain topic needs nothing more.
    if not previous and looks_like_keywords(original) and not rule_filters:
        return _too_short(original) or TurnPlan("search", original, original, "literal")

    if allow_model:
        parsed = _ask_with_deadline(ask_model or _default_ask_model, build_prompt(original, history, today=today), timeout)
        plan = _plan_from_model(parsed, original, rule_filters, previous, refs=refs, shown=shown, today=today)
        if plan is not None:
            return plan

    # Without the model: named papers ("#2") or words like "these" / "compare" mean the papers on screen.
    wants_new = bool(_WANTS_NEW.search(original))
    if shown and (refs or _ABOUT_SHOWN.search(original)) and not rule_filters and not wants_new:
        question = _passage_question(_strip_refs(original), previous)
        return TurnPlan("papers", question, original, "fallback", follow_up=True, papers=refs)
    if wants_new and refs and previous is not None:
        # "more papers like #3": search for what that paper is about.
        titles = dict(previous.shown())
        query = " ".join(titles[n] for n in refs[:2] if titles.get(n))
        if query:
            return _too_short(query, original) or TurnPlan("search", query[:MAX_QUERY_CHARS], original, "fallback",
                                                           rule_filters, True)

    # Fallback: the user's own words, minus request wording, with any filters the rules found.
    redirect = _REDIRECT.match(original)
    if previous and redirect:
        # "what about X?" keeps the topic and adds X.
        query = f"{previous.searched_for} {(redirect.group(1) or redirect.group(2)).strip(' ?.!')}"
        return _too_short(query, original) or TurnPlan(
            "search", query, original, "fallback", clean_filters({**previous.filters, **rule_filters}, today=today), True
        )
    query = rule_based_query(original) if not looks_like_keywords(original) else original
    if rule_filters and len(_strip_filter_words(query).split()) >= 1:
        query = _remove_filter_phrases(query) or query
    return _too_short(query, original) or TurnPlan("search", query, original, "fallback", rule_filters)


def _passage_question(question: str, previous: HistoryTurn | None) -> str:
    """What to match passages to inside the chosen papers. "compare #1 and #3" or
    "compare paper 1 and paper 3" names nothing beyond the papers: use the topic."""
    if len(_content_words(question)) < 2 and previous is not None:
        return previous.searched_for
    return question


def _too_short(query: str, original: str | None = None) -> TurnPlan | None:
    if len(_norm(query)) < 3:
        return TurnPlan("chat", "", original or query, "rules", reply=REPLY_TOO_SHORT)
    return None


def _remove_filter_phrases(query: str) -> str:
    text = re.sub(
        rf"\b(?:published\s+)?(?:after|since|from|before|until|till|up to|in|between|during|newer than|older than)\s+"
        rf"{_YEAR}(?:\s+(?:and|to|-)\s+{_YEAR})?\b",
        " ",
        query,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\b(?:in|over)?\s*the\s+(?:last|past)\s+\w+\s+years?\b|\b(?:last|past)\s+\w+\s+years?\b", " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\b(?:only\s+)?(?:from|on|in)\s+(?:arxiv|openalex|semantic scholar|pubmed|crossref)\b", " ", text, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", text).strip(" ,.?!")


def _strip_filter_years(query: str, filters: dict[str, Any]) -> str:
    """The model sometimes repeats a filter in the query ("audio transformers 2021 onward");
    the filter already does that, so drop the years it names."""
    years = {filters.get("year_from"), filters.get("year_to")} - {None}
    if not years:
        return query
    # "after 2020" becomes year_from 2021, so 2020 may be the year written.
    if filters.get("year_from"):
        years.add(filters["year_from"] - 1)
    if filters.get("year_to"):
        years.add(filters["year_to"] + 1)
    text = _remove_filter_phrases(query)
    alternatives = "|".join(str(y) for y in sorted(years))
    text = re.sub(rf"\b(?:{alternatives})\s*[-–]\s*(?:{alternatives})\b", " ", text)
    text = re.sub(rf"\b(?:{alternatives})\b(?:\s*(?:onwards?|and\s+later|or\s+later|and\s+after|\+))?", " ", text,
                  flags=re.IGNORECASE)
    text = re.sub(r"\s+", " ", text).strip(" ,.?!-")
    return text if len(text) >= 3 else query


def _plan_from_model(
    parsed: dict[str, Any] | None,
    original: str,
    rule_filters: dict[str, Any],
    previous: HistoryTurn | None,
    *,
    refs: list[int] | None = None,
    shown: list[int] | None = None,
    today: date | None,
) -> TurnPlan | None:
    if not isinstance(parsed, dict):
        return None
    refs, shown = refs or [], shown or []
    kind = str(parsed.get("type") or "").lower()
    # Papers named in the message ("#2") are about the papers on screen, whatever the model read.
    wants_new = bool(_WANTS_NEW.search(original))
    if shown and not wants_new and (kind == "papers" or (refs and kind != "chat")):
        question = re.sub(r"\s+", " ", str(parsed.get("search_query") or "")).strip().strip("\"'")
        if not (3 <= len(question) <= MAX_QUERY_CHARS) or len(_content_words(_strip_refs(original))) < 2:
            # "compare #1 and #3" names nothing to look for: the model tends to paste the titles in.
            question = _strip_refs(original)
        question = _passage_question(question, previous)
        numbers = refs
        # "which of these ...?" asks to check every paper; the model must not pre-select by title.
        if not numbers and not _SELECTING.search(original):
            raw = parsed.get("paper_numbers") if isinstance(parsed.get("paper_numbers"), list) else []
            numbers = []
            for value in raw:
                try:
                    n = int(value)
                except (TypeError, ValueError):
                    continue
                if n in shown and n not in numbers:
                    numbers.append(n)
        return TurnPlan("papers", question, original, "model", follow_up=True, papers=numbers)
    if kind == "chat":
        if _looks_like_research_question(original):
            return None  # "first, what is machine learning?" is a search, whatever the model read
        reply = re.sub(r"\s+", " ", str(parsed.get("reply") or "")).strip()
        if 0 < len(reply) <= 400:
            return TurnPlan("chat", "", original, "model", reply=reply)
        return None
    query = re.sub(r"\s+", " ", str(parsed.get("search_query") or "")).strip().strip("\"'")
    if not (3 <= len(query) <= MAX_QUERY_CHARS):
        return None
    filters = clean_filters(parsed, today=today)
    # Years and sources the rules found in the message are exact; they win over the model's reading.
    filters.update(rule_filters)
    query = _strip_filter_years(query, filters)
    return TurnPlan("search", query, original, "model", filters, bool(parsed.get("follow_up")) and previous is not None)
