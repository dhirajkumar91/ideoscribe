"""Written answers for the research chat, grounded in the papers it found.

After a question's papers are shown, the chat writes a short answer from
those papers only. Each paper is a numbered source ([1] is the first card),
claims cite their sources, and the answer ends with a few suggested
follow-up questions. The text streams to the browser as it is written.

The model sees only what the library returned for this question (title,
year, abstract and the matching passages) plus the last few turns, so the
answer cannot draw on papers the user was not shown. When the sources do not
answer the question the model is told to say so rather than fill the gap.
"""

from __future__ import annotations

import os
import queue
import re
import threading
import time
from contextvars import Context, copy_context
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator

MAX_SOURCES = 6
MAX_SOURCES_SHOWN_PAPERS = 10  # a question about papers already shown may involve all of them
MAX_ABSTRACT_CHARS = 700
MAX_PASSAGE_CHARS = 700
PASSAGES_PER_SOURCE = 2
MAX_HISTORY_TURNS = 3
MAX_HISTORY_ANSWER_CHARS = 600
MAX_ANSWER_CHARS = 6000
MAX_FOLLOW_UPS = 3
# Whole answer must finish inside the hosting platform's request limit (~40 s).
ANSWER_DEADLINE_SECONDS = float(os.getenv("CHAT_ANSWER_DEADLINE_SECONDS", "30"))
FIRST_TOKEN_TIMEOUT_SECONDS = float(os.getenv("CHAT_ANSWER_FIRST_TOKEN_SECONDS", "15"))

# The model writes the answer, then this marker, then one follow-up question per line.
FOLLOW_UP_MARKER = "<<FOLLOW-UPS>>"
_CITATION = re.compile(r"\[(\d{1,2}(?:\s*[,–-]\s*\d{1,2})*)\]")


@dataclass
class Source:
    number: int
    document_id: str
    title: str
    year: str | None
    source_name: str | None
    text: str

    def citation(self) -> dict[str, Any]:
        return {"number": self.number, "document_id": self.document_id, "title": self.title}


@dataclass
class Answer:
    text: str = ""
    follow_ups: list[str] = field(default_factory=list)
    citations: list[dict[str, Any]] = field(default_factory=list)
    status: str = "done"           # done | truncated
    model: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "follow_ups": self.follow_ups,
            "citations": self.citations,
            "status": self.status,
            "version": 1,
        }


# ---------------------------------------------------------------- prompt

def _clip(text: Any, limit: int) -> str:
    value = re.sub(r"\s+", " ", str(text or "")).strip()
    return value if len(value) <= limit else value[:limit].rsplit(" ", 1)[0] + " …"


def _passage_text(passage: dict[str, Any]) -> str:
    blocks = passage.get("blocks") or []
    text = " ".join(str(b.get("text") or "") for b in blocks if isinstance(b, dict))
    return text or str(passage.get("content") or passage.get("text") or "")


def build_sources(results: list[dict[str, Any]], max_sources: int = MAX_SOURCES) -> list[Source]:
    """Number the shown papers as their cards are: [1] is card #1.

    Papers shown again by a follow-up keep the number they first had
    (card_number), so "compare #1 and #3" cites [1] and [3].
    """
    sources = []
    for paper in (results or [])[:max_sources]:
        if not isinstance(paper, dict) or not paper.get("document_id"):
            continue
        parts = []
        if paper.get("abstract"):
            parts.append("Abstract: " + _clip(paper["abstract"], MAX_ABSTRACT_CHARS))
        for passage in (paper.get("relevant_passages") or [])[:PASSAGES_PER_SOURCE]:
            if isinstance(passage, dict):
                text = _clip(_passage_text(passage), MAX_PASSAGE_CHARS)
                if text:
                    page = passage.get("page_number") or passage.get("page_start")
                    parts.append(f"Passage{f' (p. {page})' if page else ''}: {text}")
        date = str(paper.get("published_date") or "")
        card_number = paper.get("card_number")
        sources.append(Source(
            number=card_number if isinstance(card_number, int) else len(sources) + 1,
            document_id=str(paper["document_id"]),
            title=_clip(paper.get("title") or "Untitled paper", 300),
            year=date[:4] if date[:4].isdigit() else None,
            source_name=paper.get("source_name"),
            text="\n".join(parts) or "(no text available)",
        ))
    return sources


