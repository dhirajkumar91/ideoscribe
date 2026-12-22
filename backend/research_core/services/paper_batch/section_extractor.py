"""Section-aware PDF text + page-number chunking for long-paper analysis."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from research_core.services.paper_batch.context_budget import estimate_tokens

_CANONICAL_SECTIONS: list[tuple[str, re.Pattern[str]]] = [
    ("abstract", re.compile(r"^\s*(?:abstract)\b", re.IGNORECASE)),
    ("introduction", re.compile(r"^\s*(?:(?:\d+\.?|[ivx]+\.?)\s+)?introduction\b", re.IGNORECASE)),
    ("related_work", re.compile(r"^\s*(?:(?:\d+\.?|[ivx]+\.?)\s+)?(related\s+work|literature\s+review|background)\b", re.IGNORECASE)),
    ("methodology", re.compile(r"^\s*(?:(?:\d+\.?|[ivx]+\.?)\s+)?(method(?:ology|s)?|proposed\s+(?:approach|architecture|model)|approach)\b", re.IGNORECASE)),
    ("dataset", re.compile(r"^\s*(?:(?:\d+\.?|[ivx]+\.?)\s+)?(dataset|corpus|data\s+collection)\b", re.IGNORECASE)),
    ("experimental_setup", re.compile(r"^\s*(?:(?:\d+\.?|[ivx]+\.?)\s+)?(experimental\s+setup|experiments?|implementation\s+details)\b", re.IGNORECASE)),
    ("results", re.compile(r"^\s*(?:(?:\d+\.?|[ivx]+\.?)\s+)?(results?|evaluation|quantitative\s+analysis)\b", re.IGNORECASE)),
    ("discussion", re.compile(r"^\s*(?:(?:\d+\.?|[ivx]+\.?)\s+)?discussion\b", re.IGNORECASE)),
    ("limitations", re.compile(r"^\s*(?:(?:\d+\.?|[ivx]+\.?)\s+)?limitations?\b", re.IGNORECASE)),
    ("conclusion", re.compile(r"^\s*(?:(?:\d+\.?|[ivx]+\.?)\s+)?(conclusions?|summary|future\s+work)\b", re.IGNORECASE)),
    ("references", re.compile(r"^\s*(?:(?:\d+\.?|[ivx]+\.?)\s+)?(references|bibliography)\b", re.IGNORECASE)),
]


@dataclass
class PaperChunk:
    chunk_index: int
    section: str
    page_numbers: list[int] = field(default_factory=list)
    text: str = ""
    estimated_tokens: int = 0


def _detect_section(line: str, current: str) -> str:
    clean = line.strip()
    if len(clean) > 85 or len(clean) < 3:
        return current
    for name, pattern in _CANONICAL_SECTIONS:
        if pattern.match(clean):
            return name
    return current


def extract_pages_from_pdf(pdf_path: str | Path) -> list[tuple[int, str]]:
    """Deterministic page-by-page extraction using PyMuPDF without touching figure/table pipelines."""
    import fitz

    pages: list[tuple[int, str]] = []
    with fitz.open(str(pdf_path)) as doc:
        for idx, page in enumerate(doc, start=1):
            txt = page.get_text("text") or ""
            if txt.strip():
                pages.append((idx, txt))
    return pages


def chunk_paper_sections(
    pages: list[tuple[int, str]],
    *,
    chunk_size_tokens: int | None = None,
    chunk_overlap_tokens: int | None = None,
    max_chunks: int | None = None,
) -> list[PaperChunk]:
    """Group PDF pages by detected academic sections and split bounded chunks with page provenance."""
    from research_core.config import PlatformSettings

    agents = PlatformSettings.from_env().agents
    target_tokens = max(400, int(chunk_size_tokens or agents.paper_analysis_chunk_size_tokens))
    overlap_tokens = max(0, int(chunk_overlap_tokens if chunk_overlap_tokens is not None else agents.paper_analysis_chunk_overlap_tokens))
    cap_chunks = max(1, int(max_chunks or agents.paper_analysis_max_chunks))

    current_section = "preamble"
    section_segments: list[tuple[str, int, str]] = []

    for page_num, page_text in pages:
        lines = page_text.splitlines()
        buf: list[str] = []
        seg_section = current_section
        for line in lines:
            detected = _detect_section(line, current_section)
            if detected != current_section and buf:
                section_segments.append((seg_section, page_num, "\n".join(buf).strip()))
                buf = []
                seg_section = detected
            elif detected != current_section:
                seg_section = detected
            current_section = detected
            buf.append(line)
        if buf:
            text_block = "\n".join(buf).strip()
            if text_block:
                section_segments.append((seg_section, page_num, text_block))

    chunks: list[PaperChunk] = []
    cur_lines: list[str] = []
    cur_pages: list[int] = []
    cur_section = section_segments[0][0] if section_segments else "full_text"
    cur_tokens = 0

    def _flush(next_sec: str = "") -> None:
        nonlocal cur_lines, cur_pages, cur_tokens, cur_section
        if not cur_lines:
            if next_sec:
                cur_section = next_sec
            return
        body = "\n\n".join(cur_lines).strip()
        if body:
            chunks.append(
                PaperChunk(
                    chunk_index=len(chunks),
                    section=cur_section,
                    page_numbers=sorted(set(cur_pages)),
                    text=body,
                    estimated_tokens=estimate_tokens(body),
                )
            )
        if overlap_tokens > 0 and cur_lines:
            overlap_chars = int(overlap_tokens * 3.5)
            tail = body[-overlap_chars:] if len(body) > overlap_chars else ""
            cur_lines = [tail] if tail else []
            cur_pages = [cur_pages[-1]] if tail and cur_pages else []
            cur_tokens = estimate_tokens(tail)
        else:
            cur_lines = []
            cur_pages = []
            cur_tokens = 0
        if next_sec:
            cur_section = next_sec

    for sec, pnum, text_block in section_segments:
        if len(chunks) >= cap_chunks:
            break
        # Skip massive raw reference tails once cap is approaching, preserving core body sections.
        seg_tok = estimate_tokens(text_block)
        if sec != cur_section and cur_tokens >= max(200, target_tokens // 3):
            _flush(next_sec=sec)
        elif sec != cur_section and not cur_lines:
            cur_section = sec

        if cur_tokens + seg_tok > target_tokens and cur_lines:
            _flush(next_sec=sec)
            if len(chunks) >= cap_chunks:
                break

        cur_lines.append(f"[Page {pnum} | Section: {sec}]\n{text_block}")
        cur_pages.append(pnum)
        cur_tokens += seg_tok

    if len(chunks) < cap_chunks and cur_lines:
        _flush()

    return chunks[:cap_chunks]
