"""Figures and tables for a research proposal, planned before the sections are written.

Two AI calls return strict JSON *specifications* (never images and never results):
- design  — hypotheses table, architecture/pipeline figure, evaluation-design table, work-plan Gantt
- context — related-work comparison table, research-gap map, threats-to-validity table

Every spec is validated and cleaned here: unknown citation keys are dropped, sizes are capped,
graphs are made acyclic. A spec that cannot be repaired is skipped (logged), never fatal.
Exporters draw the figures deterministically from the stored spec (see ``figures.py``).
Sections are written afterwards and told which visuals they contain, their numbers and their
markers (``{{table:hypotheses}}``), so the prose and the visuals agree.
"""

from __future__ import annotations

import re
from typing import Any

from research_core.providers.llm.base import LLMProvider
from research_core.services.manuscript.paper_markup import VISUAL_MARKER
from research_core.services.manuscript.paper_writer.templates import PROPOSAL_SECTIONS
from research_core.services.manuscript.paper_writer.text_utils import normalize_citations
from research_core.utils.json_parser import parse_json_response

# key -> (kind, section it belongs to, planning step)
VISUAL_DEFS: dict[str, tuple[str, str, str]] = {
    "related": ("table", "related_work", "context"),
    "gapmap": ("figure", "problem_statement", "context"),
    "hypotheses": ("table", "research_objectives", "design"),
    "pipeline": ("figure", "methodology", "design"),
    "design": ("table", "experimental_setup", "design"),
    "timeline": ("figure", "experimental_setup", "design"),
    "threats": ("table", "limitations", "context"),
}
_SECTION_ORDER = {plan.section_type: i for i, plan in enumerate(PROPOSAL_SECTIONS)}
_ROLES = {"input", "process", "model", "output", "evaluation"}
_THREAT_TYPES = {"internal": "Internal", "external": "External", "construct": "Construct", "conclusion": "Conclusion",
                 "statistical": "Conclusion", "ecological": "External"}


# ---------------------------------------------------------------- small cleaners


def _clean(value: Any, limit: int = 240) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    text = re.sub(r"[*`#]+", "", text)  # no markdown inside cells and labels
    if len(text) > limit:
        text = text[: limit - 1].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return text


def _cell(value: Any, allowed: set[str], limit: int = 240) -> str:
    text, _, _ = normalize_citations(_clean(value, limit), allowed)
    return text.strip()


def _caption(value: Any, default: str) -> str:
    text = _clean(value, 200).rstrip(".")
    return (text or default) + "."


def _surname(paper: dict[str, Any]) -> str:
    authors = [str(a).strip() for a in paper.get("authors") or [] if str(a).strip()]
    if not authors:
        return _clean(paper.get("title"), 40)
    surname = authors[0].split()[-1]
    return f"{surname} et al." if len(authors) > 1 else surname


# ---------------------------------------------------------------- validators (spec -> visual or None)


def _table(key: str, caption: str, columns: list[str], rows: list[list[str]]) -> dict[str, Any] | None:
    rows = [r for r in rows if sum(1 for c in r if c) >= max(2, len(columns) - 1)]
    if len(rows) < 2:
        return None
    kind, section_type, _ = VISUAL_DEFS[key]
    return {"key": key, "kind": kind, "section_type": section_type, "caption": caption, "columns": columns, "rows": rows}


def build_hypotheses(raw: Any, allowed: set[str]) -> dict[str, Any] | None:
    raw = raw if isinstance(raw, dict) else {}
    rows = []
    for n, item in enumerate((raw.get("rows") or [])[:5], start=1):
        if not isinstance(item, dict):
            continue
        rows.append([
            _clean(item.get("id"), 6) or f"H{n}",
            _cell(item.get("statement"), allowed, 260),
            _cell(item.get("independent"), allowed, 160),
            _cell(item.get("dependent"), allowed, 160),
            _cell(item.get("refuted_if"), allowed, 200),
        ])
    return _table("hypotheses", _caption(raw.get("caption"), "Research hypotheses and how each will be tested"),
                  ["ID", "Hypothesis", "Independent variable", "Measured outcome", "Refuted if"], rows)


