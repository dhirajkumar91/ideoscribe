import re


REFERENCE_SECTION_NAMES = {
    "reference",
    "references",
    "bibliography",
    "bibliographies",
    "literature cited",
    "works cited",
}

NON_EVIDENTIARY_SECTION_PATTERNS = (
    r"references?",
    r"bibliograph(?:y|ies)",
    r"literature\s+cited",
    r"works\s+cited",
    r"acknowledg(?:e)?ments?",
    r"authorship\s+contributions?",
    r"credit\s+authorship\s+contribution(?:\s+statement)?",
    r"author(?:\(s\)|s)?\s+contributions?",
    r"author(?:\s+information|\s+details|\s+biograph(?:y|ies))",
    r"about\s+the\s+authors?",
    r"contributors?",
    r"conflicts?\s+of\s+interest",
    r"competing\s+(?:financial\s+)?interests?",
    r"declaration(?:s)?(?:\s+of\s+(?:competing\s+)?interests?)?",
    r"funding(?:\s+(?:information|statement|sources?|acquisition))?",
    r"financial\s+support",
    r"data\s+availability(?:\s+statement)?",
    r"code\s+availability",
    r"ethic(?:s|al)\s*(?:statement|approval|committee|considerations)?",
    r"institutional\s+review\s+board",
    r"informed\s+consent",
    r"consent\s+for\s+publication",
    r"publisher(?:'|’)?s\s+note",
    r"supplementary\s+(?:material|materials|information|data)",
    r"appendi(?:x|ces)",
    r"abbreviations?",
    r"nomenclature",
    r"correspondence",
    r"corresponding\s+author",
    r"article\s+info",
    r"highlights?",
)

_NON_EVIDENTIARY_HEADING_RE = re.compile(
    r"^(?:" + "|".join(NON_EVIDENTIARY_SECTION_PATTERNS) + r")(?:\b|$)",
    flags=re.IGNORECASE,
)

_BOILERPLATE_HEADING_RE = re.compile(
    r"(?:\b(?:e-?issn|issn|doi)\s*:|https?://|www\.|\bemail\s*:|@|"
    r"©|\bcopyright\b|\ball\s+rights\s+reserved\b|"
    r"^\s*pg\.?\s*\d+\b|^\s*page\s+\d+(?:\s+of\s+\d+)?\s*$|"
    r"\bvol(?:ume)?\s*[-:.]?\s*\d+\b.*\bissue\s*[-:.]?\s*\d+\b)",
    flags=re.IGNORECASE,
)


def normalize_section_heading(text):
    """
    Normalize a section heading for comparison without changing
    the original heading stored in the document.

    Examples:
        "7. References"       -> "references"
        "References:"        -> "references"
        "8.1 Bibliography"   -> "bibliography"
        "1. Introduction"   -> "introduction"
    """
    normalized = re.sub(r"\s+", " ", str(text or "")).strip().lower()

    # Remove a leading section number, e.g. 7., 8.1, or 2.3.1.
    normalized = re.sub(
        r"^\d+(?:\.\d+)*\.?\s+",
        "",
        normalized,
    )

    # Remove common punctuation around the heading.
    return normalized.strip(" \t\r\n:;,.-–—")


def is_reference_heading(text):
    """Return True when text identifies a references/bibliography section."""
    return normalize_section_heading(text) in REFERENCE_SECTION_NAMES


def is_non_evidentiary_heading(text):
    """Return True for headings of references, acknowledgments, or admin matter."""
    normalized = normalize_section_heading(text)
    if not normalized:
        return False
    return bool(_NON_EVIDENTIARY_HEADING_RE.match(normalized))


def is_boilerplate_heading_candidate(text):
    """Return True when a line is a running header/footer, URL, email, or ISSN/DOI."""
    cleaned = str(text or "").strip()
    if not cleaned:
        return True
    return bool(_BOILERPLATE_HEADING_RE.search(cleaned))