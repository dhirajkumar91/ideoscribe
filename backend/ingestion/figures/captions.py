"""Caption recognition, figure references in body text, and type hints."""

from __future__ import annotations

import re


# "Figure 3.", "Fig. 3:", "FIG 3 |", "Figure 3 Accuracy ...", "Chart 2 -",
# "Diagram 1". A number is required so ordinary sentences starting with
# "Diagram of ..." are not taken as captions. After the number comes either
# punctuation or a capitalised word: "Figure 3 shows ..." is body text.
# Only the label and numerals are case-insensitive: the capital-letter test
# after the number must stay case-sensitive.
CAPTION_PATTERN = re.compile(
    r"^\s*(?P<label>(?i:fig(?:ure)?s?\.?|chart|diagram))\s*"
    r"(?P<number>\d{1,3}|(?i:[ivxlc]{1,6}))(?P<suffix>[a-z]?)\b"
    r"(?P<after>\s*[.:|\-–—)]|\s+[A-Z(\"'“]|\s*$)",
)

_WHITESPACE = re.compile(r"\s+")
_LINE_HYPHEN = re.compile(r"(?<=[a-z])-\s*\n\s*(?=[a-z])")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z(\[])")

MAX_CAPTION_CHARS = 600
MAX_REFERENCE_SENTENCES = 3
MAX_REFERENCE_CHARS = 350

_ROMAN = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}


def normalize_text(text: str) -> str:
    text = _LINE_HYPHEN.sub("", str(text or ""))
    return _WHITESPACE.sub(" ", text).strip()


def _roman_to_int(value: str) -> int | None:
    total, previous = 0, 0
    for char in reversed(value.lower()):
        number = _ROMAN.get(char)
        if number is None:
            return None
        total = total - number if number < previous else total + number
        previous = max(previous, number)
    return total or None


def parse_caption(text: str) -> dict | None:
    """
    Return {"number", "label", "text"} when text starts like a figure
    caption, otherwise None. text is normalised and length-capped.
    """
    cleaned = normalize_text(text)
    match = CAPTION_PATTERN.match(cleaned)
    if not match:
        return None

    raw_number = match.group("number")
    number = int(raw_number) if raw_number.isdigit() else _roman_to_int(raw_number)
    if number is None:
        return None

    caption = cleaned
    if len(caption) > MAX_CAPTION_CHARS:
        cut = caption[:MAX_CAPTION_CHARS]
        sentence_end = cut.rfind(". ")
        caption = cut[: sentence_end + 1] if sentence_end > 80 else cut.rstrip() + "…"

    return {
        "number": number,
        "label": match.group("label").lower().rstrip("."),
        "text": caption,
    }


def _reference_pattern(number: int) -> re.Pattern:
    # "Fig. 3", "Figure 3a", "Figs. 2 and 3", "Figures 2-3" (3 must be a
    # whole number, not part of 30).
    return re.compile(
        rf"\bfig(?:ure)?s?\.?\s*(?:\d+[a-z]?\s*(?:,|and|&|-|–|to)\s*)*{number}(?!\d)(?!\.\d)",
        re.IGNORECASE,
    )


def find_reference_sentences(page_texts: list[str], number: int | None, caption: str | None = None):
    """
    Body sentences that cite figure `number`, in document order, without the
    caption itself. Returns at most MAX_REFERENCE_SENTENCES sentences.
    """
    if not number:
        return []

    pattern = _reference_pattern(number)
    caption_text = normalize_text(caption or "")
    caption_key = caption_text[:80].lower()
    sentences = []
    seen = set()

    for page_text in page_texts:
        text = normalize_text(page_text)
        if not pattern.search(text):
            continue
        # Remove the caption first: it often runs into the next paragraph
        # without a full stop, which would hide that paragraph's sentence.
        if caption_text and caption_text in text:
            text = text.replace(caption_text, ". ")
        for sentence in _SENTENCE_SPLIT.split(text):
            if not pattern.search(sentence):
                continue
            sentence = sentence.strip()
            # Skip the caption (and any other caption-like line).
            if parse_caption(sentence):
                continue
            if caption_key and sentence[:80].lower() == caption_key:
                continue
            if len(sentence) > MAX_REFERENCE_CHARS:
                sentence = sentence[:MAX_REFERENCE_CHARS].rstrip() + "…"
            key = sentence.lower()
            if key in seen:
                continue
            seen.add(key)
            sentences.append(sentence)
            if len(sentences) >= MAX_REFERENCE_SENTENCES:
                return sentences

    return sentences