def build_design(raw: Any, allowed: set[str]) -> dict[str, Any] | None:
    raw = raw if isinstance(raw, dict) else {}
    rows = []
    for item in (raw.get("rows") or [])[:9]:
        if isinstance(item, dict) and item.get("aspect") and item.get("plan"):
            rows.append([_clean(item.get("aspect"), 40), _cell(item.get("plan"), allowed, 320)])
    return _table("design", _caption(raw.get("caption"), "Summary of the evaluation design"), ["Aspect", "Plan"], rows)


def build_threats(raw: Any, allowed: set[str]) -> dict[str, Any] | None:
    raw = raw if isinstance(raw, dict) else {}
    rows = []
    for item in (raw.get("rows") or [])[:7]:
        if not isinstance(item, dict):
            continue
        kind = _THREAT_TYPES.get(_clean(item.get("type"), 20).lower(), "Internal")
        rows.append([_cell(item.get("threat"), allowed, 220), kind, _cell(item.get("mitigation"), allowed, 260)])
    return _table("threats", _caption(raw.get("caption"), "Threats to validity and planned mitigations"),
                  ["Threat", "Type", "Mitigation"], rows)


def build_related(raw: Any, papers: list[dict[str, Any]]) -> dict[str, Any] | None:
    raw = raw if isinstance(raw, dict) else {}
    by_key = {p["citation_key"]: p for p in papers if p.get("citation_key")}
    allowed = set(by_key)
    rows, seen = [], set()
    for item in (raw.get("rows") or [])[:12]:
        if not isinstance(item, dict):
            continue
        key = str(item.get("key") or "").strip().strip("[]")
        if key not in by_key or key in seen:
            continue
        seen.add(key)
        rows.append([
            f"{_surname(by_key[key])} [{key}]",
            _cell(item.get("approach"), allowed, 180),
            _cell(item.get("data"), allowed, 120) or "Not reported",
            _cell(item.get("finding"), allowed, 200),
            _cell(item.get("limitation"), allowed, 180) or "Not discussed",
        ])
    return _table("related", _caption(raw.get("caption"), "Comparison of the most relevant prior work"),
                  ["Study", "Approach", "Data", "Key finding", "Limitation"], rows)


def build_pipeline(raw: Any) -> dict[str, Any] | None:
    raw = raw if isinstance(raw, dict) else {}
    nodes, ids = [], set()
    for n, item in enumerate((raw.get("nodes") or [])[:10], start=1):
        if not isinstance(item, dict):
            continue
        node_id = re.sub(r"[^A-Za-z0-9_-]", "", str(item.get("id") or f"n{n}"))[:20] or f"n{n}"
        label = _clean(item.get("label"), 70)
        if not label or node_id in ids:
            continue
        role = str(item.get("role") or item.get("group") or "process").lower()
        nodes.append({"id": node_id, "label": label, "group": role if role in _ROLES else "process"})
        ids.add(node_id)
    edges, pairs = [], set()
    for item in (raw.get("edges") or [])[:16]:
        if not isinstance(item, dict):
            continue
        a, b = str(item.get("from") or ""), str(item.get("to") or "")
        if a in ids and b in ids and a != b and (a, b) not in pairs:
            pairs.add((a, b))
            edges.append({"from": a, "to": b, "label": _clean(item.get("label"), 24)})
    if len(nodes) < 3 or len(edges) < 2:
        return None
    return {"key": "pipeline", "kind": "figure", "figure_type": "flow", "section_type": "methodology",
            "caption": _caption(raw.get("caption"), "Overview of the proposed approach"),
            "spec": {"nodes": nodes, "edges": edges}}


