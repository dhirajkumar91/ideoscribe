"""Typesetting model of a manuscript version, shared by the PDF and DOCX exporters.

``build_paper`` turns an immutable version (title, sections in light Markdown, citations, figure /
table specs) into a renderer-neutral structure:

- citations numbered in reading order (text and table cells alike) and rendered in the version's
  style: "[1], [2]" (IEEE, ACM), "[1,2]" (Vancouver) or "(Smith et al., 2021)" (APA 7, Chicago);
- sections numbered from their headings, sub-headings numbered 5.1, 5.2, ...;
- display equations numbered (1), (2), ... across the paper;
- figures and tables resolved from their markers, numbered as stored on the visual;
- the reference list with only the sources that are cited.
"""

from __future__ import annotations

import re
from typing import Any

from research_core.services.manuscript.citation_manager import format_citation_entry
from research_core.services.manuscript.paper_markup import (
    VISUAL_MARKER,
    parse_blocks,
    split_section_heading,
)

NUMERIC_STYLES = {"IEEE", "ACM", "Vancouver"}
_CITE_RUN = re.compile(r"(?:\[[A-Za-z0-9_.:-]+\])+")
_ONE_CITE = re.compile(r"\[([A-Za-z0-9_.:-]+)\]")
_KEY_SHAPE = re.compile(r"^[a-z][a-z_-]*(19|20)\d{2}[a-z0-9_.:-]*$")
_DOC_TYPE_LABEL = {
    "research_proposal": "Research Proposal",
    "research_article": "Research Article",
    "systematic_review": "Systematic Review",
    "technical_report": "Technical Report",
}


# ---------------------------------------------------------------- citations


def _visual_keys(visual: dict[str, Any]) -> list[str]:
    keys: list[str] = []
    if visual.get("kind") == "table":
        for row in visual.get("rows") or []:
            for cell in row:
                keys.extend(_ONE_CITE.findall(str(cell)))
    elif visual.get("figure_type") == "gapmap":
        for item in (visual.get("spec") or {}).get("addressed") or []:
            keys.extend(item.get("keys") or [])
    return keys


def citation_order(
    sections: list[dict[str, Any]], known_keys: set[str], visuals: dict[str, dict[str, Any]] | None = None
) -> list[str]:
    """Keys in order of first citation; a figure/table counts where its marker stands."""
    visuals = visuals or {}
    order: list[str] = []
    token = re.compile(r"\[([A-Za-z0-9_.:-]+)\]|" + VISUAL_MARKER.pattern)
    for sec in sections:
        if sec.get("section_type") == "references":
            continue
        for match in token.finditer(sec.get("content") or ""):
            found = [match.group(1)] if match.group(1) else _visual_keys(visuals.get((match.group(3) or "").lower()) or {})
            for key in found:
                if key in known_keys and key not in order:
                    order.append(key)
    return order


def author_date(meta: dict[str, Any]) -> str:
    authors = [str(a).strip() for a in (meta.get("authors") or []) if str(a).strip()]
    surname = authors[0].split()[-1] if authors else "Anon."
    who = surname if len(authors) <= 1 else (f"{surname} & {authors[1].split()[-1]}" if len(authors) == 2 else f"{surname} et al.")
    year = str(meta.get("year") or str(meta.get("published_date") or "")[:4] or "n.d.")
    return f"{who}, {year}"


def cite_label(keys: list[str], *, style: str, numbers: dict[str, int], metas: dict[str, dict[str, Any]]) -> str:
    keys = [k for k in dict.fromkeys(keys) if k in numbers]
    if not keys:
        return ""
    if style in NUMERIC_STYLES:
        nums = sorted({numbers[k] for k in keys})
        if style == "Vancouver":
            return "[" + ",".join(str(n) for n in nums) + "]"
        return ", ".join(f"[{n}]" for n in nums)
    return "(" + "; ".join(author_date(metas.get(k) or {}) for k in keys) + ")"


def render_citations(text: str, *, style: str, numbers: dict[str, int], metas: dict[str, dict[str, Any]]) -> str:
    """Replace "[key][key2]" runs with the style's in-text citation.

    Keys that look like citation keys but resolve to nothing are removed; other bracketed text
    ("[RQ1]", "x[t]") is kept as written.
    """

    def replace(match: re.Match[str]) -> str:
        found = _ONE_CITE.findall(match.group(0))
        label = cite_label(found, style=style, numbers=numbers, metas=metas)
        if label:
            return label
        return "" if all(_KEY_SHAPE.match(k) for k in found) else match.group(0)

    out = _CITE_RUN.sub(replace, text or "")
    return re.sub(r"[ \t]+([.,;:])", r"\1", out)


