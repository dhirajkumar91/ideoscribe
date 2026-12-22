"""
Text-to-chunk stage of ingestion: lines -> sections -> overlapping chunks.

1. Line filtering: drop lines that sit inside extracted tables and repeated
   running headers/footers (the canonical page text is never modified).
2. Sectioning: group lines under detected headings, keeping exact
   page-relative source offsets for every line.
3. Chunking: split each evidentiary section into ~1200-character chunks
   with 200 characters of overlap at natural boundaries, each carrying the
   source spans that map it back to the PDF page text.
"""

import math
import re

from ingestion.extraction.heading_utils import (
    is_boilerplate_heading_candidate,
    is_non_evidentiary_heading,
    is_reference_heading,
    normalize_section_heading,
)
from retrieval.evidence_filtering import is_low_quality_chunk

# Configurable top-level headings.
# These headings start a new parent section.
TOP_LEVEL_HEADINGS = {
    "abstract",
    "introduction",
    "results",
    "discussion",
    "conclusion",
    "conclusions",
    "literature review",
    "related work",
    "background",
    "limitations",
    "future work",
    "material and methods",
    "materials and methods",
    "methods",
    "methodology",
    "experimental results",
    "results and discussion",
    "acknowledgements",
    "acknowledgments",
    "appendix",
    "appendices",
    "supplementary materials",
    "references",
    "bibliography",
}


def normalize_heading(text):
    """Normalize heading text, including numbering and punctuation."""
    return normalize_section_heading(text)


def _trim_line_record(line):
    """Return visible line text and its exact page-relative source offsets."""
    text = line.get("text", "")
    start = line.get("text_start")
    end = line.get("text_end")

    if start is None or end is None:
        raise ValueError(
            "Source-aware text lines must contain text_start and text_end."
        )

    left_trim = len(text) - len(text.lstrip())
    right_trimmed = len(text.rstrip())
    trimmed = text[left_trim:right_trimmed]

    if not trimmed:
        return None

    return {
        "text": trimmed,
        "page_number": line["page_number"],
        "page_text_start": int(start) + left_trim,
        "page_text_end": int(start) + right_trimmed,
        "source_line_text_start": int(start),
        "source_line_text_end": int(end),
        "coordinates": line.get("coordinates"),
        "block_number": line.get("block_number"),
        "line_number": line.get("line_number"),
    }


def _fallback_lines_from_pages(pages):
    """
    Compatibility path for callers that do not supply text_lines.

    This calculates offsets directly from the page's canonical text. The
    production document-processing flow should pass extractor-provided lines.
    """
    lines = []
    for page in pages:
        page_number = page["page_number"]
        page_text = page.get("text", "")
        offset = 0
        for line_number, raw_line in enumerate(page_text.splitlines(keepends=True), 1):
            content = raw_line.rstrip("\r\n")
            record = {
                "page_number": page_number,
                "line_number": line_number,
                "text": content,
                "text_start": offset,
                "text_end": offset + len(content),
            }
            if content.strip():
                lines.append(record)
            offset += len(raw_line)
    return lines


