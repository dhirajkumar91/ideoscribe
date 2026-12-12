"""Structured "research brief" for one paper in the search results.

The result card renders it as: an overview, why the paper matches the
search, the research aim, an "at a glance" fact sheet, what each part of
the paper covers, key findings (with page numbers), methodology, what the
tables and figures show, the authors' conclusion, limitations, next steps
and keywords.

Everything here is pure text handling: the prompt, cleaning of the model's
JSON, an evidence-only fallback when no model is available, and the mapping
back to the legacy summary fields that the API still returns.
"""

import re

# Bump when the brief's content changes; the page regenerates older briefs
# in saved chats once (frontend: isCurrentSummary in UserSearch.jsx).
BRIEF_VERSION = 2

MAX_EVIDENCE_CHARS = 14500
MAX_FINDINGS = 8
MAX_METHODS = 5
MAX_DATA_HIGHLIGHTS = 5
MAX_CONTENTS = 8
MAX_LIMITATIONS = 5
MAX_FUTURE_WORK = 5
MAX_TOPICS = 8

# at_a_glance keys the model fills, with the labels the UI shows, in order.
FACT_FIELDS = (
    ("paper_type", "Paper type"),
    ("field", "Field"),
    ("data", "Data"),
    ("setting", "Setting"),
    ("period", "Period"),
    ("approach", "Approach"),
    ("evaluation", "Evaluation"),
)

# Models write ids with non-breaking hyphens and spaces; normalize first.
_TYPOGRAPHY = str.maketrans({"‐": "-", "‑": "-", " ": " ", " ": " ", " ": " "})
# Full ids, and ids a model shortened ("97c3c09a-...").
_UUID_TEXT = r"(?:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|[0-9a-f]{8}-[0-9a-f-]*(?:\.{3}|…))"
_ID_LABEL = r"(?:document|doc|paper|chunk|passage|table|source)s?(?:[_ ]?id)?\s*[:#]?\s*"
# "(document <id>, FINDINGS)" / "(table <id>, page 2)" -> keep what is useful.
_ID_IN_PARENS = re.compile(r"\(\s*(?:" + _ID_LABEL + r")?" + _UUID_TEXT + r"\s*[,;]?\s*", re.I)
_TABLE_ID = re.compile(r"\btables?\s*[:#]?\s*" + _UUID_TEXT, re.I)
_LABELLED_ID = re.compile(r"\b" + _ID_LABEL + _UUID_TEXT, re.I)
_UUID = re.compile(r"\b" + _UUID_TEXT, re.I)
# Citation JSON a model pasted inline: 【"document_id": ..., "quote_snippet": "..."}
_INLINE_JSON = re.compile(r"【[^】]*?(?:】|\}(?:\s*\(\d+\))?)")
_ID_WORD = re.compile(r"\b(?:document|chunk|table)[_ ]id\b", re.I)
# Section labels from the old prompt that models echoed back.
_PROMPT_LABEL = re.compile(r",?\s*[\"'“]?\b(?:findings|overview|stated limitations)\b[\"'”]?(?=\s*[),])", re.I)
_CITATION_MARKER = re.compile(r"\s*\[(?:\d+(?:\s*[,;–-]\s*\d+)*)\]")
_SAME_PAGE_RANGE = re.compile(r"\b(pages?\s*)(\d+)\s*[-–]\s*\2\b", re.I)


def scrub_ids(text):
    """Remove database ids and prompt artefacts from model text."""
    text = str(text or "").translate(_TYPOGRAPHY)
    text = _INLINE_JSON.sub("", text)
    text = _ID_IN_PARENS.sub("(", text)
    text = _TABLE_ID.sub("a table", text)
    text = _LABELLED_ID.sub("", text)
    text = _UUID.sub("", text)
    text = _ID_WORD.sub("", text)
    text = _PROMPT_LABEL.sub("", text)
    text = _CITATION_MARKER.sub("", text)
    text = _SAME_PAGE_RANGE.sub(r"\1\2", text)
    text = re.sub(r"\(\s*[,;]?\s*\)", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" +([,.;:)])", r"\1", text)
    text = re.sub(r"\( +", "(", text)
    return text.strip()


_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z(])")
_NUMBER_MARK = re.compile(r"(?:^|(?<=\s))(\d{1,2})[.)]\s+(?=\S)")
_DASH_BULLET = re.compile(r"(?:^|(?<=[.:;)\]]))\s+[-•]\s+(?=[A-Z“\"'(])")


