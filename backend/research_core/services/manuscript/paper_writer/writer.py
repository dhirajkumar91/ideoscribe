"""Section and front-matter writing for research proposal papers."""

from __future__ import annotations

import re
from typing import Any

from research_core.providers.llm.base import LLMProvider
from research_core.services.manuscript.paper_writer.templates import PLAN_BY_TYPE, section_word_target
from research_core.services.manuscript.paper_writer.text_utils import (
    normalize_citations,
    strip_leading_heading,
    word_count,
)
from research_core.utils.json_parser import parse_json_response

_WRITING_RULES = """\
WRITING RULES (all mandatory):
1. This is a RESEARCH PROPOSAL. The proposed work has NOT been carried out. Never report results,
   measurements or performance of the proposed approach. Use the future tense for proposed work
   ("we will", "the study will").
2. Facts about prior work come ONLY from the FACT CARDS. Cite each one with its key in square
   brackets right after the claim, for example: ... improves robustness [smith2021robust]. Several
   sources: [smith2021robust][lee2022graph]. Use ONLY keys from the CITATION LIST. Never invent
   authors, years, papers, datasets or numbers.
3. Write entirely in your own words. Do not reuse the wording of the fact cards; paraphrase and
   synthesise. No direct quotations.
4. Formal academic English, clear and specific, varied sentence structure, no filler, no hype
   ("groundbreaking", "revolutionary"), no claims of novelty or superiority that are not argued.
5. Output the section BODY only, in Markdown. Do NOT repeat the section heading. Write mostly in
   well-developed paragraphs (blank line between paragraphs), as in a journal article; use "- " bullet
   lists only for short enumerations such as contributions or research questions. Optional sub-headings
   start with "### " and are NOT numbered (the typesetter numbers them). Never write tables or code
   blocks yourself: prepared figures and tables (if any) are listed below and placed with their markers.
6. Do not repeat what earlier sections already said; refer back briefly instead.
7. Formal quantities (a loss, a score, an entropy measure, a metric) may be defined as a display
   equation on a line of its own between $$ and $$, in LaTeX (e.g. $$H(W) = -\\sum_{w \\in V} p(w) \\log_2 p(w)$$),
   followed by a sentence explaining every symbol. Inline symbols use $...$. Use equations only where
   they add precision, at most three per section.
"""


def _format_cards(cards: list[dict[str, Any]]) -> str:
    if not cards:
        return "(no fact cards available for this section; rely on the gap record and avoid factual claims about prior work)"
    lines = []
    for card in cards:
        page = f" (p.{card['page']})" if card.get("page") else ""
        lines.append(f"- [{card['citation_key']}]{page} {card['kind']}: {card['fact']}")
    return "\n".join(lines)


def _format_citation_list(papers: list[dict[str, Any]], keys: set[str]) -> str:
    rows = []
    for paper in papers:
        if paper.get("citation_key") in keys:
            year = str(paper.get("published_date") or "")[:4] or "n.d."
            authors = paper.get("authors") or []
            who = f"{authors[0]}{' et al.' if len(authors) > 1 else ''}" if authors else "Unknown authors"
            rows.append(f"- {paper['citation_key']}: {who} ({year}), \"{paper['title']}\"")
    return "\n".join(rows) or "(none)"


def _format_gap(gap: dict[str, Any]) -> str:
    parts = [
        f"Title: {gap['title']}",
        f"Description: {gap['description']}",
        f"Research question: {gap['research_question'] or '(not stated; derive one from the description)'}",
        f"Dimension: {gap['primary_dimension']}",
    ]
    if gap.get("supporting_evidence"):
        parts.append("Evidence that the gap exists:\n" + "\n".join(f"  - {e}" for e in gap["supporting_evidence"]))
    if gap.get("contradicting_evidence"):
        parts.append(
            "Contradicting evidence / partial solutions:\n" + "\n".join(f"  - {e}" for e in gap["contradicting_evidence"])
        )
    if gap.get("known_limitations"):
        parts.append("Known limitations:\n" + "\n".join(f"  - {e}" for e in gap["known_limitations"]))
    if gap.get("unresolved_assumptions"):
        parts.append("Unresolved assumptions:\n" + "\n".join(f"  - {e}" for e in gap["unresolved_assumptions"]))
    if gap.get("final_notes"):
        parts.append(f"Researcher notes: {gap['final_notes']}")
    return "\n".join(parts)


