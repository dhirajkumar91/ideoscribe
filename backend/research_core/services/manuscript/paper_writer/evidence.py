"""Library evidence for the Gap-to-Paper writer.

Two steps keep the paper both grounded and original:

1. ``search_library`` finds indexed papers relevant to the gap (existing hybrid retrieval).
2. ``extract_fact_cards`` turns their passages into short facts *in new words*, each tied to its
   paper and page. Section writers only ever see these cards, never the source passages, so they
   have to write new sentences, and every fact keeps its citation.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from research_core.providers.llm.base import LLMProvider
from research_core.services.manuscript.citation_manager import _make_citation_key
from research_core.services.manuscript.paper_writer.text_utils import copies_source, word_count
from research_core.utils.json_parser import parse_json_response

CARD_KINDS = ("background", "finding", "method", "dataset", "metric", "limitation")
PAPERS_PER_CARD_BATCH = 3
MAX_CARDS_PER_PAPER = 6
MAX_CARD_WORDS = 60
_PASSAGE_CHARS = 900
_ABSTRACT_CHARS = 700

SearchFn = Callable[[str, int], dict[str, Any]]
# (question, document_ids, passages_per_document) -> {document_id: passages}
PassagesFn = Callable[[str, list[str], int], dict[str, list[dict[str, Any]]]]


def default_search(query: str, limit: int) -> dict[str, Any]:
    from retrieval.pipeline import search_research_papers

    return search_research_papers(query, limit=limit, passages_per_document=3, tables_per_document=1)


def default_passages_in_documents(query: str, document_ids: list[str], per_document: int) -> dict[str, list[dict[str, Any]]]:
    from retrieval.focused import passages_within_documents

    return passages_within_documents(query, document_ids, passages_per_document=per_document)


def build_queries(snapshot: dict[str, Any]) -> list[str]:
    """Up to three library queries that together cover the gap."""
    title = (snapshot.get("title") or "").strip()
    question = (snapshot.get("research_question") or "").strip()
    description = (snapshot.get("description") or "").strip()
    queries: list[str] = []
    for candidate in (
        title,
        question,
        f"{title} methods datasets evaluation" if title else description[:200],
    ):
        candidate = re.sub(r"\s+", " ", candidate).strip()[:300]
        if candidate and candidate.lower() not in {q.lower() for q in queries}:
            queries.append(candidate)
    return queries[:3] or [description[:300] or "research"]


def _passage_text(passage: dict[str, Any]) -> str:
    blocks = passage.get("blocks")
    if isinstance(blocks, list) and blocks:
        return " ".join(str(b.get("text") or "") for b in blocks if isinstance(b, dict))
    return str(passage.get("content") or passage.get("text") or "")


def _passage_page(passage: dict[str, Any]) -> int | None:
    page = passage.get("page_number") or passage.get("page_start")
    if page is None:
        blocks = passage.get("blocks")
        if isinstance(blocks, list):
            page = next((b.get("page_number") for b in blocks if isinstance(b, dict) and b.get("page_number")), None)
    try:
        return int(page) if page is not None else None
    except (TypeError, ValueError):
        return None


def papers_from_search(result: dict[str, Any], query: str) -> list[dict[str, Any]]:
    """Compact paper records (metadata + a few passages) from a search_research_papers result."""
    papers: list[dict[str, Any]] = []
    for doc in result.get("results") or []:
        doc_id = str(doc.get("document_id") or "")
        if not doc_id:
            continue
        passages = []
        for passage in doc.get("relevant_passages") or []:
            text = re.sub(r"\s+", " ", _passage_text(passage)).strip()
            if len(text) >= 80:
                passages.append({"text": text[:_PASSAGE_CHARS], "page": _passage_page(passage)})
        papers.append(
            {
                "document_id": doc_id,
                "title": doc.get("title") or "Untitled paper",
                "authors": list(doc.get("authors") or [])[:12],
                "published_date": str(doc.get("published_date") or "") or None,
                "source_name": doc.get("source_name"),
                "source_url": doc.get("source_url"),
                "abstract": re.sub(r"\s+", " ", str(doc.get("abstract") or "")).strip()[:_ABSTRACT_CHARS],
                "passages": passages[:3],
                "score": float(doc.get("document_relevance_score") or doc.get("relevance_score") or 0.0),
                "queries": [query],
            }
        )
    return papers


def papers_from_project(
    document_ids: list[str],
    library: dict[str, dict[str, Any]],
    passages: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """Paper records for the project's own library papers, in the project's order.

    Passages are those of each paper that best match the gap. A paper with neither passages nor an
    abstract (still being processed, or a scan without text) is left out: nothing could be cited.
    """
    papers: list[dict[str, Any]] = []
    for doc_id in document_ids:
        doc = library.get(doc_id)
        if doc is None:
            continue
        texts = []
        for passage in passages.get(doc_id) or []:
            text = re.sub(r"\s+", " ", _passage_text(passage)).strip()
            if len(text) >= 80:
                texts.append({"text": text[:_PASSAGE_CHARS], "page": _passage_page(passage)})
        abstract = re.sub(r"\s+", " ", str(doc.get("abstract") or "")).strip()[:_ABSTRACT_CHARS]
        if not texts and not abstract:
            continue
        papers.append(
            {
                "document_id": doc_id,
                "title": doc.get("title") or "Untitled paper",
                "authors": list(doc.get("authors") or [])[:12],
                "published_date": str(doc.get("published_date") or "") or None,
                "source_name": doc.get("source_name"),
                "source_url": doc.get("source_url"),
                "abstract": abstract,
                "passages": texts[:3],
                "score": 0.0,
                "queries": [],
                "from_project": True,
            }
        )
    return papers


def merge_papers(existing: list[dict[str, Any]], new: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_id = {p["document_id"]: p for p in existing}
    for paper in new:
        current = by_id.get(paper["document_id"])
        if current is None:
            by_id[paper["document_id"]] = paper
            continue
        current["score"] = max(current.get("score") or 0.0, paper.get("score") or 0.0)
        current["from_project"] = bool(current.get("from_project") or paper.get("from_project"))
        current["queries"] = list(dict.fromkeys([*current.get("queries", []), *paper.get("queries", [])]))
        seen = {p["text"][:120] for p in current.get("passages") or []}
        for passage in paper.get("passages") or []:
            if passage["text"][:120] not in seen and len(current["passages"]) < 4:
                current["passages"].append(passage)
                seen.add(passage["text"][:120])
    return list(by_id.values())


def select_papers(papers: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    """The papers to read and cite.

    The researcher's own project papers all come first, in the project's order (they chose them),
    even beyond ``limit``; the rest of the room goes to the most relevant papers found by search,
    papers found by several queries first.
    """
    usable = [p for p in papers if p.get("passages") or p.get("abstract")]
    own = [p for p in usable if p.get("from_project")]
    found = sorted(
        (p for p in usable if not p.get("from_project")),
        key=lambda p: (len(p.get("queries") or []), p.get("score") or 0.0),
        reverse=True,
    )
    return own + found[: max(0, limit - len(own))]


def assign_citation_keys(papers: list[dict[str, Any]]) -> None:
    """Give each paper a stable, unique citation key (same scheme as the citation manager)."""
    used: set[str] = set()
    for idx, paper in enumerate(papers, start=1):
        key = _make_citation_key(paper, idx)
        if not re.search(r"[a-z]", key[:1] or ""):
            key = f"ref{key}"
        base, suffix = key, ord("b")
        while key in used:
            key = f"{base}{chr(suffix)}"
            suffix += 1
        used.add(key)
        paper["citation_key"] = key


def _card_prompt(gap: dict[str, Any], batch: list[dict[str, Any]]) -> str:
    paper_blocks = []
    for idx, paper in enumerate(batch, start=1):
        lines = [f"PAPER P{idx}: {paper['title']}"]
        if paper.get("abstract"):
            lines.append(f"  Abstract (excerpt): {paper['abstract']}")
        for passage in paper.get("passages") or []:
            page = f"p.{passage['page']}" if passage.get("page") else "page unknown"
            lines.append(f"  Passage ({page}): {passage['text']}")
        paper_blocks.append("\n".join(lines))

    return (
        "You are a research assistant taking reading notes for a new paper about this research gap.\n"
        f"GAP: {gap.get('title')}\n"
        f"RESEARCH QUESTION: {gap.get('research_question') or '(not stated)'}\n\n"
        "From each paper below, extract up to "
        f"{MAX_CARDS_PER_PAPER} atomic facts that are useful for writing about this gap.\n"
        "RULES:\n"
        "1. Write every fact in your OWN words. Do not copy phrases from the passages; never reuse "
        "more than five consecutive words from the source. No quotation marks.\n"
        f"2. One fact per card, at most {MAX_CARD_WORDS - 20} words, self-contained and specific.\n"
        "3. Only state what the passage actually says. Keep numbers exactly as reported, with their "
        "unit and context. Never infer results that are not stated.\n"
        f"4. kind is one of: {', '.join(CARD_KINDS)}.\n"
        "5. page is the page number shown for the passage the fact comes from, or null.\n\n"
        + "\n\n".join(paper_blocks)
        + '\n\nReturn JSON only: {"cards": [{"paper": "P1", "kind": "finding", "fact": "...", "page": 3}]}'
    )


def extract_fact_cards(
    llm: LLMProvider,
    gap: dict[str, Any],
    batch: list[dict[str, Any]],
    *,
    start_index: int = 0,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fact cards for a batch of papers. Cards that copy their source are discarded.

    Returns (cards, stats) where stats counts kept/dropped cards for the progress log.
    """
    response = llm.generate(_card_prompt(gap, batch), temperature=0.1, response_mime_type="application/json")
    parsed = parse_json_response(response.text)
    raw_cards = parsed.get("cards") if isinstance(parsed, dict) else parsed
    if not isinstance(raw_cards, list):
        raise ValueError("Fact-card response did not contain a list of cards.")

    cards: list[dict[str, Any]] = []
    per_paper: dict[str, int] = {}
    copied = 0
    for item in raw_cards:
        if not isinstance(item, dict):
            continue
        match = re.match(r"^\s*P?(\d+)\s*$", str(item.get("paper") or ""))
        if not match or not (1 <= int(match.group(1)) <= len(batch)):
            continue
        paper = batch[int(match.group(1)) - 1]
        fact = re.sub(r"\s+", " ", str(item.get("fact") or "")).strip().strip('"')
        if not fact or word_count(fact) > MAX_CARD_WORDS:
            continue
        source_text = " ".join([paper.get("abstract") or "", *(p["text"] for p in paper.get("passages") or [])])
        if copies_source(fact, source_text):
            copied += 1
            continue
        if per_paper.get(paper["document_id"], 0) >= MAX_CARDS_PER_PAPER:
            continue
        kind = str(item.get("kind") or "finding").lower()
        page = item.get("page")
        cards.append(
            {
                "card_id": f"c{start_index + len(cards) + 1}",
                "document_id": paper["document_id"],
                "citation_key": paper["citation_key"],
                "kind": kind if kind in CARD_KINDS else "finding",
                "fact": fact,
                "page": page if isinstance(page, int) and page > 0 else None,
            }
        )
        per_paper[paper["document_id"]] = per_paper.get(paper["document_id"], 0) + 1

    return cards, {
        "kept": len(cards),
        "dropped_copied": copied,
        "model": getattr(response, "model", None),
        "provider": getattr(response, "provider", None),
    }


def gap_context(snapshot: dict[str, Any]) -> dict[str, Any]:
    """The parts of the immutable gap snapshot the writer uses, trimmed for prompts."""

    def evidence_lines(items: list[Any], limit: int) -> list[str]:
        lines = []
        for ev in (items or [])[:limit]:
            if isinstance(ev, dict):
                text = str(ev.get("explanation") or "").strip()
                if text:
                    lines.append(text[:400])
            elif ev:
                lines.append(str(ev)[:400])
        return lines

    return {
        "title": snapshot.get("title") or "",
        "description": (snapshot.get("description") or "")[:2500],
        "research_question": snapshot.get("research_question") or "",
        "primary_dimension": snapshot.get("primary_dimension") or "general",
        "supporting_evidence": evidence_lines(snapshot.get("supporting_evidence"), 8),
        "contradicting_evidence": evidence_lines(snapshot.get("contradicting_evidence"), 5),
        "known_limitations": [str(x)[:300] for x in (snapshot.get("known_limitations") or [])[:8]],
        "unresolved_assumptions": [str(x)[:300] for x in (snapshot.get("unresolved_assumptions") or [])[:8]],
        "final_notes": (snapshot.get("final_notes") or "")[:1200],
    }


def to_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, indent=1, default=str)