def split_points(text):
    """Split one string holding several points ("1. a 2. b", "• a • b",
    lines, or ". - a . - b") into separate items. Numbered markers count
    only when they run 1, 2, 3... so "99.5" or "Table 3. x" stay intact."""
    text = str(text or "").strip()
    if not text:
        return []
    marks, expected = [], 1
    for match in _NUMBER_MARK.finditer(text):
        if int(match.group(1)) == expected:
            marks.append(match)
            expected += 1
    if len(marks) >= 2:
        pieces = [text[: marks[0].start()]]
        for index, match in enumerate(marks):
            end = marks[index + 1].start() if index + 1 < len(marks) else len(text)
            pieces.append(text[match.end():end])
    else:
        pieces = re.split(r"\s*(?:\n+|•)\s*", text)
        if len(pieces) == 1:
            pieces = _DASH_BULLET.split(text)
    return [piece.strip(" \n-–•*") for piece in pieces if piece and piece.strip(" \n-–•*")]


_PLACEHOLDERS = {
    "", "n/a", "na", "none", "null", "unknown", "unclear", "not reported",
    "not stated", "not specified", "not available", "not mentioned",
    "not applicable", "not provided", "-", "—",
}
_NOT_SUPPORTED = re.compile(r"^not (?:supported|stated|reported|described|mentioned)\b", re.I)


def clean_text(value, max_chars=400):
    """Plain, readable text: no internal ids, no [n] markers, no placeholders."""
    if not isinstance(value, str):
        return ""
    text = scrub_ids(value)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+([,.;:)])", r"\1", text)
    text = re.sub(r"\(\s*\)", "", text).strip()
    text = text.lstrip("•-–* ").strip()
    if text.lower().rstrip(".") in _PLACEHOLDERS or _NOT_SUPPORTED.match(text):
        return ""
    if len(text) > max_chars:
        cut = text[:max_chars].rsplit(" ", 1)[0].rstrip(" ,;:-")
        text = cut + "…"
    return text


def _dedupe_key(text):
    return re.sub(r"\W+", "", text.lower())[:120]


def _clean_list(values, limit, max_chars, valid_pages=None, with_pages=False):
    """List of strings (or {"text", "page"} objects when with_pages)."""
    if isinstance(values, str):
        # A paragraph where a list was asked for: one point per sentence.
        points = split_points(scrub_ids(values))
        if len(points) == 1:
            points = [p for p in _SENTENCE_SPLIT.split(points[0]) if p.strip()]
        values = points
    if not isinstance(values, list):
        return []
    # A model sometimes packs several points into one string; unpack them.
    expanded = []
    for item in values:
        raw, page = (item.get("text"), item.get("page")) if isinstance(item, dict) else (item, None)
        if isinstance(raw, str):
            expanded.extend((piece, page) for piece in split_points(scrub_ids(raw)))
    out, seen = [], set()
    for raw, page in expanded:
        text = clean_text(raw, max_chars)
        if not text:
            continue
        key = _dedupe_key(text)
        if key in seen:
            continue
        seen.add(key)
        if with_pages:
            if isinstance(page, str) and page.strip().isdigit():
                page = int(page.strip())
            if not isinstance(page, int) or isinstance(page, bool):
                page = None
            if page is not None and valid_pages is not None and page not in valid_pages:
                page = None
            out.append({"text": text, "page": page})
        else:
            out.append(text)
        if len(out) >= limit:
            break
    return out


def _clean_facts(value):
    if not isinstance(value, dict):
        return []
    facts = []
    for key, label in FACT_FIELDS:
        text = clean_text(value.get(key), 110)
        if text:
            facts.append({"label": label, "value": text.rstrip(".")})
    return facts


def looks_like_brief(data):
    return isinstance(data, dict) and any(key in data for key in ("overview", "tldr", "key_findings"))


def _clean_contents(values, outline):
    """[{"section", "summary"}], one per part of the paper."""
    if not isinstance(values, list):
        return []
    known = {title.lower(): title for title in outline or []}
    out, seen = [], set()
    for item in values:
        if not isinstance(item, dict):
            continue
        section = clean_text(item.get("section"), 80).rstrip(".:")
        summary = clean_text(item.get("summary"), 280)
        if not section or not summary or section.lower() in seen:
            continue
        seen.add(section.lower())
        section = known.get(section.lower(), section)
        if section.isupper() and len(section) > 4:
            section = section.capitalize()  # "RATIO ANALYSIS" -> "Ratio analysis"
        out.append({"section": section, "summary": summary})
        if len(out) >= MAX_CONTENTS:
            break
    return out


def _valid_pages(evidence):
    pages = set(evidence.get("pages") or [])
    pages.update(f["page"] for f in evidence.get("figures") or [] if isinstance(f.get("page"), int))
    return pages or None