def split_into_sections(pages, headings, text_lines=None):
    """
    Split canonical page text into sections while preserving exact provenance.

    Each section contains:
    - section_title and parent_section_title
    - page_start and page_end
    - content: a section-level text view made from source lines
    - page_spans: compatibility mappings from section offsets to page offsets
    - source_spans: detailed source mappings, including line coordinates

    Section offsets refer to section["content"]. Page offsets refer to the
    canonical pages[n]["text"] string created by pdf_extractor.py. End offsets
    are exclusive Python Unicode character offsets.
    """
    sections = []

    if text_lines is None:
        text_lines = _fallback_lines_from_pages(pages)

    heading_keys = set()
    heading_lookup = {}
    legacy_heading_lookup = {}

    # Keep a title lookup for every heading, but use text-only matching solely
    # for records that do not have source offsets. This allows newer
    # offset-aware records and older legacy records to coexist safely.
    for heading in headings:
        normalized_title = normalize_heading(heading.get("text", ""))
        if not normalized_title:
            continue

        heading_lookup.setdefault(normalized_title, heading["text"])

        text_start = heading.get("text_start")
        text_end = heading.get("text_end")

        if text_start is not None and text_end is not None:
            heading_keys.add((
                heading["page_number"],
                text_start,
                text_end,
            ))
        else:
            legacy_heading_lookup.setdefault(
                normalized_title, heading["text"]
            )

    current_section_title = None
    current_parent_title = None
    active_parent_title = None
    current_content_lines = []

    def save_section():
        if current_section_title is None or not current_content_lines:
            return

        content_parts = []
        page_spans = []
        source_spans = []
        section_offset = 0

        for index, item in enumerate(current_content_lines):
            if index:
                content_parts.append("\n")
                section_offset += 1

            line_text = item["text"]
            section_start = section_offset
            section_end = section_start + len(line_text)
            content_parts.append(line_text)

            source_span = {
                "page_number": item["page_number"],
                "section_text_start": section_start,
                "section_text_end": section_end,
                "page_text_start": item["page_text_start"],
                "page_text_end": item["page_text_end"],
                "block_number": item.get("block_number"),
                "line_number": item.get("line_number"),
                "coordinates": item.get("coordinates"),
            }
            source_spans.append(source_span)

            # Keep the previous page_spans shape available to existing code.
            page_spans.append({
                "page_number": item["page_number"],
                "start": section_start,
                "end": section_end,
                "page_text_start": item["page_text_start"],
                "page_text_end": item["page_text_end"],
            })
            section_offset = section_end

        content = "".join(content_parts)
        if not content.strip():
            return

        source_pages = sorted({span["page_number"] for span in source_spans})
        if not source_pages:
            return

        sections.append({
            "section_title": current_section_title,
            "parent_section_title": current_parent_title,
            "page_start": source_pages[0],
            "page_end": source_pages[-1],
            "content": content,
            "page_spans": page_spans,
            "source_spans": source_spans,
        })

    # Sort by page and extraction order. The extractor emits these in page order.
    ordered_lines = sorted(
        text_lines,
        key=lambda item: (
            item["page_number"],
            item.get("text_start", 0),
            item.get("line_number", 0),
        ),
    )

    for raw_line in ordered_lines:
        item = _trim_line_record(raw_line)
        if item is None:
            continue

        line = item["text"]
        normalized_line = normalize_heading(line)

        # Prefer exact page-relative heading offsets where available. This
        # prevents an ordinary body line with the same text from being treated
        # as a heading merely because its wording matches.
        is_detected_heading = (
            item["page_number"],
            item["source_line_text_start"],
            item["source_line_text_end"],
        ) in heading_keys

        if not is_detected_heading:
            is_detected_heading = normalized_line in legacy_heading_lookup

        if is_detected_heading:
            save_section()
            current_section_title = heading_lookup.get(
                normalized_line, line
            )

            if normalized_line in TOP_LEVEL_HEADINGS:
                active_parent_title = current_section_title
                current_parent_title = None
            else:
                current_parent_title = active_parent_title

            current_content_lines = []
            continue

        if re.fullmatch(r"\d{1,4}", line.strip()):
            continue

        if current_section_title is None:
            continue

        current_content_lines.append(item)

    save_section()
    return sections


def find_chunk_boundary(text, start, max_end):
    """
    Find a natural chunk boundary.

    Preference:
    1. Paragraph boundary
    2. Sentence boundary
    3. Word boundary
    4. Hard character boundary
    """
    if max_end >= len(text):
        return len(text)

    minimum_end = start + int((max_end - start) * 0.70)

    boundary = text.rfind("\n\n", minimum_end, max_end)
    if boundary != -1:
        return boundary

    sentence_matches = list(
        re.finditer(r"[.!?]\s+", text[minimum_end:max_end])
    )
    if sentence_matches:
        return minimum_end + sentence_matches[-1].end()

    boundary = text.rfind(" ", minimum_end, max_end)
    if boundary != -1:
        return boundary

    return max_end