def build_timeline(raw: Any) -> dict[str, Any] | None:
    raw = raw if isinstance(raw, dict) else {}
    tasks = []
    for item in (raw.get("tasks") or [])[:10]:
        if not isinstance(item, dict):
            continue
        try:
            start, end = int(item.get("start")), int(item.get("end"))
        except (TypeError, ValueError):
            continue
        start, end = max(1, min(start, 36)), max(1, min(end, 36))
        if end < start:
            start, end = end, start
        label = _clean(item.get("label"), 60)
        if label:
            tasks.append({"label": label, "start": start, "end": end, "phase": _clean(item.get("phase"), 24) or "Plan"})
    phases = list(dict.fromkeys(t["phase"] for t in tasks))
    if len(phases) > 6:  # fold extra phases instead of inventing more colours
        keep = set(phases[:5])
        for task in tasks:
            if task["phase"] not in keep:
                task["phase"] = "Other"
    if len(tasks) < 3:
        return None
    months = max(t["end"] for t in tasks)
    return {"key": "timeline", "kind": "figure", "figure_type": "gantt", "section_type": "experimental_setup",
            "caption": _caption(raw.get("caption"), "Planned work schedule (months)"),
            "spec": {"tasks": tasks, "months": months}}


def build_gapmap(raw: Any, allowed: set[str], gap_title: str) -> dict[str, Any] | None:
    raw = raw if isinstance(raw, dict) else {}
    addressed = []
    for item in (raw.get("addressed") or [])[:5]:
        if isinstance(item, dict) and _clean(item.get("label")):
            keys = [k for k in (str(x).strip().strip("[]") for x in item.get("keys") or []) if k in allowed]
            addressed.append({"label": _clean(item.get("label"), 90), "keys": list(dict.fromkeys(keys))[:3]})
    open_items = [_clean(o, 90) for o in (raw.get("open") or [])[:4] if _clean(o)]
    if len(addressed) < 2 or len(open_items) < 1:
        return None
    return {"key": "gapmap", "kind": "figure", "figure_type": "gapmap", "section_type": "problem_statement",
            "caption": _caption(raw.get("caption"), "What prior work addresses and what remains open"),
            "spec": {"center": _clean(raw.get("center"), 90) or _clean(gap_title, 90), "addressed": addressed,
                     "open": open_items}}


# ---------------------------------------------------------------- prompts


def _cards_text(cards: list[dict[str, Any]], kinds: set[str] | None, limit: int) -> str:
    chosen = [c for c in cards if kinds is None or c["kind"] in kinds][:limit]
    return "\n".join(f"- [{c['citation_key']}] {c['kind']}: {c['fact']}" for c in chosen) or "(none)"


def _papers_text(papers: list[dict[str, Any]]) -> str:
    return "\n".join(
        f"- {p['citation_key']}: {_surname(p)} ({str(p.get('published_date') or '')[:4] or 'n.d.'}), \"{p['title']}\""
        for p in papers if p.get("citation_key")
    )


_COMMON = (
    "This is a RESEARCH PROPOSAL: nothing has been run yet. Never state results, scores or measured "
    "values of the proposed work. Facts about prior work must come from the FACT CARDS and carry their "
    "citation key in square brackets, e.g. [smith2021robust]; use only keys from the PAPERS list. Write "
    "concise, specific phrases in your own words (no full paragraphs, no markdown)."
)