def clean_brief(data, evidence):
    """Validate the model's JSON. Returns the brief dict, or None if unusable."""
    if not looks_like_brief(data):
        return None
    pages = _valid_pages(evidence)
    brief = {
        "version": BRIEF_VERSION,
        "overview": clean_text(data.get("overview") or data.get("tldr"), 1500),
        "relevance": clean_text(data.get("relevance"), 350) or None,
        "objective": clean_text(data.get("objective"), 450) or None,
        "facts": _clean_facts(data.get("at_a_glance")),
        "contents": _clean_contents(data.get("contents"), evidence.get("outline")),
        "key_findings": _clean_list(
            data.get("key_findings"), MAX_FINDINGS, 380, valid_pages=pages, with_pages=True
        ),
        "methods": _clean_list(data.get("methods"), MAX_METHODS, 320),
        "data_highlights": _clean_list(
            data.get("data_highlights"), MAX_DATA_HIGHLIGHTS, 320, valid_pages=pages, with_pages=True
        ),
        "conclusion": clean_text(data.get("conclusion"), 700) or None,
        "limitations": _clean_list(data.get("limitations"), MAX_LIMITATIONS, 300),
        "future_work": _clean_list(data.get("future_work"), MAX_FUTURE_WORK, 300),
        "topics": [t for t in _clean_list(data.get("topics"), MAX_TOPICS, 40) if len(t) >= 3],
    }
    if not brief["overview"]:
        return None
    return brief


# --------------------------------------------------
# Prompt
# --------------------------------------------------

def _evidence_block(evidence):
    """The paper's outline, text, tables and figure captions, bounded in size."""
    lines = [f'TITLE: {evidence.get("title") or "Untitled"}']
    authors = evidence.get("authors") or []
    if authors:
        more = f" and {len(authors) - 3} more" if len(authors) > 3 else ""
        lines.append(f"AUTHORS: {', '.join(authors[:3])}{more}")
    if evidence.get("published_date"):
        lines.append(f"PUBLISHED: {evidence['published_date']}")
    if evidence.get("source_name"):
        lines.append(f"SOURCE: {evidence['source_name']}")
    if evidence.get("outline"):
        lines.append("OUTLINE: " + " | ".join(evidence["outline"]))

    figures = evidence.get("figures") or []
    if figures:
        lines.append("\nFIGURES:")
        for figure in figures:
            label = f"Figure {figure['number']}" if figure.get("number") else "Figure"
            page = f" (p. {figure['page']})" if figure.get("page") else ""
            lines.append(f"{label}{page}: {figure['caption']}")

    for table in evidence.get("tables") or []:
        page = f", p. {table['page_start']}" if table.get("page_start") else ""
        rows = "\n".join((table.get("rows_preview") or [])[:6])
        lines.append(f'\nTABLE "{table.get("table_title")}"{page}, {table.get("row_count")} rows:\n{rows}')

    lines.append("\nPAPER TEXT (section, page):")
    for passage in evidence.get("passages") or []:
        where = passage.get("section") or "Text"
        if passage.get("page"):
            where += f", p. {passage['page']}"
        lines.append(f"[{where}] {passage['text']}")

    text = "\n".join(lines)
    if len(text) > MAX_EVIDENCE_CHARS:
        text = text[:MAX_EVIDENCE_CHARS].rsplit("\n", 1)[0] + "\n[evidence truncated]"
    return text


