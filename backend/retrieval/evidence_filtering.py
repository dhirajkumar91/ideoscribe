"""Evidence and quality filtering for retrieved passage chunks."""

from __future__ import annotations

import re
from typing import Any

from ingestion.extraction.heading_utils import (
    NON_EVIDENTIARY_SECTION_PATTERNS,
    is_non_evidentiary_heading,
    normalize_section_heading,
)

_CREDIT_ROLE_TERMS = (
    "conceptualization",
    "data curation",
    "formal analysis",
    "funding acquisition",
    "investigation",
    "methodology",
    "project administration",
    "resources",
    "software",
    "supervision",
    "validation",
    "visualization",
    "writing – original draft",
    "writing - original draft",
    "writing – review & editing",
    "writing - review & editing",
    "writing – review",
    "writing - review",
)

_BOILERPLATE_LINE_RE = re.compile(
    r"(?:\b(?:e-?issn|issn|doi)\s*:|https?://|www\.|\bemail\s*:|@|"
    r"©|\bcopyright\b|\ball\s+rights\s+reserved\b|^\s*pg\.?\s*\d+\b|"
    r"\bvolume\s*:\s*\d+\b|\bissue\s*:\s*\d+\b|"
    r"\bvol(?:ume)?\s*[-:.]?\s*\d+\b.*\bissue\s*[-:.]?\s*\d+\b)",
    flags=re.IGNORECASE,
)

_STRONG_HEADER_FOOTER_RE = re.compile(
    r"(?:\b(?:e-?issn|issn)\s*:|\bdoi\s*:|©|\ball\s+rights\s+reserved\b|"
    r"\bwebsite\s*:|\bemail\s*:)",
    flags=re.IGNORECASE,
)

_AFFILIATION_RE = re.compile(
    r"\b(?:department\s+of|university|univeristy|college\s+of|institute\s+of|"
    r"asst\.?\s*professor|assistant\s+professor|associate\s+professor|"
    r"professor|faculty\s+of|school\s+of)\b",
    flags=re.IGNORECASE,
)

_ACKNOWLEDGMENT_PROSE_RE = re.compile(
    r"\b(?:profoundly\s+thankful|sincere\s+thanks|grateful\s+to|"
    r"wish\s+to\s+thank|special\s+thanks|heartfelt\s+thanks|"
    r"deeply\s+indebted|acknowledge\s+the\s+(?:support|financial|guidance)|"
    r"express\s+(?:my|our)\s+(?:sincere\s+)?gratitude)\b",
    flags=re.IGNORECASE,
)

_EXPERIMENTAL_PROSE_RE = re.compile(
    r"\b(?:experiment(?:s|al)?|dataset|accuracy|patients?|clinical|"
    r"model|algorithm|regression|significant|p\s*[<>=]|table\s+\d+|figure\s+\d+)\b",
    flags=re.IGNORECASE,
)

_REFERENCE_LINE_RE = re.compile(
    r"^\s*(?:\[\d+\]|\d{1,3}\.\s+[A-Z][a-z]+,?\s+[A-Z])"
)

_STANDALONE_REF_NUMBER_RE = re.compile(r"^\s*(?:\[\d{1,3}\]|\d{1,3}\.)\s*$")

_BIB_JOURNAL_DATE_RE = re.compile(
    r"\b(?:19|20)\d{2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b[^.\n]{0,20};\s*\d+"
    r"|\b\d{1,4}\(\d{1,4}\)\s*:\s*(?:p\.?\s*)?\d+(?:-\d+)?"
    r"|\bdoi\s*:\s*10\.\d{4,}/",
    flags=re.IGNORECASE,
)

_BIB_AUTHOR_INITIAL_RE = re.compile(
    r"\b[A-Z][a-z]{2,}(?:-[A-Z][a-z]+)?\s+[A-Z]{1,3}[,.]"
)

_CHART_TICK_LINE_RE = re.compile(
    r"^\s*(?:[-+]?\d+(?:[.,]\d+)?%?"
    r"|(?:\d{1,2}(?:st|nd|rd|th)?\s+)?(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)"
    r"(?:\s+\d{1,2}(?:st|nd|rd|th)?)?)\s*$",
    flags=re.IGNORECASE,
)


def normalize_section_label(value: Any) -> str:
    """Normalize a section heading for reliable section-type checks."""
    if not isinstance(value, str):
        return ""
    return normalize_section_heading(value)


def is_non_evidentiary_chunk(chunk: dict[str, Any]) -> bool:
    """Return True when a chunk belongs to references or administrative matter."""
    section_values = (
        chunk.get("section_title"),
        chunk.get("parent_section_title"),
    )

    return any(
        is_non_evidentiary_heading(value)
        for value in section_values
        if isinstance(value, str) and value.strip()
    )