# Ordered: the first matching type wins. Keywords are matched against the
# caption only; this is a hint until a vision classifier is configured.
_TYPE_KEYWORDS = (
    # Matrices, heat maps and word clouds fit none of the chart types; stop
    # them from matching generic words such as "vs." further down.
    ("other", (r"\bconfusion matri", r"\bheat\s*maps?\b", r"\bword\s*clouds?\b", r"\bcorrelation matri")),
    ("pie_chart", (r"\bpie\b", r"\bdonut\b", r"\bdoughnut\b")),
    ("bar_chart", (r"\bbar\s*(?:chart|graph|plot)s?\b", r"\bhistograms?\b")),
    ("scatter_plot", (r"\bscatter", r"\bt-?sne\b", r"\bumap\b", r"\bembedding space\b")),
    ("line_chart", (
        r"\bline\s*(?:chart|graph|plot)s?\b", r"\bcurves?\b", r"\bover time\b",
        r"\btrends?\b", r"\bconvergence\b", r"\bepochs?\b", r"\btime series\b",
        r"\bloss\b", r"\broc\b", r"\bprecision-recall\b",
    )),
    ("architecture", (
        r"\barchitecture\b", r"\bframework\b", r"\bnetwork structure\b",
        r"\bmodel structure\b", r"\boverview of (?:the|our)\b", r"\bproposed (?:model|method|system|approach)\b",
        r"\bsystem design\b", r"\bencoder\b", r"\bdecoder\b",
    )),
    ("diagram_flowchart", (
        r"\bflow\s*chart\b", r"\bflowchart\b", r"\bworkflow\b", r"\bpipeline\b",
        r"\bprocess(?:ing)? flow\b", r"\bschematic\b", r"\bdiagram\b",
    )),
    ("photo_or_medical_image", (
        r"\bx-?rays?\b", r"\bct\b", r"\bmri\b", r"\bradiograph", r"\bphotographs?\b",
        r"\bmicroscop", r"\bscan(?:s|ned)?\b", r"\bsample images?\b", r"\bexample images?\b",
        r"\bscreenshots?\b", r"\bfundus\b", r"\bhistolog",
    )),
    ("line_chart", (r"\bplot(?:ted|s)?\b", r"\bgraph\b", r"\bvs\.?\b", r"\bversus\b")),
    ("bar_chart", (r"\bcomparison\b", r"\bdistribution\b", r"\bfrequency\b")),
)

FIGURE_TYPES = (
    "bar_chart",
    "line_chart",
    "pie_chart",
    "scatter_plot",
    "diagram_flowchart",
    "architecture",
    "equation",
    "photo_or_medical_image",
    "other",
)


def guess_figure_type(caption: str | None) -> tuple[str, float | None]:
    """
    (figure_type, confidence) from caption keywords. Confidence is a rough
    prior, not a calibrated probability: 0.5 for a specific keyword, 0.3 for
    generic ones ("plot", "comparison"), None when nothing matched.
    """
    text = (caption or "").lower()
    if not text:
        return "other", None

    generic_start = len(_TYPE_KEYWORDS) - 2
    for index, (figure_type, patterns) in enumerate(_TYPE_KEYWORDS):
        if any(re.search(pattern, text) for pattern in patterns):
            return figure_type, (0.3 if index >= generic_start else 0.5)
    return "other", None


_CITATION = re.compile(
    r"\bfig(?:ure)?s?\.?\s*(\d{1,3}(?:[a-z]\b)?(?:\s*(?:,|and|&|-|–)\s*\d{1,3}[a-z]?)*)",
    re.IGNORECASE,
)


def cited_figure_numbers(text: str) -> list[int]:
    """Figure numbers a passage cites: "Fig. 3", "Figures 2 and 4" -> [3] / [2, 4]."""
    numbers = []
    for match in _CITATION.finditer(text or ""):
        group = match.group(1)
        # "Figures 2-4" is a range; anything else is a list.
        bounds = re.fullmatch(r"\s*(\d{1,3})[a-z]?\s*[-–]\s*(\d{1,3})[a-z]?\s*", group)
        if bounds and int(bounds.group(1)) < int(bounds.group(2)) <= int(bounds.group(1)) + 10:
            values = range(int(bounds.group(1)), int(bounds.group(2)) + 1)
        else:
            values = (int(value) for value in re.findall(r"\d{1,3}", group))
        for value in values:
            if value > 0 and value not in numbers:
                numbers.append(value)
    return numbers