def build_brief_prompt(query, evidence):
    """Instructions first, evidence last, so truncation can only cut evidence."""
    return f"""You are a research assistant writing a detailed brief of ONE paper, so a
researcher understands what the paper contains without opening it. Use only
the paper evidence at the end of this message. Be specific and informative:
name the datasets, models, regions, numbers and conclusions the paper gives.

The researcher searched for: "{query}"

Return a JSON object with exactly these keys:
- "overview": 4 to 6 sentences in plain language: the problem and why it
  matters, what the authors did, the data used, the main results with key
  numbers, and what they conclude.
- "relevance": 1 sentence saying which part of this paper bears on the
  search topic. If it only partly matches (different region, period,
  population or method), say so plainly. Do not write "matches the query".
- "objective": 1 to 2 sentences: the research question or aim.
- "at_a_glance": object with keys "paper_type" (e.g. empirical study,
  review/survey, new method or model, case study, dataset paper), "field",
  "data" (datasets or sample, with sizes), "setting" (region, population or
  domain), "period" (time span of the data), "approach" (main methods or
  models), "evaluation" (metrics or how results were assessed). Each value
  at most 15 words, or null when the paper does not say.
- "contents": 4 to 8 objects {{"section": "...", "summary": "..."}} that walk
  through the paper in order using its OUTLINE section names; "summary" is
  one sentence (max 30 words) on what that part covers or reports.
- "key_findings": 5 to 8 objects {{"text": "...", "page": <int or null>}},
  most important first. Each is one complete sentence (max 40 words) with a
  concrete result: numbers and units exactly as written in the paper.
- "methods": array of 3 to 5 strings, one sentence each, covering data collection or sources,
  preprocessing, the models or analysis used, and how they were evaluated.
- "data_highlights": 0 to 5 objects {{"text": "...", "page": <int or null>}}
  describing what the paper's tables and figures show, with their key
  values, e.g. "Table of state-wise cases: Maharashtra had 17,974 confirmed
  cases, the highest."
- "conclusion": 2 to 3 sentences: what the authors conclude and recommend.
- "limitations": array of 2 to 5 strings, one sentence each. Prefer limitations the authors state; add
  ones that are plainly evident (e.g. data covers only two months). Each must
  name a specific reason; no generic statements.
- "future_work": array of 2 to 5 strings, one sentence each: directions the authors propose, then
  specific next steps that follow from this paper's data or results.
- "topics": array of 4 to 8 keywords or short phrases (1 to 4 words).

Rules:
- Use only facts in the evidence. Never invent numbers, datasets or claims.
- Write about "the paper", "the study" or "the authors". Never mention
  document, chunk or table IDs, "the evidence", "the context" or "the
  retrieved documents". Do not add citation markers such as [1].
- Every list item is a separate string; never number items inside a string.
- Use null or an empty list instead of guessing.

PAPER EVIDENCE:
{_evidence_block(evidence)}
"""


# --------------------------------------------------
# Evidence-only fallback (no model available)
# --------------------------------------------------

_METHOD_CUE = re.compile(
    r"\b(?:we|this (?:study|paper|work))\s+(?:use[sd]?|appl(?:y|ied|ies)|propose[sd]?|conduct(?:ed|s)?|"
    r"train(?:ed|s)?|collect(?:ed|s)?|develop(?:ed|s)?|analy[sz](?:e|ed|es)|perform(?:ed|s)?|employ(?:ed|s)?)\b",
    re.I,
)
_LIMITATION_CUE = re.compile(
    r"\b(?:limitations?|limited by|shortcomings?|drawbacks?|did not (?:account|consider|include|control)|"
    r"was not (?:possible|available)|could not be)\b",
    re.I,
)
_FUTURE_CUE = re.compile(
    r"\b(?:future (?:work|research|stud(?:y|ies))|further (?:research|work|stud(?:y|ies)|investigation)|"
    r"could be extended|we plan to|remains to be)\b",
    re.I,
)
_CORE_FIRST = ("abstract", "summary", "introduction")


def _sentences(evidence):
    """(sentence, page, section) from the paper text, abstract first."""
    from search.search_summarizer import _clean_prose_sentence, _is_noisy_sentence

    passages = list(evidence.get("passages") or [])
    passages.sort(key=lambda p: 0 if any(h in (p.get("section") or "").lower() for h in _CORE_FIRST) else 1)
    for passage in passages:
        for raw in _SENTENCE_SPLIT.split(passage.get("text") or ""):
            sentence = _clean_prose_sentence(raw)
            if 40 <= len(sentence) <= 400 and not _is_noisy_sentence(sentence):
                yield sentence, passage.get("page"), passage.get("section") or ""


def _first_sentence_by_section(evidence):
    """{section lower: (section, first good sentence, page)} in reading order."""
    from search.search_summarizer import _clean_prose_sentence, _is_noisy_sentence

    found = {}
    for passage in evidence.get("passages") or []:
        section = (passage.get("section") or "").strip()
        if not section or section.lower() in found:
            continue
        for raw in _SENTENCE_SPLIT.split(passage.get("text") or ""):
            sentence = _clean_prose_sentence(raw)
            if 40 <= len(sentence) <= 300 and not _is_noisy_sentence(sentence):
                found[section.lower()] = (section, sentence, passage.get("page"))
                break
    return found