def plan_design_visuals(
    llm: LLMProvider,
    *,
    gap_text: str,
    development_text: str,
    cards: list[dict[str, Any]],
    papers: list[dict[str, Any]],
    author_note: str = "",
) -> tuple[list[dict[str, Any]], list[str]]:
    allowed = {p["citation_key"] for p in papers if p.get("citation_key")}
    prompt = (
        "You are planning the figures and tables of a research proposal paper.\n\n"
        f"RESEARCH GAP:\n{gap_text}\n\n"
        + (f"{development_text}\n\n" if development_text else "")
        + (f"RESEARCHER'S GUIDANCE: {author_note}\n\n" if author_note else "")
        + f"FACT CARDS:\n{_cards_text(cards, {'method', 'dataset', 'metric', 'finding'}, 40)}\n\n"
        f"PAPERS:\n{_papers_text(papers)}\n\n"
        f"{_COMMON}\n\n"
        "Return JSON only, with these four keys:\n"
        '{"hypotheses": {"caption": "...", "rows": [{"id": "H1", "statement": "one falsifiable sentence", '
        '"independent": "what is varied", "dependent": "what is measured and how", "refuted_if": "observable outcome"}]},\n'
        ' "pipeline": {"caption": "...", "nodes": [{"id": "n1", "label": "component, at most 8 words", '
        '"role": "input|process|model|output|evaluation"}], "edges": [{"from": "n1", "to": "n2", "label": "optional, at most 2 words"}]},\n'
        ' "design": {"caption": "...", "rows": [{"aspect": "Datasets", "plan": "..."}]},\n'
        ' "timeline": {"caption": "...", "tasks": [{"label": "task, at most 7 words", "start": 1, "end": 3, "phase": "short phase name"}]}}\n\n'
        "Requirements: 2-4 hypotheses. The pipeline is the architecture of the PROPOSED approach as a directed "
        "acyclic graph with 5-9 nodes flowing from inputs to evaluation. The design table has 6-8 rows covering "
        "datasets (only datasets named in the fact cards, cited, or a description of the data needed), baselines "
        "(from the cited work), metrics, data splits, repetitions/controls, ablations and the statistical test. "
        "The timeline has 5-8 tasks over 9-24 months grouped into 3-5 phases."
    )
    response = llm.generate(prompt, temperature=0.3, response_mime_type="application/json")
    parsed = parse_json_response(response.text)
    if not isinstance(parsed, dict):
        raise ValueError("The figure plan was not a JSON object.")
    built = {
        "hypotheses": build_hypotheses(parsed.get("hypotheses"), allowed),
        "pipeline": build_pipeline(parsed.get("pipeline")),
        "design": build_design(parsed.get("design"), allowed),
        "timeline": build_timeline(parsed.get("timeline")),
    }
    return [v for v in built.values() if v], [k for k, v in built.items() if not v]


def plan_context_visuals(
    llm: LLMProvider,
    *,
    gap_text: str,
    gap_title: str,
    cards: list[dict[str, Any]],
    papers: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[str]]:
    allowed = {p["citation_key"] for p in papers if p.get("citation_key")}
    prompt = (
        "You are preparing the literature comparison and the gap analysis visuals of a research proposal.\n\n"
        f"RESEARCH GAP:\n{gap_text}\n\n"
        f"FACT CARDS:\n{_cards_text(cards, None, 60)}\n\n"
        f"PAPERS:\n{_papers_text(papers)}\n\n"
        f"{_COMMON}\n\n"
        "Return JSON only, with these three keys:\n"
        '{"related": {"caption": "...", "rows": [{"key": "<citation key>", "approach": "...", "data": "...", '
        '"finding": "...", "limitation": "..."}]},\n'
        ' "gapmap": {"caption": "...", "center": "the gap in at most 10 words", "addressed": [{"label": "what prior '
        'work already covers, at most 12 words", "keys": ["<citation key>"]}], "open": ["what remains open, at most 12 words"]},\n'
        ' "threats": {"caption": "...", "rows": [{"threat": "...", "type": "Internal|External|Construct|Conclusion", '
        '"mitigation": "..."}]}}\n\n'
        "Requirements: one related-work row per paper that the fact cards describe well (at most 10), every cell "
        "grounded in that paper's fact cards; write 'Not reported' when the cards say nothing. The gap map has 2-5 "
        "addressed items (each with the keys of the papers that cover it) and 2-4 open items taken from the gap. "
        "The threats table has 4-6 rows covering internal, external and construct validity, each with a concrete "
        "mitigation."
    )
    response = llm.generate(prompt, temperature=0.25, response_mime_type="application/json")
    parsed = parse_json_response(response.text)
    if not isinstance(parsed, dict):
        raise ValueError("The literature-visuals plan was not a JSON object.")
    built = {
        "related": build_related(parsed.get("related"), papers),
        "gapmap": build_gapmap(parsed.get("gapmap"), allowed, gap_title),
        "threats": build_threats(parsed.get("threats"), allowed),
    }
    return [v for v in built.values() if v], [k for k, v in built.items() if not v]


# ---------------------------------------------------------------- numbering and section integration