def build_answer_prompt(
    *,
    message: str,
    searched_for: str,
    filters: dict[str, Any] | None,
    sources: list[Source],
    history: list[dict[str, Any]] | None = None,
    about_shown_papers: bool = False,
) -> str:
    turns = []
    for turn in (history or [])[-MAX_HISTORY_TURNS:]:
        turns.append(f"User: {turn.get('message')}")
        if turn.get("answer"):
            turns.append(f"Assistant: {_clip(turn['answer'], MAX_HISTORY_ANSWER_CHARS)}")
    numbered = "\n\n".join(
        f"[{s.number}] {s.title}"
        + (f" ({s.year}" + (f", {s.source_name}" if s.source_name else "") + ")" if s.year else "")
        + f"\n{s.text}"
        for s in sources
    )
    if about_shown_papers:
        scope = ("The user is asking about papers shown earlier in this conversation; they keep the numbers "
                 f'they were shown with. Their passages below were matched to: "{searched_for}"')
    else:
        scope = f'The library was searched for "{searched_for}"'
        if filters:
            scope += f" with filters {filters}"
    return (
        "You are a research assistant answering questions about academic papers from the user's library.\n"
        "Rules:\n"
        "- Use ONLY the numbered sources below. Do not use outside knowledge, and never mention papers that are not listed.\n"
        "- Cite the sources behind every claim with their numbers in square brackets, e.g. [1] or [2, 3].\n"
        "- If the sources do not answer the question, say so plainly and say what they do cover. Do not guess.\n"
        "- Answer the user's latest message directly, in the context of the conversation. "
        "Be concise: 80 to 220 words, short paragraphs or a short bullet list. Use **bold** sparingly.\n"
        "- No title, no reference list at the end, no preamble such as \"Based on the sources\".\n"
        f"- After the answer, write the line {FOLLOW_UP_MARKER} and then {MAX_FOLLOW_UPS} follow-up questions, "
        "one per line, without numbering or bullets. They are buttons the user clicks to ask next, and they are "
        "answered from these same papers, so:\n"
        "  - Each one names what it is about: the paper number (\"paper 2\", \"papers 1 and 3\") and a concrete "
        "method, dataset, measure or finding taken from the sources. Never a vague question such as "
        "\"What are the implications?\" or \"What are future trends?\".\n"
        "  - Cover different needs: one compares two or more papers (results, methods or data); one asks for a "
        "detail a researcher needs to reuse the work (dataset, features, model, evaluation or reported numbers); "
        "one asks about the limitations or open problems the papers report.\n"
        "  - Do not ask what the answer above already says, about papers or topics not listed, or for opinions, "
        "advice, code or anything outside these papers.\n"
        "  - At most 15 words each, in the user's language, as the user would type them.\n\n"
        + (("Conversation so far:\n" + "\n".join(turns) + "\n\n") if turns else "")
        + f"{scope}. Sources:\n\n{numbered}\n\n"
        f"User's latest message: {message}\n\nAnswer:"
    )


# ---------------------------------------------------------------- output

def split_answer(raw: str) -> tuple[str, list[str]]:
    """Answer text and follow-up questions from the model's full output."""
    text, _, tail = str(raw or "").partition(FOLLOW_UP_MARKER)
    follow_ups = []
    for line in tail.splitlines():
        line = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", line).strip().strip('"')
        if 5 <= len(line) <= 200 and line not in follow_ups:
            follow_ups.append(line)
    return text.strip(), follow_ups[:MAX_FOLLOW_UPS]