def _chunk_text_with_offsets(text, chunk_size=1200, overlap=200):
    """
    Split text into overlapping chunks and preserve offsets into the exact
    section content passed to this function.
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size must be greater than zero.")
    if overlap < 0:
        raise ValueError("overlap cannot be negative.")
    if overlap >= chunk_size:
        raise ValueError("overlap must be smaller than chunk_size.")

    if not text:
        return []

    chunks = []
    start = 0

    while start < len(text):
        max_end = min(start + chunk_size, len(text))
        end = find_chunk_boundary(text, start, max_end)

        content_start = start
        content_end = end

        while content_start < content_end and text[content_start].isspace():
            content_start += 1
        while content_end > content_start and text[content_end - 1].isspace():
            content_end -= 1

        content = text[content_start:content_end]
        if content:
            chunks.append({
                "content": content,
                "content_start": content_start,
                "content_end": content_end,
            })

        if end >= len(text):
            break

        next_start = max(start + 1, end - overlap)
        while next_start < end and not text[next_start - 1].isspace():
            next_start += 1
        if next_start >= end:
            next_start = end

        start = next_start

    return chunks


def chunk_text(text, chunk_size=1200, overlap=200):
    """Public text-only chunking function; preserves the list-of-strings API."""
    return [
        chunk["content"]
        for chunk in _chunk_text_with_offsets(
            text=text,
            chunk_size=chunk_size,
            overlap=overlap,
        )
    ]


def _source_spans_for_chunk(section, chunk_start, chunk_end):
    """
    Intersect a chunk's section offsets with section source spans and translate
    the overlap into exact page-relative offsets.
    """
    result = []

    for span in section.get("source_spans", []):
        overlap_start = max(chunk_start, span["section_text_start"])
        overlap_end = min(chunk_end, span["section_text_end"])

        if overlap_start >= overlap_end:
            continue

        page_start = (
            span["page_text_start"]
            + overlap_start
            - span["section_text_start"]
        )
        page_end = page_start + (overlap_end - overlap_start)

        result.append({
            "page_number": span["page_number"],
            "section_text_start": overlap_start,
            "section_text_end": overlap_end,
            "page_text_start": page_start,
            "page_text_end": page_end,
            "block_number": span.get("block_number"),
            "line_number": span.get("line_number"),
            "coordinates": span.get("coordinates"),
        })

    return result


def _valid_bbox(coordinates):
    """Return a normalized PDF bounding box, or None when it is unavailable."""
    if not isinstance(coordinates, dict):
        return None

    try:
        x0 = float(coordinates["x0"])
        y0 = float(coordinates["y0"])
        x1 = float(coordinates["x1"])
        y1 = float(coordinates["y1"])
    except (KeyError, TypeError, ValueError):
        return None

    if not all(math.isfinite(value) for value in (x0, y0, x1, y1)):
        return None

    if x1 <= x0 or y1 <= y0:
        return None

    return x0, y0, x1, y1


def filter_table_text_lines(text_lines, tables, minimum_overlap=0.5):
    """
    Return paragraph lines after excluding lines substantially inside tables.

    The original text_lines collection and its records are never modified.
    A line is excluded only when:
    - it belongs to the same page as an extracted table;
    - its center lies inside the table bounding box; and
    - at least minimum_overlap of its own bounding-box area intersects
      the table.

    Lines without usable geometry are retained to avoid losing source text.
    """
    if not text_lines or not tables:
        return list(text_lines or []), 0

    tables_by_page = {}

    for table in tables:
        page_number = table.get("page_number", table.get("page_start"))
        table_bbox = _valid_bbox(table.get("coordinates"))

        if page_number is None or table_bbox is None:
            continue

        tables_by_page.setdefault(page_number, []).append(table_bbox)

    paragraph_lines = []
    excluded_count = 0

    for line in text_lines:
        line_bbox = _valid_bbox(line.get("coordinates"))
        page_number = line.get("page_number")

        if line_bbox is None or page_number not in tables_by_page:
            paragraph_lines.append(line)
            continue

        lx0, ly0, lx1, ly1 = line_bbox
        line_area = (lx1 - lx0) * (ly1 - ly0)
        line_center_x = (lx0 + lx1) / 2
        line_center_y = (ly0 + ly1) / 2

        overlaps_table = False

        for tx0, ty0, tx1, ty1 in tables_by_page[page_number]:
            intersection_width = max(0.0, min(lx1, tx1) - max(lx0, tx0))
            intersection_height = max(0.0, min(ly1, ty1) - max(ly0, ty0))
            intersection_area = intersection_width * intersection_height

            overlap_ratio = intersection_area / line_area

            center_inside_table = (
                tx0 <= line_center_x <= tx1
                and ty0 <= line_center_y <= ty1
            )

            if center_inside_table and overlap_ratio >= minimum_overlap:
                overlaps_table = True
                break

        if overlaps_table:
            excluded_count += 1
        else:
            paragraph_lines.append(line)

    return paragraph_lines, excluded_count


def filter_running_headers_and_footers(text_lines, pages=None):
    """Exclude repeated page headers/footers and journal boilerplate from chunking lines.

    Canonical DocumentPage text and original line records are never mutated.
    """
    if not text_lines:
        return []

    normalized_pages = {}
    for line in text_lines:
        text = re.sub(r"\s+", " ", str(line.get("text", ""))).strip()
        if not text:
            continue
        page_num = line.get("page_number")
        # Track short header/footer candidates across distinct pages.
        if len(text) <= 140:
            normalized_key = re.sub(r"\b\d+\b", "#", text.lower())
            normalized_pages.setdefault(normalized_key, set()).add(page_num)

    total_pages = len(pages) if pages else len({line.get("page_number") for line in text_lines})
    repeated_threshold = max(3, int(total_pages * 0.5)) if total_pages >= 3 else 999

    retained = []
    for line in text_lines:
        raw_text = str(line.get("text", "")).strip()
        if not raw_text:
            continue
        if is_boilerplate_heading_candidate(raw_text) and len(raw_text) <= 180:
            continue
        if len(raw_text) <= 140:
            normalized_key = re.sub(r"\b\d+\b", "#", re.sub(r"\s+", " ", raw_text).lower())
            if len(normalized_pages.get(normalized_key, set())) >= repeated_threshold:
                continue
        retained.append(line)

    return retained


def chunk_sections(
    sections,
    chunk_size=1200,
    overlap=200,
    include_references=False,
    include_non_evidentiary=False,
    filter_noise=True,
):
    """
    Convert sections into overlapping chunks while retaining exact source
    provenance. source_spans map each chunk segment to canonical page text.
    """
    document_chunks = []

    for section in sections:
        section_title = section["section_title"]

        if not include_references and is_reference_heading(section_title):
            continue

        if not include_non_evidentiary and is_non_evidentiary_heading(section_title):
            continue

        text_chunks = _chunk_text_with_offsets(
            section["content"],
            chunk_size=chunk_size,
            overlap=overlap,
        )

        section_chunk_number = 0
        for chunk in text_chunks:
            if filter_noise and is_low_quality_chunk({"content": chunk["content"]}):
                continue
            section_chunk_number += 1
            chunk_start = chunk["content_start"]
            chunk_end = chunk["content_end"]

            source_spans = _source_spans_for_chunk(
                section, chunk_start, chunk_end
            )

            # Legacy sections may have page_spans but not detailed source spans.
            if not source_spans:
                source_spans = [
                    {
                        "page_number": span["page_number"],
                        "section_text_start": max(chunk_start, span["start"]),
                        "section_text_end": min(chunk_end, span["end"]),
                        "page_text_start": None,
                        "page_text_end": None,
                        "block_number": None,
                        "line_number": None,
                        "coordinates": None,
                    }
                    for span in section.get("page_spans", [])
                    if span["start"] < chunk_end and span["end"] > chunk_start
                ]

            source_pages = sorted({
                span["page_number"] for span in source_spans
            })
            if not source_pages:
                raise ValueError(
                    f"Could not determine source pages for chunk "
                    f"{len(document_chunks) + 1} in section '{section_title}'."
                )

            document_chunks.append({
                "chunk_index": len(document_chunks) + 1,
                "section_chunk_index": section_chunk_number,
                "section_title": section_title,
                "parent_section_title": section["parent_section_title"],
                "page_start": source_pages[0],
                "page_end": source_pages[-1],
                "source_pages": source_pages,
                "content_start": chunk_start,
                "content_end": chunk_end,
                "source_spans": source_spans,
                "content": chunk["content"],
                "character_count": len(chunk["content"]),
            })

    return document_chunks
