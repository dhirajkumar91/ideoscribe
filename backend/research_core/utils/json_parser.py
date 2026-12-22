"""Strict JSON extraction for LLM responses, including common academic LaTeX."""

import json
import re
from typing import Any

from research_core.exceptions import AnalysisParsingError


def _candidate(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.I | re.S).strip()
    text = re.sub(r"^\s*```(?:json)?\s*", "", text, flags=re.I)
    text = re.sub(r"\s*```\s*$", "", text)
    start = next((i for i, char in enumerate(text) if char in "[{"), None)
    if start is None:
        raise AnalysisParsingError("Provider response did not contain a JSON object or array")
    opening = text[start]
    closing = "}" if opening == "{" else "]"
    depth = 0
    quoted = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
            continue
        if char == '"':
            quoted = True
        elif char == opening:
            depth += 1
        elif char == closing:
            depth -= 1
            if depth == 0:
                return text[start:index + 1]
    raise AnalysisParsingError("Provider response contained incomplete JSON")


def parse_json_response(response_text: str) -> Any:
    if not isinstance(response_text, str) or not response_text.strip():
        raise AnalysisParsingError("Provider returned an empty response")
    candidate = _candidate(response_text.strip())
    try:
        return json.loads(candidate)
    except json.JSONDecodeError as original:
        # JSON forbids unescaped LaTeX sequences such as \alpha. Preserve valid
        # JSON escapes while doubling only invalid backslash escapes.
        repaired = re.sub(r'\\(?!["\\/bfnrtu])', r"\\\\", candidate)
        try:
            return json.loads(repaired)
        except json.JSONDecodeError as exc:
            raise AnalysisParsingError(f"Provider response contained invalid JSON at character {original.pos}") from exc