def cited_sources(text: str, sources: list[Source]) -> list[dict[str, Any]]:
    """The sources the answer actually cites, in number order (unknown numbers ignored)."""
    by_number = {s.number: s for s in sources}
    used: set[int] = set()
    for match in _CITATION.finditer(text or ""):
        for part in re.split(r"\s*,\s*", match.group(1)):
            bounds = re.split(r"\s*[–-]\s*", part)
            try:
                lo, hi = int(bounds[0]), int(bounds[-1])
            except ValueError:
                continue
            for n in range(lo, min(hi, lo + MAX_SOURCES_SHOWN_PAPERS) + 1):
                if n in by_number:
                    used.add(n)
    return [by_number[n].citation() for n in sorted(used)]


def _default_stream(prompt: str) -> Iterator[str]:
    from research_core.providers.llm.routed_provider import RoutedLLMProvider  # noqa: PLC0415

    provider = RoutedLLMProvider(role="master_supervisor", requires_streaming=True, max_output_tokens=900)
    yield from provider.generate_stream(prompt, temperature=0.2)


_DONE = object()


def stream_answer(
    prompt: str,
    sources: list[Source],
    *,
    stream: Callable[[str], Iterator[str]] | None = None,
    deadline_seconds: float = ANSWER_DEADLINE_SECONDS,
    first_token_seconds: float = FIRST_TOKEN_TIMEOUT_SECONDS,
    context: Context | None = None,
    step: str | None = None,
) -> Iterator[str | Answer]:
    """Yield visible answer text as it arrives, then the finished Answer.

    The model runs in its own thread (with this request's context, so usage is
    counted for the right person) and is abandoned at the deadline: whatever was
    written by then is kept and marked truncated. Raises when nothing at all was
    written (no provider, or every provider failed).
    """
    pieces: queue.Queue = queue.Queue()
    # The caller passes the request's context, captured while the request was
    # being handled, so AI usage is counted for the person who asked.
    ctx = context.copy() if context is not None else copy_context()

    def produce() -> None:
        try:
            from usage_tracking import track_step  # noqa: PLC0415

            with track_step(step or "chat_answer"):
                for chunk in (stream or _default_stream)(prompt):
                    if chunk:
                        pieces.put(chunk)
            pieces.put(_DONE)
        except Exception as error:  # noqa: BLE001 - reported to the reader below
            pieces.put(error)

    threading.Thread(target=lambda: ctx.run(produce), name="chat-answer", daemon=True).start()

    started = time.monotonic()
    raw = ""
    shown = 0  # characters of raw already sent to the browser
    status = "done"
    while True:
        waited = time.monotonic() - started
        limit = (first_token_seconds if not raw else deadline_seconds) - waited
        if limit <= 0:
            status = "truncated"
            break
        try:
            item = pieces.get(timeout=limit)
        except queue.Empty:
            status = "truncated"
            break
        if item is _DONE:
            break
        if isinstance(item, Exception):
            if not raw:
                raise item
            status = "truncated"
            break
        raw += item
        if len(raw) > MAX_ANSWER_CHARS:
            status = "truncated"
            break
        # Send everything up to the marker; hold back a tail that could be its start.
        cut = raw.find(FOLLOW_UP_MARKER)
        visible_end = cut if cut >= 0 else max(shown, len(raw) - len(FOLLOW_UP_MARKER))
        if visible_end > shown:
            yield raw[shown:visible_end]
            shown = visible_end

    if not raw.strip():
        raise TimeoutError("No answer was written in time.")
    text, follow_ups = split_answer(raw)
    head = raw.partition(FOLLOW_UP_MARKER)[0].rstrip()
    if len(head) > shown:
        yield head[shown:]  # the held-back tail (the browser shows the final text on "done")
    if status == "truncated" and text and not text.endswith(("…", ".")):
        yield " …"
        text += " …"
    yield Answer(text=text, follow_ups=follow_ups, citations=cited_sources(text, sources), status=status)
