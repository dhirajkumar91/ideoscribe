"""Text helpers for the Gap-to-Paper writer: citation markers, verbatim-copy checks, word counts."""

from __future__ import annotations

import re
import unicodedata

# What an invented citation key looks like: author + year (+ word), e.g. "smith2020deep".
_INVENTED_KEY_SHAPE = re.compile(r"^[a-z][a-z_-]*(19|20)\d{2}[a-z0-9_.:-]*$")
# A bracket group that is not part of a markdown link: [ ... ] not followed by "(".
_BRACKET_GROUP = re.compile(r"\[([^\[\]\n]{1,400})\](?!\()")
_WORD = re.compile(r"[a-z0-9]+")


def word_count(text: str) -> int:
    return len(re.findall(r"\b\w+\b", text or ""))


_PAGE_PART = re.compile(r"^(p|pp|page|pages)\.?\s*\d+([-–]\d+)?$", re.I)


def _split_key_list(inner: str) -> list[str]:
    parts = re.split(r"[;,]\s*|\s+and\s+", inner.strip())
    cleaned = [p.strip().lstrip("@").strip() for p in parts if p.strip()]
    # "[key, p.3]" -> key only; page pointers belong to the notes, not the citation.
    return [p for p in cleaned if not _PAGE_PART.match(p)]


def normalize_citations(text: str, allowed_keys: set[str]) -> tuple[str, list[str], list[str]]:
    """Rewrite citation groups to one key per bracket and drop keys that are not allowed.

    "[smith2020deep, lee2021graph]" -> "[smith2020deep][lee2021graph]". Keys the writer invented
    (not in ``allowed_keys``) are removed so the paper can never cite a non-existent source.
    Brackets that are not citations, such as "[MISSING: ...]" or "[1]", are left untouched.

    Returns (text, used_keys_in_order, dropped_keys).
    """
    used: list[str] = []
    dropped: list[str] = []

    def replace(match: re.Match[str]) -> str:
        inner = match.group(1)
        if inner.upper().startswith("MISSING"):
            return match.group(0)
        parts = _split_key_list(inner)

        def is_citation(part: str) -> bool:
            return part in allowed_keys or part.lower() in allowed_keys or bool(
                _INVENTED_KEY_SHAPE.match(part.lower())
            )

        # Only rewrite groups made entirely of citation keys; leave "[RQ1]", "[optional]" alone.
        if not parts or not all(is_citation(p) for p in parts):
            return match.group(0)
        kept: list[str] = []
        for part in parts:
            key = part if part in allowed_keys else part.lower()
            if key in allowed_keys:
                kept.append(key)
                if key not in used:
                    used.append(key)
            elif part not in dropped:
                dropped.append(part)
        return "".join(f"[{k}]" for k in kept)

    out = _BRACKET_GROUP.sub(replace, text or "")
    # Tidy spaces left behind by removed citations: "word  ." -> "word."
    out = re.sub(r"[ \t]+([.,;:])", r"\1", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    return out, used, dropped


def strip_leading_heading(text: str, heading: str) -> str:
    """Remove a heading the model repeated at the top of its section body."""
    lines = (text or "").strip().splitlines()
    while lines:
        first = lines[0].strip()
        bare = re.sub(r"^#+\s*", "", first).strip().strip("*").strip()
        bare_heading = re.sub(r"^\d+(\.\d+)*\.?\s*", "", heading).strip().lower()
        bare_first = re.sub(r"^\d+(\.\d+)*\.?\s*", "", bare).strip().lower()
        if first.startswith("#") and (bare_first == bare_heading or not bare_first):
            lines.pop(0)
        elif bare_first == bare_heading:
            lines.pop(0)
        else:
            break
    # Section bodies use "### " for sub-headings; demote any "#"/"##" the model used.
    fixed = [re.sub(r"^#{1,2}\s+", "### ", ln) for ln in lines]
    return "\n".join(fixed).strip()


def _tokens(text: str) -> list[str]:
    folded = unicodedata.normalize("NFKD", text or "").lower()
    return _WORD.findall(folded)


def shingles(text: str, size: int = 8) -> set[tuple[str, ...]]:
    toks = _tokens(text)
    return {tuple(toks[i : i + size]) for i in range(len(toks) - size + 1)}


def copies_source(candidate: str, source: str, *, size: int = 8) -> bool:
    """True when ``candidate`` repeats any run of ``size`` consecutive words from ``source``."""
    cand = shingles(candidate, size)
    return bool(cand) and not cand.isdisjoint(shingles(source, size))