def extractive_brief(evidence):
    """A brief built only from the paper's own sentences. None if too thin."""
    from search.search_summarizer import _is_metric_sentence, _meaningful_numbers

    overview, findings, methods, limitations, future = [], [], [], [], []
    seen = set()

    def take(bucket, sentence, limit, page=None, with_page=False):
        key = _dedupe_key(sentence)
        if key in seen or len(bucket) >= limit:
            return False
        seen.add(key)
        bucket.append({"text": clean_text(sentence, 380), "page": page} if with_page else clean_text(sentence, 320))
        return True

    for sentence, page, section in _sentences(evidence):
        if len(overview) < 4 and any(h in section.lower() for h in _CORE_FIRST):
            take(overview, sentence, 4)
        elif _LIMITATION_CUE.search(sentence):
            take(limitations, sentence, 3)
        elif _FUTURE_CUE.search(sentence):
            take(future, sentence, 3)
        elif _is_metric_sentence(sentence) and _meaningful_numbers(sentence):
            take(findings, sentence, 6, page=page, with_page=True)
        elif _METHOD_CUE.search(sentence):
            take(methods, sentence, 3)

    if not overview:
        for sentence, _, _ in _sentences(evidence):
            if take(overview, sentence, 3) and len(overview) == 3:
                break
    if not overview:
        return None

    by_section = _first_sentence_by_section(evidence)
    contents = []
    for title in evidence.get("outline") or [s for s, _, _ in by_section.values()]:
        entry = by_section.get(title.lower())
        if entry and not any(h in title.lower() for h in _CORE_FIRST[:2]):
            name = entry[0].capitalize() if entry[0].isupper() and len(entry[0]) > 4 else entry[0]
            contents.append({"section": name, "summary": clean_text(entry[1], 280)})
        if len(contents) >= MAX_CONTENTS:
            break
    conclusion = next(
        (sentence for key, (_, sentence, _) in by_section.items() if "conclu" in key),
        None,
    )

    data_highlights = []
    for table in evidence.get("tables") or []:
        title = clean_text(table.get("table_title"), 200)
        if title:
            rows = table.get("row_count")
            data_highlights.append({
                "text": f"Table: {title}" + (f" ({rows} rows)." if rows else "."),
                "page": table.get("page_start") if isinstance(table.get("page_start"), int) else None,
            })
    for figure in evidence.get("figures") or []:
        label = f"Figure {figure['number']}" if figure.get("number") else "Figure"
        data_highlights.append({"text": f"{label}: {clean_text(figure['caption'], 260)}", "page": figure.get("page")})

    profile = evidence.get("study_profile") or {}
    facts = []
    if profile.get("methodology"):
        facts.append({"label": "Approach", "value": profile["methodology"]})
    if profile.get("sample_or_dataset"):
        facts.append({"label": "Data", "value": profile["sample_or_dataset"]})

    return {
        "version": BRIEF_VERSION,
        "overview": " ".join(overview),
        "relevance": None,
        "objective": None,
        "facts": facts,
        "contents": contents,
        "key_findings": [f for f in findings if f["text"]],
        "methods": [m for m in methods if m],
        "data_highlights": data_highlights[:MAX_DATA_HIGHLIGHTS],
        "conclusion": clean_text(conclusion, 700) if conclusion else None,
        "limitations": [m for m in limitations if m],
        "future_work": [m for m in future if m],
        "topics": [],
    }


# --------------------------------------------------
# Legacy fields
# --------------------------------------------------

def _bullets(items):
    return "\n".join(f"• {item['text'] if isinstance(item, dict) else item}" for item in items)


def brief_to_legacy(brief, document_id=None):
    """The four text fields (and citations) older clients and snapshots use."""
    overview = brief["overview"]
    if brief.get("relevance"):
        overview += f" {brief['relevance']}"
    citations = [
        {
            "document_id": document_id,
            "chunk_id": None,
            "table_id": None,
            "section_title": None,
            "page_number": finding["page"],
            "quote_snippet": finding["text"][:220],
        }
        for finding in brief["key_findings"] + brief.get("data_highlights", [])
        if document_id and finding.get("page")
    ]
    return {
        "executive_synthesis": overview,
        "key_findings_methods_quantitative_highlights": _bullets(
            brief["methods"] + brief["key_findings"] + brief.get("data_highlights", [])
        ),
        "research_gaps_limitations": _bullets(brief["limitations"]),
        "actionable_research_directions": _bullets(brief["future_work"]),
        "citations": citations[:15],
    }


def tidy_legacy_text(text, as_points=False):
    """Clean an old-format summary field; lists become one "• point" per line."""
    text = scrub_ids(text)
    if not as_points:
        return re.sub(r"\s+", " ", text).strip()
    points = [re.sub(r"\s+", " ", point).strip() for point in split_points(text)]
    points = [point for point in points if point]
    if len(points) <= 1:
        return points[0] if points else ""
    return "\n".join(f"• {point}" for point in points)
