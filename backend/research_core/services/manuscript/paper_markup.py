"""Parse the light Markdown of manuscript sections into blocks that exporters typeset.

Supported in a section body:
- paragraphs, ``### `` sub-headings, ``#### `` minor headings (author numbering is removed; the
  renderer numbers sub-headings itself, e.g. 5.1, 5.2)
- ``- `` bullet lists (indented items nest one level) and ``1. `` numbered lists
- ``**bold**``, ``*italic*`` and inline math ``$...$``
- display equations on their own lines: ``$$ ... $$`` or ``\\[ ... \\]`` (numbered by the renderer)
- figure / table markers on their own line: ``{{figure:pipeline}}``, ``{{table:hypotheses}}``
- pipe tables written by hand (``| a | b |``)
"""

from __future__ import annotations

import re
from typing import Any

from research_core.services.manuscript.mathtext import Run, math_runs

VISUAL_MARKER = re.compile(r"\{\{\s*(figure|table)\s*:\s*([A-Za-z0-9_-]+)\s*\}\}")
_HEADING_NUMBER = re.compile(r"^(?:\d+(?:\.\d+)*[.)]?|[IVX]+\.|[A-Z]\.|Step\s+\d+[:.])\s+")
_INLINE = re.compile(r"(\*\*[^*\n]+?\*\*|\$(?=\S)[^$\n]+?(?<=\S)\$(?!\d)|(?<![*\w])\*(?=\S)[^*\n]+?(?<=\S)\*(?![*\w]))")
_BULLET = re.compile(r"^(\s*)[-*•]\s+(.*)$")
_NUMBERED = re.compile(r"^(\s*)\d+[.)]\s+(.*)$")


def strip_heading_number(text: str) -> str:
    return _HEADING_NUMBER.sub("", (text or "").strip()).strip()


def split_section_heading(heading: str) -> tuple[str, str]:
    """"5. Proposed Approach" -> ("5", "Proposed Approach"); unnumbered headings -> ("", heading)."""
    match = re.match(r"^\s*(\d+)[.)]?\s+(.*)$", heading or "")
    if match:
        return match.group(1), match.group(2).strip()
    return "", (heading or "").strip()


def inline_runs(text: str) -> list[Run]:
    """Bold / italic / inline-math runs of one paragraph (citations are rendered before this)."""
    runs: list[Run] = []
    for part in _INLINE.split(text or ""):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            runs.extend((t, f | {"b"}) for t, f in inline_runs(part[2:-2]))
        elif part.startswith("$") and part.endswith("$") and len(part) > 2:
            runs.extend(math_runs(part[1:-1]))
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            runs.extend((t, f | {"i"}) for t, f in inline_runs(part[1:-1]))
        else:
            runs.append((part, frozenset()))
    return runs


def _table_cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse_blocks(text: str) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    para: list[str] = []
    lines = (text or "").replace("\r\n", "\n").split("\n")

    def flush() -> None:
        if para:
            joined = " ".join(s.strip() for s in para).strip()
            if joined:
                blocks.append({"t": "p", "text": joined})
            para.clear()

    def add_list_item(kind: str, indent: str, item: str) -> None:
        level = 1 if indent.replace("\t", "    ") else 0
        if blocks and blocks[-1]["t"] == kind and not para:
            blocks[-1]["items"].append((level, item.strip()))
        else:
            blocks.append({"t": kind, "items": [(level, item.strip())]})

    i = 0
    while i < len(lines):
        raw = lines[i].rstrip()
        stripped = raw.strip()
        i += 1
        if not stripped:
            flush()
            continue

        # Display equation: $$...$$ or \[...\], possibly spanning lines.
        opener = "$$" if stripped.startswith("$$") else ("\\[" if stripped.startswith("\\[") else None)
        if opener:
            closer = "$$" if opener == "$$" else "\\]"
            body = stripped[len(opener):]
            while closer not in body and i < len(lines):
                body += " " + lines[i].strip()
                i += 1
            eq = body.split(closer)[0].strip()
            rest = body.split(closer, 1)[1].strip() if closer in body else ""
            flush()
            if eq:
                blocks.append({"t": "eq", "latex": eq})
            if rest:
                para.append(rest)
            continue

        if VISUAL_MARKER.search(stripped):
            last = 0
            pieces: list[tuple[str, Any]] = []
            for match in VISUAL_MARKER.finditer(stripped):
                pieces.append(("text", stripped[last : match.start()]))
                pieces.append(("visual", match))
                last = match.end()
            pieces.append(("text", stripped[last:]))
            for kind, value in pieces:
                if kind == "text":
                    if value.strip():
                        para.append(value.strip())
                else:
                    flush()
                    blocks.append({"t": "visual", "kind": value.group(1), "key": value.group(2).lower()})
            continue

        if stripped.startswith("|") and stripped.count("|") >= 2:
            flush()
            rows = [_table_cells(stripped)]
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_table_cells(lines[i]))
                i += 1
            rows = [r for r in rows if not all(re.fullmatch(r":?-{2,}:?", c or "-") for c in r)]
            if rows:
                blocks.append({"t": "mdtable", "header": rows[0], "rows": rows[1:]})
            continue

        heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
        if heading:
            flush()
            level = len(heading.group(1))
            title = strip_heading_number(heading.group(2).strip().strip("*").strip())
            if title:
                blocks.append({"t": "h3" if level <= 3 else "h4", "text": title})
            continue

        bold_heading = re.fullmatch(r"\*\*([^*]{2,80})\*\*:?", stripped)
        if bold_heading and not para:
            blocks.append({"t": "h4", "text": strip_heading_number(bold_heading.group(1).rstrip(":"))})
            continue

        bullet = _BULLET.match(raw)
        if bullet:
            flush()
            add_list_item("ul", bullet.group(1), bullet.group(2))
            continue
        numbered = _NUMBERED.match(raw)
        if numbered:
            flush()
            add_list_item("ol", numbered.group(1), numbered.group(2))
            continue

        if blocks and blocks[-1]["t"] in {"ul", "ol"} and not para and raw.startswith((" ", "\t")):
            level, item = blocks[-1]["items"][-1]
            blocks[-1]["items"][-1] = (level, f"{item} {stripped}")
            continue
        para.append(stripped)
    flush()
    return blocks


def count_display_equations(text: str) -> int:
    return sum(1 for b in parse_blocks(text) if b["t"] == "eq")