def merge_visuals(existing: list[dict[str, Any]], new: list[dict[str, Any]]) -> list[dict[str, Any]]:
    keys = {v["key"] for v in new}
    return number_visuals([v for v in existing if v["key"] not in keys] + new)


def number_visuals(visuals: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Figures and tables are numbered separately, in reading order (section, then definition order)."""
    def_order = {k: i for i, k in enumerate(VISUAL_DEFS)}
    ordered = sorted(visuals, key=lambda v: (_SECTION_ORDER.get(v["section_type"], 99), def_order.get(v["key"], 99)))
    counters = {"figure": 0, "table": 0}
    for visual in ordered:
        counters[visual["kind"]] += 1
        visual["number"] = counters[visual["kind"]]
    return ordered


def label(visual: dict[str, Any]) -> str:
    return f"{'Fig.' if visual['kind'] == 'figure' else 'Table'} {visual['number']}"


def marker(visual: dict[str, Any]) -> str:
    return "{{" + f"{visual['kind']}:{visual['key']}" + "}}"


def _summary(visual: dict[str, Any]) -> str:
    if visual["kind"] == "table":
        rows = "; ".join(" | ".join(r) for r in visual["rows"][:6])
        return f"columns: {', '.join(visual['columns'])}; rows: {rows}"[:900]
    spec = visual.get("spec") or {}
    if visual.get("figure_type") == "flow":
        names = {n["id"]: n["label"] for n in spec.get("nodes") or []}
        return "components: " + "; ".join(f"{names[e['from']]} -> {names[e['to']]}" for e in spec.get("edges") or [])[:700]
    if visual.get("figure_type") == "gantt":
        return "tasks: " + "; ".join(f"{t['label']} (months {t['start']}-{t['end']}, {t['phase']})" for t in spec.get("tasks") or [])
    if visual.get("figure_type") == "gapmap":
        return ("addressed: " + "; ".join(a["label"] for a in spec.get("addressed") or [])
                + " | open: " + "; ".join(spec.get("open") or []))
    return ""


def section_visuals(visuals: list[dict[str, Any]], section_type: str) -> list[dict[str, Any]]:
    return [v for v in visuals if v.get("section_type") == section_type]


def visuals_prompt_block(visuals: list[dict[str, Any]], section_type: str) -> str:
    mine = section_visuals(visuals, section_type)
    if not mine:
        return ""
    lines = ["FIGURES AND TABLES IN THIS SECTION (already prepared; they are typeset where you put their marker):"]
    for v in mine:
        lines.append(
            f"- {label(v)}: {v['caption']} Contents: {_summary(v)}\n"
            f"  Put the marker {marker(v)} on a line of its own right after the paragraph that introduces it, and "
            f"refer to it in the text as \"{label(v)}\". Discuss what it shows; do not restate it row by row."
        )
    return "\n".join(lines)


def ensure_markers(content: str, visuals: list[dict[str, Any]]) -> str:
    """Make sure each of the section's visuals is placed exactly once (drop duplicates and unknown markers)."""
    known = {(v["kind"], v["key"]): v for v in visuals}
    seen: set[tuple[str, str]] = set()

    def keep(match: re.Match[str]) -> str:
        ident = (match.group(1), match.group(2).lower())
        if ident not in known or ident in seen:
            return ""
        seen.add(ident)
        return "\n\n" + marker(known[ident]) + "\n\n"

    text = VISUAL_MARKER.sub(keep, content or "")
    paragraphs = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    for ident, visual in known.items():
        if ident in seen:
            continue
        # After the first paragraph that mentions it ("Table 2"), else at the end of the section.
        mention = re.compile(rf"\b{'Fig(?:ure|\.)' if visual['kind'] == 'figure' else 'Table'}\s*{visual['number']}\b")
        at = next((i for i, p in enumerate(paragraphs) if mention.search(p) and not VISUAL_MARKER.fullmatch(p.strip())), None)
        paragraphs.insert(len(paragraphs) if at is None else at + 1, marker(visual))
    return "\n\n".join(p.strip() for p in paragraphs)