def _looks_like_bibliography_chunk(stripped: str, lines: list[str]) -> bool:
    """Detect bibliography / reference lists even when misfiled under body headings."""
    ref_lines = sum(1 for line in lines if _REFERENCE_LINE_RE.match(line))
    if ref_lines >= 3 and ref_lines / len(lines) >= 0.5:
        return True

    standalone_markers = sum(
        1 for line in lines if _STANDALONE_REF_NUMBER_RE.match(line)
    )
    inline_numbered_entries = len(
        re.findall(
            r"(?:^|\n)\s*(?:\[\d{1,3}\]|\d{1,3}\.)\s+(?:[A-Z][a-z]+|\d{1,3}\.)",
            stripped,
        )
    )
    entry_markers = standalone_markers + inline_numbered_entries

    bib_date_vol_hits = len(_BIB_JOURNAL_DATE_RE.findall(stripped))
    author_initial_hits = len(_BIB_AUTHOR_INITIAL_RE.findall(stripped))

    if entry_markers >= 2 and (bib_date_vol_hits >= 1 or author_initial_hits >= 3):
        return True

    if bib_date_vol_hits >= 2 and author_initial_hits >= 3:
        return True

    return False


def is_low_quality_chunk(chunk: dict[str, Any]) -> bool:
    """Conservatively filter unusable boilerplate, OCR noise, references, and metadata.

    Preserves short scientific findings (e.g. 80-150 char sentences with
    experimental results) while rejecting headers, page numbers, axis ticks,
    pure CRediT author contribution blocks, acknowledgments, and reference lists.
    """
    content = chunk.get("content")
    if not isinstance(content, str):
        return True

    stripped = content.strip()
    if not stripped:
        return True

    non_ws = re.sub(r"\s+", "", stripped)
    if len(non_ws) < 25:
        return True

    alpha_words = re.findall(r"[A-Za-z]{2,}", stripped)
    if len(alpha_words) < 4:
        return True

    lines = [line.strip() for line in stripped.splitlines() if line.strip()]
    if not lines:
        return True

    # Reject chart-axis/numeric/date tick fragments lacking substantive prose.
    numeric_tokens = re.findall(r"[-+]?\d+(?:[.,]\d+)?%?", stripped)
    if len(alpha_words) < 6 and len(numeric_tokens) >= len(alpha_words):
        return True

    tick_lines = sum(1 for line in lines if _CHART_TICK_LINE_RE.match(line))
    prose_lines = sum(
        1 for line in lines if len(re.findall(r"[A-Za-z]{2,}", line)) >= 6
    )
    if len(lines) >= 5 and tick_lines / len(lines) >= 0.6 and prose_lines <= 1:
        return True

    # Reject chunks dominated by journal metadata, URLs, emails, or page labels.
    boilerplate_lines = sum(
        1 for line in lines if _BOILERPLATE_LINE_RE.search(line)
    )
    if len(alpha_words) < 35 and (
        boilerplate_lines / len(lines) >= 0.6
        or (
            boilerplate_lines >= 1
            and _STRONG_HEADER_FOOTER_RE.search(stripped)
            and len(lines) <= 4
        )
    ):
        return True

    # Reject CRediT authorship contribution blocks even when misfiled under a
    # body or truncated heading.
    lowered = stripped.lower()
    credit_hits = sum(1 for term in _CREDIT_ROLE_TERMS if term in lowered)
    if credit_hits >= 3 and len(stripped) < 1200:
        return True

    # Reject unheaded personal gratitude / acknowledgment blocks lacking research content.
    if (
        len(stripped) < 900
        and _ACKNOWLEDGMENT_PROSE_RE.search(stripped)
        and not _EXPERIMENTAL_PROSE_RE.search(stripped)
    ):
        return True

    # Reject short author/affiliation blocks without scientific findings.
    if len(stripped) < 320 and _AFFILIATION_RE.search(stripped):
        if "." not in stripped or len(alpha_words) < 25:
            return True

    # Reject raw bibliography/reference list chunks that slipped past sectioning.
    if _looks_like_bibliography_chunk(stripped, lines):
        return True

    return False


def filter_evidence_chunks(chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove non-evidentiary sections and low-quality chunks before ranking."""
    return [
        chunk
        for chunk in chunks
        if (
            isinstance(chunk, dict)
            and not is_non_evidentiary_chunk(chunk)
            and not is_low_quality_chunk(chunk)
        )
    ]