def _format_development(dev: dict[str, Any]) -> str:
    if not dev:
        return ""
    blocks = []
    labels = {
        "hypothesis": "APPROVED HYPOTHESIS (from the development workspace; build on it)",
        "solution": "APPROVED SOLUTION DESIGN (follow it for the proposed approach)",
        "methodology": "APPROVED METHODOLOGY (follow it for the method and evaluation plan)",
    }
    for key, label in labels.items():
        item = dev.get(key)
        if item:
            body = "\n".join(f"  {k}: {v}" for k, v in item.items() if v not in (None, "", [], {}))
            blocks.append(f"{label}:\n{body}")
    return "\n\n".join(blocks)


def select_cards(
    cards: list[dict[str, Any]],
    section_type: str,
    limit: int,
) -> list[dict[str, Any]]:
    """Pick cards for a section: preferred kinds first, spread across as many papers as possible."""
    plan = PLAN_BY_TYPE.get(section_type)
    if plan is None or not plan.card_kinds:
        return []
    if section_type == "related_work":
        limit = int(limit * 1.5)
    preferred = [c for c in cards if c["kind"] in plan.card_kinds]
    others = [c for c in cards if c["kind"] not in plan.card_kinds]

    def round_robin(pool: list[dict[str, Any]]) -> list[dict[str, Any]]:
        by_paper: dict[str, list[dict[str, Any]]] = {}
        for card in pool:
            by_paper.setdefault(card["document_id"], []).append(card)
        ordered: list[dict[str, Any]] = []
        queues = list(by_paper.values())
        while queues:
            next_round = []
            for queue in queues:
                ordered.append(queue.pop(0))
                if queue:
                    next_round.append(queue)
            queues = next_round
        return ordered

    chosen = round_robin(preferred)[:limit]
    if len(chosen) < limit:
        chosen += round_robin(others)[: limit - len(chosen)]
    return chosen