# ---------------------------------------------------------------- paper model


def build_paper(
    *,
    title: str,
    abstract: str,
    keywords: list[str],
    sections: list[dict[str, Any]],
    citations: list[dict[str, Any]],
    citation_style: str,
    visuals: list[dict[str, Any]] | None = None,
    authors: str = "",
    affiliation: str = "",
    manuscript_type: str = "",
    target_venue: str = "",
    draft: bool = False,
) -> dict[str, Any]:
    style = citation_style or "IEEE"
    visual_by_key = {v["key"]: v for v in visuals or [] if v.get("key")}
    by_key = {c["citation_key"]: c for c in citations}
    metas = {k: dict(c.get("bibliographic_metadata") or {}) for k, c in by_key.items()}
    order = citation_order(sections, set(by_key), visual_by_key)
    numbers = {key: idx for idx, key in enumerate(order, start=1)}

    def cite_text(text: str) -> str:
        return render_citations(text, style=style, numbers=numbers, metas=metas)

    def cite_keys(keys: list[str]) -> str:
        return cite_label(keys, style=style, numbers=numbers, metas=metas)

    abstract_text = (abstract or "").strip() or next(
        (s.get("content") for s in sections if s.get("section_type") == "abstract" and s.get("content")), ""
    )

    body: list[dict[str, Any]] = []
    equation_no = 0
    placed: set[str] = set()
    for sec in sorted(sections, key=lambda s: s.get("sort_order", 0)):
        if sec.get("section_type") in {"abstract", "references"}:
            continue
        content = (sec.get("content") or "").strip()
        if not content:
            continue
        number, name = split_section_heading(sec.get("heading") or "Section")
        blocks: list[dict[str, Any]] = []
        sub_no = 0
        for block in parse_blocks(cite_text(content)):
            kind = block["t"]
            if kind == "h3":
                sub_no += 1
                blocks.append({**block, "number": f"{number}.{sub_no}" if number else ""})
            elif kind == "eq":
                equation_no += 1
                blocks.append({**block, "number": equation_no})
            elif kind == "visual":
                visual = visual_by_key.get(block["key"])
                if visual is None or visual.get("kind") != block["kind"] or block["key"] in placed:
                    continue
                placed.add(block["key"])
                if visual["kind"] == "table":
                    blocks.append({
                        "t": "table", "number": visual.get("number"), "caption": cite_text(visual.get("caption") or ""),
                        "columns": list(visual.get("columns") or []),
                        "rows": [[cite_text(str(c)) for c in row] for row in visual.get("rows") or []],
                    })
                else:
                    blocks.append({"t": "figure", "number": visual.get("number"), "caption": cite_text(visual.get("caption") or ""),
                                   "visual": visual})
            elif kind == "mdtable":
                blocks.append({"t": "table", "number": None, "caption": "", "columns": block["header"], "rows": block["rows"]})
            else:
                blocks.append(block)
        body.append({"number": number, "title": name, "heading": sec.get("heading") or name, "blocks": blocks})

    ref_keys = order if style in NUMERIC_STYLES else sorted(order, key=lambda k: author_date(metas.get(k) or {}))
    references = []
    for key in ref_keys:
        cite = by_key[key]
        entry = format_citation_entry(
            meta=metas.get(key) or {},
            style=style,  # type: ignore[arg-type]
            number=None,
            doi=cite.get("doi"),
            source_url=cite.get("source_url"),
        )
        if style == "Vancouver":
            label = f"{numbers[key]}."
        elif style in NUMERIC_STYLES:
            label = f"[{numbers[key]}]"
        else:
            label = ""
        references.append({"key": key, "number": numbers[key], "label": label, "text": entry})

    doc_type = _DOC_TYPE_LABEL.get(manuscript_type or "", "")
    return {
        "title": (title or "Untitled manuscript").strip(),
        "authors": (authors or "").strip(),
        "affiliation": (affiliation or "").strip(),
        "doc_type": doc_type,
        "draft": draft,
        "target_venue": (target_venue or "").strip(),
        "abstract": cite_text(abstract_text),
        "keywords": [k for k in keywords or [] if k],
        "keywords_label": "Index Terms" if style == "IEEE" else "Keywords",
        "style": style,
        "sections": body,
        "references": references,
        "cite_keys": cite_keys,
    }
