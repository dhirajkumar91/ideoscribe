"""Display-ready table rows for the search API.

Stored tables keep their extraction output untouched (``table_data``,
``raw_table_data``, ``column_headers``). This module derives the grid the UI
renders, fixing the problems that made result tables look broken:

* Header rows: the extractor stores the header as the first row of
  ``table_data`` and leaves ``column_headers`` empty, so the UI drew the
  header as an ordinary body row. A first row that reads like a header is
  promoted; anything doubtful stays a body row and the table is shown
  without a header rather than with invented labels.
* Ragged rows are padded to one width, so cells stay in their columns.
* Rows and columns that are entirely empty are dropped; a header row repeated
  on a later page is dropped.
* Cell text: zero-width characters, dot leaders ("Results ........ 12") and
  line-break hyphenation ("purpose- specific") are cleaned. Ellipses,
  decimals and ranges are left alone.
* Two values merged into one cell next to an empty cell ("3588 2601" | "")
  are split back across those cells, only when the counts match exactly.

Nothing here invents a value: every displayed cell comes from the stored row.
"""

from __future__ import annotations

import re
from typing import Any

_ZERO_WIDTH = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u00ad]")
# Four or more dots (optionally spaced) are leaders, not an ellipsis.
_DOT_LEADER = re.compile(r"(?:\s*\.){4,}\s*")
# "purpose- specific" -> "purpose-specific" (line-break hyphenation).
_BROKEN_HYPHEN = re.compile(r"(?<=[a-z])- (?=[a-z])")
_WHITESPACE = re.compile(r"[ \t\r\f\v]+")
_NUMBER = re.compile(r"^[-+±]?(?:\d[\d,]*(?:\.\d+)?|\.\d+)(?:%|[eE][-+]?\d+)?$")
_NUMBER_TOKEN = re.compile(r"[-+]?\d[\d,]*(?:\.\d+)?%?")

_EMPTY_MARKERS = {"", "-", "—", "–", "*", "[empty]"}
_MAX_HEADER_CELL_CHARS = 80