def write_section(
    llm: LLMProvider,
    *,
    section: dict[str, Any],
    outline: list[dict[str, Any]],
    gap: dict[str, Any],
    development: dict[str, Any],
    papers: list[dict[str, Any]],
    cards: list[dict[str, Any]],
    earlier_sections: list[dict[str, Any]],
    length: str,
    author_note: str = "",
    extra_instruction: str = "",
    visuals_block: str = "",
    equation_start: int = 1,
) -> dict[str, Any]:
    section_type = section["section_type"]
    plan = PLAN_BY_TYPE.get(section_type)
    guidance = plan.guidance if plan else f"Write the '{section['heading']}' section of the proposal."
    target = section_word_target(section_type, length)
    allowed_keys = {c["citation_key"] for c in cards}

    outline_text = "\n".join(f"- {s['heading']}" for s in outline if s["section_type"] not in {"abstract", "references"})
    earlier_text = "\n".join(
        f"- {s['heading']}: {re.sub(r'\s+', ' ', s.get('content') or '')[:450]}..."
        for s in earlier_sections
        if (s.get("content") or "").strip()
    ) or "(this is the first section)"

    prompt = (
        "You are an experienced researcher writing one section of an original research proposal paper.\n\n"
        f"PAPER OUTLINE:\n{outline_text}\n\n"
        f"SECTION TO WRITE: {section['heading']}\n"
        f"WHAT THIS SECTION MUST DO: {guidance}\n"
        f"TARGET LENGTH: about {target} words.\n"
        + (f"RESEARCHER'S GUIDANCE: {author_note}\n" if author_note else "")
        + (f"REVISION REQUEST: {extra_instruction}\n" if extra_instruction else "")
        + f"\nVERIFIED RESEARCH GAP (the subject of this paper):\n{_format_gap(gap)}\n\n"
        + (f"{_format_development(development)}\n\n" if development else "")
        + f"FACT CARDS (paraphrased notes from library papers; cite their keys):\n{_format_cards(cards)}\n\n"
        + f"CITATION LIST (the only sources you may cite):\n{_format_citation_list(papers, allowed_keys)}\n\n"
        + f"EARLIER SECTIONS (summaries, do not repeat):\n{earlier_text}\n\n"
        + (f"{visuals_block}\n\n" if visuals_block else "")
        + f"EQUATION NUMBERING: display equations in this section are numbered from ({equation_start}); "
        f"refer to them as Eq. ({equation_start}), Eq. ({equation_start + 1}), ...\n\n"
        + _WRITING_RULES
    )

    response = llm.generate(prompt, temperature=0.45)
    body = strip_leading_heading(response.text or "", section["heading"])
    body, used_keys, dropped = normalize_citations(body, allowed_keys)
    if word_count(body) < 40:
        raise ValueError(f"The model returned an empty or very short draft for '{section['heading']}'.")
    return {
        "content": body,
        "citation_keys": used_keys,
        "generation_metadata": {
            "mode": "gap_paper_writer",
            "provider": response.provider,
            "model": response.model,
            "ai_generated": True,
            "target_words": target,
            "words": word_count(body),
            "fact_cards_used": [c["card_id"] for c in cards],
            "dropped_unknown_citations": dropped,
        },
    }


def write_front_matter(
    llm: LLMProvider,
    *,
    gap: dict[str, Any],
    sections: list[dict[str, Any]],
    citation_style: str,
) -> dict[str, Any]:
    """Title, abstract and keywords, written last from the finished body."""
    body = "\n\n".join(
        f"## {s['heading']}\n{re.sub(r'\[[a-z0-9_.:-]+\]', '', s.get('content') or '')[:1800]}"
        for s in sections
        if s["section_type"] not in {"abstract", "references"} and (s.get("content") or "").strip()
    )
    prompt = (
        "Below is the body of a research proposal paper. Write its front matter.\n"
        "- title: specific and informative, at most 18 words, no colon-separated hype, no 'Towards'.\n"
        "- abstract: one paragraph of 180-250 words covering context, the gap, the proposed approach, "
        "the evaluation plan and the expected contribution. It is a proposal: do not report results. "
        "No citations in the abstract. Use your own wording, do not copy sentences from the body.\n"
        f"- keywords: 4-6 keywords{' (IEEE Index Terms style)' if citation_style == 'IEEE' else ''}, most specific first.\n\n"
        f"RESEARCH GAP: {gap['title']}\n\nPAPER BODY:\n{body}\n\n"
        'Return JSON only: {"title": "...", "abstract": "...", "keywords": ["...", "..."]}'
    )
    response = llm.generate(prompt, temperature=0.3, response_mime_type="application/json")
    parsed = parse_json_response(response.text)
    if not isinstance(parsed, dict):
        raise ValueError("Front matter response was not a JSON object.")
    title = re.sub(r"\s+", " ", str(parsed.get("title") or "")).strip().strip('"')[:380]
    abstract = re.sub(r"\[[a-z0-9_.:-]+\]", "", str(parsed.get("abstract") or "")).strip()
    keywords = [re.sub(r"\s+", " ", str(k)).strip() for k in (parsed.get("keywords") or []) if str(k).strip()][:6]
    if len(title) < 3 or word_count(abstract) < 60:
        raise ValueError("Front matter response was missing a usable title or abstract.")
    return {
        "title": title,
        "abstract": abstract,
        "keywords": keywords,
        "generation_metadata": {"provider": response.provider, "model": response.model},
    }