def clean_cell(value: Any) -> str:
    """Display text for one cell; never adds content."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, dict):
        return "; ".join(
            f"{key}: {clean_cell(item)}"
            for key, item in value.items()
            if item not in (None, "")
        )
    if isinstance(value, (list, tuple)):
        return " ".join(clean_cell(item) for item in value if item not in (None, ""))

    text = _ZERO_WIDTH.sub("", str(value))
    text = _DOT_LEADER.sub(" ", text)
    text = text.replace("\n", " ")
    text = _BROKEN_HYPHEN.sub("-", text)
    text = _WHITESPACE.sub(" ", text).strip()
    return text


def _is_empty(text: str) -> bool:
    return text.strip() in _EMPTY_MARKERS


def is_numeric_text(text: str) -> bool:
    candidate = re.sub(r"\s+", "", str(text or "")).rstrip(".,;:")
    return bool(candidate) and bool(_NUMBER.match(candidate))


def _as_rows(table_data: Any) -> list[list[Any]]:
    if not isinstance(table_data, (list, tuple)):
        return []
    rows = []
    for row in table_data:
        if isinstance(row, (list, tuple)):
            rows.append(list(row))
        elif isinstance(row, dict):
            rows.append(list(row.values()))
        elif row is not None:
            rows.append([row])
    return rows


def _header_labels(column_headers: Any) -> list[str]:
    if not isinstance(column_headers, (list, tuple)):
        return []
    labels = []
    for header in column_headers:
        if isinstance(header, dict):
            header = header.get("name") or header.get("label") or header.get("title")
        labels.append(clean_cell(header))
    return labels if any(labels) else []


_YEAR = re.compile(r"^(?:19|20)\d{2}$")
_UNIT = re.compile(r"^[(\[].{0,24}[)\]]$")
_MAX_SUBHEADER_CELL_CHARS = 40
_MAX_HEADER_ROWS = 3


def _is_label_row(row: list[str], max_chars: int) -> bool:
    """Short, non-numeric, non-prose cells (years are allowed as labels)."""
    filled = [cell for cell in row if not _is_empty(cell)]
    if not filled:
        return False
    if any(is_numeric_text(cell) and not _YEAR.match(cell) for cell in filled):
        return False
    if any(len(cell) > max_chars for cell in filled):
        return False
    if not any(re.search(r"[A-Za-z]", cell) for cell in filled):
        return False
    # Cells ending in a full stop read as prose, not labels.
    if sum(1 for cell in filled if cell.endswith(".")) > len(filled) // 2:
        return False
    return True


def looks_like_header(first_row: list[str], body: list[list[str]]) -> bool:
    """
    True when the first row reads as column labels on its own: there is a
    body below it, at most one blank cell (a blank top-left corner is
    common), and the cells are short, non-numeric labels.
    """
    if not body or len(first_row) < 2:
        return False
    filled = [cell for cell in first_row if not _is_empty(cell)]
    if len(filled) < 2 or len(first_row) - len(filled) > 1:
        return False
    return _is_label_row(first_row, _MAX_HEADER_CELL_CHARS)


def _is_subheader_row(row: list[str]) -> bool:
    """
    A second/third header level: its first (stub) cell is blank, as under a
    "Model" or "Feature" column label, and the rest are short labels or
    units such as "ACC[%]", "(B)" or "t=25th".
    """
    return bool(row) and _is_empty(row[0]) and _is_label_row(row, _MAX_SUBHEADER_CELL_CHARS)


def detect_header_rows(rows: list[list[str]]) -> int:
    """How many leading rows form the header (0 when none is recognised)."""
    if len(rows) < 2 or len(rows[0]) < 2:
        return 0

    count = 1
    while (
        count < _MAX_HEADER_ROWS
        and count < len(rows) - 1
        and _is_subheader_row(rows[count])
    ):
        count += 1

    first = rows[0]
    if count > 1:
        # Stacked headers need evidence: either the first row has group
        # labels spanning blank cells ("Model | Quantiles | | "), or every
        # lower-level cell is a unit such as "(B)". Otherwise the "sub-header"
        # is more likely a section-divider or continuation body row.
        first_row_spans = any(_is_empty(cell) for cell in first[1:])
        units_only = all(
            _UNIT.match(cell)
            for row in rows[1:count]
            for cell in row
            if not _is_empty(cell)
        )
        if not (first_row_spans or units_only):
            count = 1

    if count == 1:
        return 1 if looks_like_header(first, rows[1:]) else 0

    # A grouped first row may have several blanks, because its labels span
    # the sub-header columns below them.
    filled = [cell for cell in first if not _is_empty(cell)]
    if len(filled) < 2 or not _is_label_row(first, _MAX_HEADER_CELL_CHARS):
        return 0
    return count


def merge_header_rows(header_rows: list[list[str]]) -> list[str]:
    """
    Combine stacked header rows into one label per column. Group labels in
    upper rows span the blank cells to their right, but only over columns
    that have a sub-label below; "(B)"-style units attach with a space.
    """
    width = max(len(row) for row in header_rows)
    levels = [(row + [""] * width)[:width] for row in header_rows]
    labels = []

    def has_lower(level_index, column):
        return any(not _is_empty(lower[column]) for lower in levels[level_index + 1:])

    def is_group_label(level_index, column):
        """An upper label that spans the blank cell(s) to its right."""
        return (
            column + 1 < width
            and _is_empty(levels[level_index][column + 1])
            and has_lower(level_index, column + 1)
        )

    for column in range(width):
        label = ""
        previous_is_group = False
        for level_index, level in enumerate(levels):
            value = level[column]
            group = False
            is_last_level = level_index == len(levels) - 1
            if (
                _is_empty(value) and not is_last_level
                and has_lower(level_index, column) and column > 0
            ):
                # Span the nearest group label on the left.
                for left in range(column - 1, 0, -1):
                    if not _is_empty(level[left]):
                        value = level[left]
                        group = True
                        break
            elif not _is_empty(value) and not is_last_level:
                group = is_group_label(level_index, column)

            if _is_empty(value):
                continue
            lowered = value.lower()
            if lowered == label.lower() or (len(value) >= 8 and lowered in label.lower()):
                continue
            if not label:
                label = value
            elif value[0] in "([" or (value[0].islower() and not previous_is_group):
                # Units, or header text that wrapped onto the next line.
                label = f"{label} {value}"
            else:
                label = f"{label} · {value}"
            previous_is_group = group
        labels.append(label)

    return labels


def _split_merged_numbers(row: list[str]) -> list[str]:
    """
    "3588 2601" followed by one empty cell -> "3588", "2601". Only when the
    cell holds nothing but N numbers and exactly N-1 empty cells follow it.
    """
    repaired = list(row)
    index = 0
    while index < len(repaired):
        text = repaired[index]
        tokens = text.split() if text else []
        if len(tokens) >= 2 and all(_NUMBER_TOKEN.fullmatch(t.rstrip(".,;")) for t in tokens):
            following = repaired[index + 1: index + len(tokens)]
            if (
                len(following) == len(tokens) - 1
                and all(_is_empty(cell) for cell in following)
            ):
                for offset, token in enumerate(tokens):
                    repaired[index + offset] = token.rstrip(".,;")
                index += len(tokens)
                continue
        index += 1
    return repaired


def build_table_display(table: dict[str, Any]) -> dict[str, Any]:
    """
    Return ``{"columns": [...], "rows": [[...]], "header_source": str,
    "numeric_columns": [bool, ...]}`` for one stored table.

    header_source is "extracted" (stored column_headers), "first_row"
    (promoted from table_data) or "none" (rendered without a header row).
    """
    rows = [[clean_cell(cell) for cell in row] for row in _as_rows(table.get("table_data"))]
    rows = [row for row in rows if not all(_is_empty(cell) for cell in row)]

    columns = _header_labels(table.get("column_headers"))
    header_source = "extracted" if columns else "none"

    if not columns and rows:
        header_count = detect_header_rows(rows)
        if header_count:
            columns = merge_header_rows(rows[:header_count])
            rows = rows[header_count:]
            header_source = "first_row"

    width = max([len(columns)] + [len(row) for row in rows]) if (rows or columns) else 0
    columns = (columns + [""] * width)[:width] if columns else []
    rows = [(row + [""] * width)[:width] for row in rows]

    if columns:
        header_key = [cell.lower() for cell in columns]
        rows = [row for row in rows if [cell.lower() for cell in row] != header_key]
        rows = [_split_merged_numbers(row) for row in rows]

    # Drop columns that are empty in every row and have no header.
    keep = [
        index for index in range(width)
        if (columns and not _is_empty(columns[index]))
        or any(not _is_empty(row[index]) for row in rows)
    ]
    if len(keep) != width:
        columns = [columns[index] for index in keep] if columns else []
        rows = [[row[index] for index in keep] for row in rows]

    numeric_columns = []
    for index in range(len(keep)):
        values = [row[index] for row in rows if not _is_empty(row[index])]
        numeric = sum(1 for value in values if is_numeric_text(value))
        numeric_columns.append(bool(values) and numeric / len(values) >= 0.6)

    return {
        "columns": columns,
        "rows": rows,
        "header_source": header_source,
        "numeric_columns": numeric_columns,
    }
