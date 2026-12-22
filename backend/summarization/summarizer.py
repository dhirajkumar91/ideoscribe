"""Query-aligned document and evidence summarization (full-document scope).

Produces a research-paper-ready summary (executive synthesis, key findings,
research gaps, actionable directions) grounded in the **full stored content**
of each matched document -- all chunks/sections and tables -- ranked by
relevance to the user's query and trimmed to a safe token budget.

Architecture: two-stage synthesis.
  Stage 1 (map): extract per-document evidence from full stored chunks and
  tables, always retaining overview/early sections (abstract, introduction,
  background) alongside query-relevant content, and skipping reference /
  bibliography / noisy header sections when space is tight.
  Stage 2 (reduce): synthesize the per-document evidence into the four
  SearchSummary sections, either via the LLM or a smart deterministic
  extractive fallback.

Generation uses Gemini with retries, rate pacing, and a hard per-request
timeout. When the model is unconfigured, errors, or times out, the module
falls back to ``status: "extractive"`` -- never ``"unavailable"`` when
``total_results > 0`` unless summarization is explicitly disabled in config.
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google import genai

import chat_backup
from key_pool import KeyPool, collect_keys, env_keys, MASK
from summarization import research_brief
from usage_tracking import record_gemini, record_groq

from database.search_repository import (
    get_document_chunks,
    get_document_tables,
)


# --------------------------------------------------
# 1. CONFIGURATION
# --------------------------------------------------

PROJECT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_DIR / ".env", override=True)

# Every GEMINI_API_KEY* / GROQ_API_KEY* in .env joins its pool (see key_pool.env_keys).
GEMINI_API_KEYS = env_keys("GEMINI_API_KEY")
API_KEY = (GEMINI_API_KEYS[0] if GEMINI_API_KEYS else None)
GEMINI_KEY_POOL = KeyPool(GEMINI_API_KEYS)
MODEL_NAME = os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
FALLBACK_MODEL = os.getenv("GEMINI_FALLBACK_MODEL", "").strip()
if FALLBACK_MODEL == MODEL_NAME:
    FALLBACK_MODEL = ""

# Groq configuration (primary provider)
GROQ_API_KEYS = env_keys("GROQ_API_KEY")
GROQ_API_KEY = (GROQ_API_KEYS[0] if GROQ_API_KEYS else None)
GROQ_KEY_POOL = KeyPool(GROQ_API_KEYS)
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
GROQ_FAST_MODEL = os.getenv("GROQ_FAST_MODEL", "openai/gpt-oss-20b")
GROQ_TIMEOUT_SECONDS = float(os.getenv("GROQ_TIMEOUT_SECONDS", "25"))

SUMMARIZATION_ENABLED = os.getenv("SUMMARIZATION_ENABLED", "true").strip().lower() not in (
    "0", "false", "no", "off", "disabled",
)

try:
    MAX_RETRIES = max(1, int(os.getenv("GEMINI_MAX_RETRIES", "3")))
except ValueError:
    MAX_RETRIES = 3

try:
    GENERATION_TIMEOUT_SECONDS = float(
        os.getenv("SUMMARY_GENERATION_TIMEOUT", "60")
    )
except ValueError:
    GENERATION_TIMEOUT_SECONDS = 60.0

MIN_SECONDS_BETWEEN_GENERATIONS = max(
    1.0, float(os.getenv("GEMINI_MIN_REQUEST_INTERVAL", "6"))
)

RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}

RATE_LIMITER_LOCK = threading.Lock()
LAST_GENERATION_START = 0.0

STATUS_GENERATED = "generated"
STATUS_EXTRACTIVE = "extractive"
STATUS_NO_RESULTS = "no_results"
STATUS_UNAVAILABLE = "unavailable"

# Token/size budgets for the model context.
MAX_TOTAL_CONTEXT_CHARS = 16000
MAX_CHARS_PER_DOCUMENT = 5500
MAX_CHUNKS_PER_DOCUMENT = 10
MAX_TABLES_PER_DOCUMENT = 4
MAX_TABLE_ROWS_IN_CONTEXT = 8
MAX_CITATIONS = 15
MAX_QUOTE_SNIPPET_CHARS = 220

SUMMARY_KEYS = (
    "executive_synthesis",
    "key_findings_methods_quantitative_highlights",
    "research_gaps_limitations",
    "actionable_research_directions",
    "citations",
)

# Sections whose headings suggest they carry the core research story and
# should always be retained when space permits.
CORE_SECTION_HINTS = (
    "abstract", "introduction", "background", "objective", "objectives",
    "scope", "methods", "methodology", "materials and methods",
    "material and methods", "study design", "design", "setting",
    "participants", "cohort", "results", "findings", "discussion",
    "conclusion", "conclusions", "limitations",
)

# Sections to deprioritize / skip when the context budget is tight.
SKIP_SECTION_HINTS = (
    "reference", "references", "bibliography", "works cited",
    "appendix", "appendices", "supplementary", "supplement",
    "acknowledgment", "acknowledgement", "acknowledgments",
    "conflict of interest", "funding", "author contribution",
    "author contributions",
)

# Terms that signal a gap/limitation when scanning text.
GAP_SIGNAL_TERMS = (
    "limitation", "limitations", "constraint", "constraints", "caveat",
    "caveats", "shortcoming", "shortcomings", "drawback", "drawbacks",
    "uncontrolled", "unadjusted", "confounding", "bias", "retrospective",
    "cross-sectional", "small sample", "single", "generaliz", "causal",
    "control", "baseline", "placebo", "randomized", "longitudinal",
)


# --------------------------------------------------
# 2. GEMINI CLIENT AND RETRY HELPERS
# --------------------------------------------------


def _create_client(api_key=None):
    if API_KEY is None and api_key is None and not GEMINI_API_KEYS:
        return None
    key = api_key or (GEMINI_KEY_POOL.next() if GEMINI_KEY_POOL else None)
    if not key:
        return None
    return genai.Client(api_key=key)


def _get_error_status_code(error):
    """Best-effort extraction of an HTTP status code from SDK errors."""
    for attribute in ("status_code", "code"):
        value = getattr(error, attribute, None)
        try:
            if value is not None:
                return int(value)
        except (TypeError, ValueError):
            pass
    match = re.search(r"\b(408|429|500|502|503|504)\b", str(error))
    return int(match.group(1)) if match else None


def _error_text(error):
    return str(error).lower()


def _is_daily_quota_exhausted(error):
    message = _error_text(error)
    return (
        "requests per day limit exceeded" in message
        or "perdayperproject" in message
        or "generate_content_free_tier_requests_per_day" in message
        or "daily quota" in message
    )


def _is_retryable_error(error):
    status_code = _get_error_status_code(error)
    if status_code is not None:
        return status_code in RETRYABLE_STATUS_CODES
    return isinstance(error, (TimeoutError, ConnectionError, OSError))


def _retry_delay_from_error(error):
    message = str(error)
    match = re.search(r"retryDelay['\"]?\s*:\s*['\"](\d+(?:\.\d+)?)s", message)
    if match:
        return min(max(float(match.group(1)), 1.0), 120.0)
    match = re.search(r"retry in\s+(\d+(?:\.\d+)?)s", message, re.IGNORECASE)
    if match:
        return min(max(float(match.group(1)), 1.0), 120.0)
    return None


def _wait_for_generation_slot():
    """Thread-safe global pacing for every generate_content request."""
    global LAST_GENERATION_START
    with RATE_LIMITER_LOCK:
        now = time.monotonic()
        wait = MIN_SECONDS_BETWEEN_GENERATIONS - (now - LAST_GENERATION_START)
        if wait > 0:
            time.sleep(wait)
        LAST_GENERATION_START = time.monotonic()


def _call_with_retry(operation, description, rate_limit=False):
    """Retry transient failures; never retry daily quota exhaustion."""
    last_error = None
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            if rate_limit:
                _wait_for_generation_slot()
            return operation()
        except Exception as error:
            last_error = error
            if _is_daily_quota_exhausted(error):
                raise
            if not _is_retryable_error(error) or attempt == MAX_RETRIES:
                raise
            delay = _retry_delay_from_error(error)
            if delay is None:
                delay = min(2 ** attempt, 30)
            time.sleep(delay)
    raise last_error


def _generate_with_model_fallback(client, contents, description):
    """Try primary, then configured fallback model under a hard timeout."""
    models_to_try = [MODEL_NAME]
    if FALLBACK_MODEL:
        models_to_try.append(FALLBACK_MODEL)

    last_error = None
    for selected_model in models_to_try:
        try:
            response = _call_with_retry(
                lambda: _run_with_timeout(client, selected_model, contents),
                f"{description} using {selected_model}",
                rate_limit=True,
            )
            if not response.text:
                raise ValueError(
                    f"Gemini returned an empty response using {selected_model}"
                )
            return response, selected_model
        except FuturesTimeoutError as error:
            last_error = error
            print(f"[MODEL TIMEOUT] {selected_model}: {error}")
        except Exception as error:
            last_error = error
            print(f"[MODEL FAILED] {selected_model}: {type(error).__name__}: {error}")
    raise last_error


def _run_with_timeout(client, model, contents):
    """Run one generate_content call with a hard wall-clock timeout."""

    def operation():
        return client.models.generate_content(
            model=model,
            contents=contents,
            config={"response_mime_type": "application/json"},
        )

    with ThreadPoolExecutor(max_workers=1) as executor:
        future = executor.submit(operation)
        response = future.result(timeout=GENERATION_TIMEOUT_SECONDS)

    record_gemini(response, model, step="summary")
    return response


def _generate_with_groq(prompt, max_tokens=4096, reasoning_effort=None):
    import httpx

    if not GROQ_KEY_POOL:
        raise ValueError("GROQ_API_KEY is not configured")

    url = "https://api.groq.com/openai/v1/chat/completions"

    models_to_try = [GROQ_MODEL]
    if GROQ_FAST_MODEL and GROQ_FAST_MODEL != GROQ_MODEL:
        models_to_try.append(GROQ_FAST_MODEL)

    last_error = None
    for _ in range(len(GROQ_KEY_POOL)):
        key = GROQ_KEY_POOL.next()
        if not key:
            break
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }
        for model in models_to_try:
            try:
                payload = {
                    "model": model,
                    "messages": [
                        {"role": "system", "content": "You are a meticulous academic research analyst. Return only valid JSON."},
                        {"role": "user", "content": prompt},
                    ],
                    "response_format": {"type": "json_object"},
                    "temperature": 0.2,
                    "max_tokens": max_tokens,
                }
                if reasoning_effort and model.startswith("openai/gpt-oss"):
                    # gpt-oss spends output tokens on reasoning; keep that
                    # short so a long JSON answer is not cut off.
                    payload["reasoning_effort"] = reasoning_effort
                with httpx.Client(timeout=GROQ_TIMEOUT_SECONDS) as client:
                    response = client.post(url, headers=headers, json=payload)
                    response.raise_for_status()
                    data = response.json()
                record_groq(data, model, step="summary")
                content = data["choices"][0]["message"]["content"]
                parsed = parse_json_response(content)
                if not isinstance(parsed, dict):
                    raise ValueError("Groq response is not a JSON object")
                return parsed, model
            except Exception as error:
                last_error = error
                print(f"[GROQ FAILED] {MASK(key)} {model}: {type(error).__name__}")
                GROQ_KEY_POOL.mark_failed(key, error)
                if _get_error_status_code(error) == 413:
                    raise
                # try next key/model
    raise last_error


def parse_json_response(response_text):
    """Parse Gemini JSON and safely repair invalid backslash escapes."""
    text = response_text.strip()

    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)

    try:
        return json.loads(text)
    except json.JSONDecodeError as original_error:
        repaired_text = re.sub(r'\\(?!["\\/bfnrtu])', r'\\\\', text)
        try:
            return json.loads(repaired_text)
        except json.JSONDecodeError:
            raise original_error


# --------------------------------------------------
# NOISE CLEANING
# --------------------------------------------------

_NOISE_PATTERNS = [
    # Running journal headers/footers
    re.compile(r"(?i)(ISSN|Vol\.?\s*\d|Issue\s*\d|Received on|Accepted on|DOI\s*:|pp\.?\s*\d|©\s*\d{4})"),
    # Horizontal divider lines
    re.compile(r"^[-_=]{3,}$", re.MULTILINE),
    # Chart axis tick sequences (e.g., "2,000 4,000 6,000 8,000")
    re.compile(r"(?:\d[\d,]*\s+){3,}\d[\d,]*"),
    # Isolated single-line numbers that look like axis labels
    re.compile(r"^\s*\d[\d,]*\s*$", re.MULTILINE),
]

_NOISE_LINE_PATTERNS = [
    re.compile(r"(?i)^(ISSN|Vol\.|Issue|Received|Accepted|Available online|DOI|pp\.|©|Page\s*\d|Figure\s*\d|Table\s*\d\s*$)"),
    re.compile(r"(?i)(CC[- ]?BY|Creative Commons|International license|All rights reserved|license)"),
    re.compile(r"\[\d+\.?$"),
    re.compile(r"arXiv:\d{4}\.\d{5}(v\d+)?"),
    re.compile(r"(?i)^keywords\s*:"),
]


def _clean_noise(text):
    """Strip PDF artifacts: journal headers/footers, dividers, chart axis ticks."""
    if not text:
        return ""
    lines = text.split("\n")
    cleaned_lines = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            cleaned_lines.append(line)
            continue
        # Skip lines that are pure noise
        skip = False
        for pattern in _NOISE_LINE_PATTERNS:
            if pattern.search(stripped):
                skip = True
                break
        if skip:
            continue
        # Skip lines that are horizontal dividers
        if re.match(r"^[-_=]{3,}$", stripped):
            continue
        # Skip lines that are axis tick sequences
        if re.match(r"^(?:\d[\d,]*\s+){2,}\d[\d,]*\s*$", stripped):
            continue
        cleaned_lines.append(line)

    result = "\n".join(cleaned_lines)
    # Apply regex-based noise removal
    for pattern in _NOISE_PATTERNS:
        result = pattern.sub("", result)

    # Clean up excessive whitespace
    result = re.sub(r"\n{3,}", "\n\n", result)
    result = re.sub(r" {2,}", " ", result)
    return result.strip()


def _is_noisy_sentence(sentence):
    """Check if a sentence is noise (axis ticks, dates, fragments)."""
    stripped = sentence.strip()
    if len(stripped) < 15:
        return True
    # Check for axis tick patterns
    if re.match(r"^(?:\d[\d,]*\s+){2,}\d[\d,]*\s*\.?$", stripped):
        return True
    # Check for submission/publication/license lines
    if re.search(r"(?i)(received on|accepted on|received:|accepted:|available online|cc[- ]?by|creative commons|international license|all rights reserved|it is made available under)", stripped):
        return True
    # Check for journal metadata
    if re.search(r"(?i)(ISSN|Vol\.|Issue\s*\d|DOI\s*:|©)", stripped):
        return True
    # arXiv stamp lines
    if re.search(r"arXiv:\d{4}\.\d{5}(v\d+)?", stripped):
        return True
    # Keyword / all-caps title banner lines
    if re.search(r"(?i)^keywords\s*:", stripped):
        return True
    if stripped.isupper() and len(stripped) > 25 and not stripped.endswith("."):
        return True
    # Author affiliation / postal address blocks
    if re.search(r"(?i)(faculty of|institute of|university of|department of|sanderring|gasse)", stripped):
        return True
    if re.search(r"\b\d{5}\b", stripped) and re.search(r"(?i)(germany|usa|uk|italy|spain|france|china|india|australia|canada|austria|switzerland)", stripped):
        return True
    # Truncated reference brackets
    if re.search(r"\[\d+\.?$", stripped):
        return True
    # Check for divider-only content
    if re.match(r"^[-_=]+$", stripped):
        return True
    return False


# --------------------------------------------------
# QUERY ALIGNMENT & STUDY PROFILE
# --------------------------------------------------

_REGION_TERMS = {
    "india", "rawalpindi", "pakistan", "china", "usa", "uk", "brazil",
    "italy", "spain", "germany", "france", "nepal", "bangladesh",
    "sri lanka", "iran", "turkey", "russia", "japan", "south korea",
    "australia", "canada", "mexico", "africa", "europe", "asia",
}


def _assess_query_alignment(query, document, chunks, tables):
    """Assess how directly a document matches the user's query constraints."""
    query_lower = query.lower()
    doc_text = (document.get("title") or "") + " " + (document.get("abstract") or "")
    for c in chunks:
        doc_text += " " + (c.get("content") or "")
    for t in tables:
        doc_text += " " + (t.get("table_text") or "")
    doc_text_lower = doc_text.lower()

    query_regions = {r for r in _REGION_TERMS if r in query_lower}
    doc_regions = {r for r in _REGION_TERMS if r in doc_text_lower}

    relevance_level = "partial"
    scope_note = ""

    if query_regions and doc_regions:
        if query_regions & doc_regions:
            relevance_level = "direct"
            matched = sorted(query_regions & doc_regions)
            scope_note = (
                f"Directly addresses the query with {', '.join(matched)}-focused content"
            )
        else:
            relevance_level = "tangential"
            query_r = sorted(query_regions)
            doc_r = sorted(doc_regions)
            scope_note = (
                f"Tangential to {', '.join(query_r)}: study from "
                f"{', '.join(doc_r)} region"
            )
    elif query_regions and not doc_regions:
        relevance_level = "partial"
        scope_note = "Geographic scope not clearly stated in the retrieved evidence"
    else:
        relevance_level = "direct"
        scope_note = "Addresses the query topic directly"

    years = set()
    for c in chunks:
        m = re.search(r"(19|20)\d{2}", (c.get("content") or ""))
        if m:
            years.add(m.group(0))
    for t in tables:
        m = re.search(r"(19|20)\d{2}", (t.get("table_text") or ""))
        if m:
            years.add(m.group(0))
    if years:
        scope_note += f" (timeframe: {min(years)}-{max(years)})"

    return {"relevance_level": relevance_level, "scope_note": scope_note}


def _extract_study_profile(document, chunks, tables):
    """Extract compact structured metadata from a paper."""
    doc_text = (document.get("title") or "") + " " + (document.get("abstract") or "")
    for c in chunks:
        doc_text += " " + (c.get("content") or "")
    doc_text_lower = doc_text.lower()

    methodology = None
    method_terms = ["ratio analysis", "cross-sectional", "cohort", "case-control",
                    "randomized", "retrospective", "prospective", "survey",
                    "systematic review", "meta-analysis", "qualitative",
                    "quantitative", "mixed method", "longitudinal", "case series",
                    "observational", "experimental"]
    for term in method_terms:
        if term in doc_text_lower:
            methodology = term.title()
            break

    sample = None
    sample_match = re.search(r"n\s*=\s*(\d[\d,]*)", doc_text)
    if sample_match:
        sample = f"n={sample_match.group(1)}"
    else:
        for t in tables:
            for row in (t.get("table_data") or []):
                for cell in row:
                    m = re.search(r"n\s*=\s*(\d[\d,]*)", str(cell))
                    if m:
                        sample = f"n={m.group(1)}"
                        break
                if sample:
                    break

    region = None
    for r in _REGION_TERMS:
        if r in doc_text_lower:
            region = r.title()
            break
    timeframe = None
    years = re.findall(r"\b(?:19|20)\d{2}\b", doc_text)
    if years:
        timeframe = f"{min(years)}-{max(years)}"

    region_and_timeframe = None
    if region and timeframe:
        region_and_timeframe = f"{region}, {timeframe}"
    elif region:
        region_and_timeframe = region
    elif timeframe:
        region_and_timeframe = timeframe

    return {
        "methodology": methodology,
        "sample_or_dataset": sample,
        "region_and_timeframe": region_and_timeframe,
    }


def _query_terms(query):
    """Return unique meaningful alphabetic query terms, lowercased."""
    normalized = re.sub(r"[-_/]+", " ", query.strip())
    raw_terms = re.findall(r"[A-Za-z0-9]+", normalized.lower())
    stop = {
        "a", "across", "among", "an", "and", "are", "as", "at", "be", "been",
        "being", "between", "but", "by", "during", "for", "from", "had", "has",
        "have", "he", "her", "hers", "him", "his", "how", "i", "if", "in",
        "into", "is", "it", "its", "me", "my", "of", "on", "or", "our", "ours",
        "per", "she", "so", "than", "that", "the", "their", "theirs", "them",
        "then", "there", "these", "they", "this", "those", "to", "too",
        "toward", "towards", "us", "via", "was", "we", "were", "what", "when",
        "where", "which", "who", "why", "will", "with", "within", "without",
        "you", "your",
    }
    generic = {
        "analysis", "application", "applications", "approach", "approaches",
        "based", "data", "effect", "effects", "evaluation", "factor", "factors",
        "finding", "findings", "impact", "impacts", "influence", "influencing",
        "method", "methodology", "methods", "model", "models", "overview",
        "paper", "papers", "research", "result", "results", "review", "role",
        "study", "studies", "survey", "system", "systems", "using",
    }
    terms = []
    seen = set()
    for term in raw_terms:
        if term in stop or term in seen:
            continue
        seen.add(term)
        if len(term) >= 2 and any(ch.isalpha() for ch in term):
            terms.append(term)
    specific = [t for t in terms if t not in generic]
    return specific if specific else terms


def _text_tokens(text):
    return set(re.findall(r"[A-Za-z0-9]+", (text or "").lower()))


def _is_skip_section(section_title):
    """Return True if the section should be skipped when space is tight."""
    section = (section_title or "").strip().lower()
    if not section:
        return False
    for hint in SKIP_SECTION_HINTS:
        if hint in section:
            return True
    return False


def _is_core_section(section_title):
    """Return True if the section is an overview/early core section."""
    section = (section_title or "").strip().lower()
    if not section:
        return False
    for hint in CORE_SECTION_HINTS:
        if hint in section:
            return True
    return False


def _score_chunk_relevance(chunk, query_terms):
    """Score a chunk by query-term overlap; higher is more relevant."""
    if not query_terms:
        return 0.0
    text = (chunk.get("content") or "") + " " + (chunk.get("section_title") or "")
    tokens = _text_tokens(text)
    matches = sum(1 for t in query_terms if t in tokens)
    score = float(matches)
    section = (chunk.get("section_title") or "").lower()
    for t in query_terms:
        if t in section:
            score += 0.5
    score += 1.0 / (1.0 + 0.05 * chunk.get("chunk_index", 1))
    return score


def _score_table_relevance(table, query_terms):
    """Score a table by query-term overlap; higher is more relevant."""
    if not query_terms:
        return 0.0
    parts = []
    if table.get("table_title"):
        parts.append(table["table_title"])
    if table.get("section_title"):
        parts.append(table["section_title"])
    if table.get("table_text"):
        parts.append(table["table_text"])
    if table.get("column_headers"):
        parts.extend(str(h) for h in table["column_headers"])
    tokens = _text_tokens(" ".join(parts))
    matches = sum(1 for t in query_terms if t in tokens)
    score = float(matches)
    for t in query_terms:
        if t in (table.get("table_title") or "").lower():
            score += 0.5
    return score


# --------------------------------------------------
# 4. STAGE 1 -- PER-DOCUMENT EVIDENCE EXTRACTION (MAP)
# --------------------------------------------------


def _select_chunks_for_document(chunks, query_terms, max_chars, max_chunks):
    """Rank and trim chunks for one document within a char budget.

    Always retains overview/early sections (abstract, introduction,
    background) first, then fills remaining space with the most
    query-relevant chunks. Reference / bibliography / noisy header sections
    are deprioritized.
    """
    if not chunks:
        return []

    # Partition into core/overview, query-relevant, and skip sections.
    core_chunks = []
    relevant_chunks = []
    skip_chunks = []
    for chunk in chunks:
        section = chunk.get("section_title") or ""
        if _is_skip_section(section):
            skip_chunks.append(chunk)
        elif _is_core_section(section):
            core_chunks.append(chunk)
        else:
            relevant_chunks.append(chunk)

    # Score the non-core chunks by query relevance.
    relevant_chunks.sort(
        key=lambda c: (-_score_chunk_relevance(c, query_terms),
                       c.get("chunk_index", 1))
    )
    core_chunks.sort(key=lambda c: c.get("chunk_index", 1))

    selected = []
    used_chars = 0

    def try_add(chunk):
        nonlocal used_chars
        content = chunk.get("content") or ""
        if not content.strip():
            return False
        if used_chars + len(content) > max_chars and selected:
            return False
        selected.append(chunk)
        used_chars += len(content)
        return True

    # Always include core/overview chunks first.
    for chunk in core_chunks:
        if len(selected) >= max_chunks:
            break
        try_add(chunk)

    # Then fill with query-relevant chunks.
    for chunk in relevant_chunks:
        if len(selected) >= max_chunks:
            break
        try_add(chunk)

    # Skip sections are only added if there is still room.
    if len(selected) < max_chunks and used_chars < max_chars:
        skip_chunks.sort(key=lambda c: c.get("chunk_index", 1))
        for chunk in skip_chunks:
            if len(selected) >= max_chunks:
                break
            try_add(chunk)

    return selected


def _select_tables_for_document(tables, query_terms, max_tables):
    """Rank and trim tables for one document."""
    if not tables:
        return []
    scored = [
        (table, _score_table_relevance(table, query_terms))
        for table in tables
    ]
    scored.sort(key=lambda item: (-item[1], item[0].get("table_index", 1)))
    return [table for table, _score in scored[:max_tables]]


def load_full_document_evidence(document_ids, query):
    """Load full chunks and tables for each matched document from the DB.

    Returns a dict mapping document_id -> {
        "chunks": [ranked, trimmed chunks],
        "tables": [ranked tables],
        "total_chars": int,
    }

    Safely returns {} when repository calls fail (e.g. no DB session in
    unit tests) so summarization never crashes the search endpoint.
    """
    if not document_ids:
        return {}

    query_terms = _query_terms(query)

    try:
        chunks_by_doc = get_document_chunks(document_ids)
    except Exception as error:
        print(f"[EVIDENCE LOAD FAILED] chunks: {error}")
        chunks_by_doc = {}

    try:
        tables_by_doc = get_document_tables(document_ids)
    except Exception as error:
        print(f"[EVIDENCE LOAD FAILED] tables: {error}")
        tables_by_doc = {}

    evidence = {}
    for doc_id in document_ids:
        doc_id_str = str(doc_id)
        chunks = chunks_by_doc.get(doc_id_str, [])
        tables = tables_by_doc.get(doc_id_str, [])

        selected_chunks = _select_chunks_for_document(
            chunks, query_terms,
            max_chars=MAX_CHARS_PER_DOCUMENT,
            max_chunks=MAX_CHUNKS_PER_DOCUMENT,
        )
        selected_tables = _select_tables_for_document(
            tables, query_terms, max_tables=MAX_TABLES_PER_DOCUMENT
        )

        total_chars = sum(len(c.get("content") or "") for c in selected_chunks)
        total_chars += sum(
            len(t.get("table_text") or "") for t in selected_tables
        )

        evidence[doc_id_str] = {
            "chunks": selected_chunks,
            "tables": selected_tables,
            "total_chars": total_chars,
            # For the per-paper research brief: text from every section
            # (not just the opening ones), the outline, and figure captions.
            "brief_chunks": _select_brief_chunks(chunks, query_terms),
            "outline": _paper_outline(chunks),
            "figures": _figure_captions(doc_id_str) if len(document_ids) == 1 else [],
        }
    return evidence


BRIEF_MAX_CHARS = 12500
BRIEF_FIRST_PASS_CHARS = 900
MAX_OUTLINE_SECTIONS = 24
MAX_BRIEF_FIGURES = 8


def _paper_outline(chunks):
    """Section titles in reading order, without references/appendix noise."""
    outline, seen = [], set()
    for chunk in sorted(chunks, key=lambda c: c.get("chunk_index") or 0):
        title = re.sub(r"\s+", " ", chunk.get("section_title") or "").strip()
        key = title.lower()
        if not title or key in seen or _is_skip_section(title) or len(title) > 90:
            continue
        seen.add(key)
        outline.append(title)
        if len(outline) >= MAX_OUTLINE_SECTIONS:
            break
    return outline


def _select_brief_chunks(chunks, query_terms, max_chars=BRIEF_MAX_CHARS):
    """Evidence that covers the whole paper: the opening of every section
    first (shortened), then the rest of the budget goes to whole chunks,
    query-relevant ones first. Returned in reading order."""
    usable = [
        c for c in chunks
        if (c.get("content") or "").strip() and not _is_skip_section(c.get("section_title") or "")
    ]
    usable.sort(key=lambda c: c.get("chunk_index") or 0)

    openings, seen_sections = [], set()
    for chunk in usable:
        section = (chunk.get("section_title") or "").strip().lower()
        if section not in seen_sections:
            seen_sections.add(section)
            openings.append(chunk)
    # Every section gets a share, so long papers still reach the conclusion.
    share = max(300, min(BRIEF_FIRST_PASS_CHARS, int(max_chars * 0.65 / max(1, len(openings)))))

    chosen, used = {}, 0
    for chunk in openings:
        text = _trim_to_word_boundary(chunk["content"].strip(), share)
        if used + len(text) > max_chars:
            continue
        chosen[id(chunk)] = (chunk, text)
        used += len(text)

    ranked = sorted(
        usable,
        key=lambda c: (-_score_chunk_relevance(c, query_terms), c.get("chunk_index") or 0),
    )
    for chunk in ranked:
        full = chunk["content"].strip()
        previous = chosen.get(id(chunk))
        extra = len(full) - (len(previous[1]) if previous else 0)
        if extra <= 0 or used + extra > max_chars:
            continue
        chosen[id(chunk)] = (chunk, full)
        used += extra

    ordered = sorted(chosen.values(), key=lambda pair: pair[0].get("chunk_index") or 0)
    return [{**chunk, "content": text} for chunk, text in ordered]


def _figure_captions(document_id):
    try:
        from uuid import UUID

        UUID(str(document_id))
    except ValueError:
        return []
    try:
        from database.figure_repository import list_document_figures

        figures = list_document_figures(document_id)
    except Exception as error:  # noqa: BLE001 - figures are optional context
        print(f"[EVIDENCE LOAD FAILED] figures: {type(error).__name__}")
        return []
    out = []
    for figure in figures:
        caption = re.sub(r"\s+", " ", figure.get("caption") or "").strip()
        if not caption:
            continue
        out.append({
            "number": figure.get("figure_number"),
            "page": figure.get("page_number"),
            "caption": caption[:300],
        })
        if len(out) >= MAX_BRIEF_FIGURES:
            break
    return out


def extract_per_document_evidence(document, chunk_table_evidence, query=""):
    """Extract structured per-document evidence (map stage output).

    ``chunk_table_evidence`` is the per-document dict {"chunks": [...],
    "tables": [...]} already extracted from ``document_evidence[doc_id]``.

    Returns a dict with:
      document_id, title, authors, published_date, source_name, pdf_url,
      source_url, overview (early-section text), findings (query-relevant
      text), tables (serialized table previews), numbers (quantitative
      values found), gap_signals (limitation-related text), sections.
    """
    doc_id = str(document.get("document_id", ""))
    title = document.get("title") or "Untitled document"
    chunks = chunk_table_evidence.get("chunks", [])
    tables = chunk_table_evidence.get("tables", [])

    overview_parts = []
    findings_parts = []
    gap_parts = []
    all_numbers = []
    sections_seen = set()

    for chunk in chunks:
        section = chunk.get("section_title") or "unspecified section"
        sections_seen.add(section)
        text = chunk.get("content") or ""
        if not text.strip():
            continue
        is_core = _is_core_section(section)
        numbers = re.findall(
            r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?",
            text,
        )
        all_numbers.extend(numbers)

        if any(term in text.lower() for term in GAP_SIGNAL_TERMS):
            gap_parts.append(text)

        if is_core:
            overview_parts.append(f"[{section}] {text}")
        else:
            findings_parts.append(f"[{section}] {text}")

    table_previews = []
    for table in tables:
        table_id = str(table.get("table_id", ""))
        ttitle = (
            table.get("table_title")
            or table.get("title")
            or f"Table {table.get('table_index', '?')}"
        )
        headers = table.get("column_headers") or []
        rows = table.get("table_data") or []
        page_start = table.get("page_start")
        page_end = table.get("page_end")

        def _clean_cell(v):
            if v is None:
                return ""
            t = str(v).strip()
            t = t.replace("......", "").replace("....", "").replace("..", "")
            return t.strip()

        # Serialize full rows (bounded) so figures stay intact.
        rows_text = []
        for row in rows[:MAX_TABLE_ROWS_IN_CONTEXT]:
            if not isinstance(row, (list, tuple)):
                row = [row]
            cleaned = [_clean_cell(c) for c in row]
            if all(c == "" or c is None for c in cleaned):
                continue
            if all(re.fullmatch(r"[.\s]*", c or "") for c in cleaned):
                continue
            cells = []
            for idx, cell in enumerate(cleaned):
                header = headers[idx] if idx < len(headers) else f"Column {idx + 1}"
                cells.append(f"{header}: {cell if cell != '' else '—'}")
            rows_text.append("; ".join(cells))

        table_previews.append({
            "table_id": table_id,
            "table_title": ttitle,
            "page_start": page_start,
            "page_end": page_end,
            "headers": headers,
            "row_count": len(rows),
            "rows_preview": rows_text,
            "table_text": table.get("table_text") or "",
        })

    # Clean and deduplicate authors
    raw_authors = document.get("authors") or []
    cleaned_authors = []
    seen_authors = set()
    for a in raw_authors:
        if not isinstance(a, str):
            continue
        a = a.strip().strip(",").strip()
        if not a or a == ",":
            continue
        if a in seen_authors:
            continue
        seen_authors.add(a)
        cleaned_authors.append(a)
    authors = cleaned_authors

    query_alignment = _assess_query_alignment(query, document, chunks, tables)
    study_profile = _extract_study_profile(document, chunks, tables)

    # Paper text in reading order with section and page, for the research
    # brief (search/research_brief.py), plus the pages it may cite.
    passages = []
    pages = set()
    brief_chunks = chunk_table_evidence.get("brief_chunks") or chunks
    for chunk in sorted(brief_chunks, key=lambda c: c.get("chunk_index") or 0):
        text = _clean_noise(chunk.get("content") or "")
        if not text.strip():
            continue
        start, end = chunk.get("page_start"), chunk.get("page_end")
        if isinstance(start, int):
            pages.update(range(start, (end if isinstance(end, int) and end >= start else start) + 1))
        passages.append({
            "section": chunk.get("section_title"),
            "page": start if isinstance(start, int) else None,
            "text": text.strip(),
        })
    for table in tables:
        for key in ("page_start", "page_end"):
            if isinstance(table.get(key), int):
                pages.add(table[key])

    return {
        "document_id": doc_id,
        "title": title,
        "authors": authors,
        "published_date": document.get("published_date"),
        "source_name": document.get("source_name"),
        "pdf_url": document.get("pdf_url"),
        "source_url": document.get("source_url"),
        "overview": "\n".join(overview_parts),
        "findings": "\n".join(findings_parts),
        "gap_text": "\n".join(gap_parts),
        "numbers": all_numbers,
        "tables": table_previews,
        "sections": sorted(sections_seen),
        "chunk_count": len(chunks),
        "table_count": len(tables),
        "query_alignment": query_alignment,
        "study_profile": study_profile,
        "passages": passages,
        "pages": sorted(pages),
        "outline": chunk_table_evidence.get("outline") or [],
        "figures": chunk_table_evidence.get("figures") or [],
    }


# --------------------------------------------------
# 5. EVIDENCE CONTEXT BUILDING (for LLM prompt)
# --------------------------------------------------


def _passage_text(chunk):
    content = chunk.get("content")
    if isinstance(content, str) and content.strip():
        return _clean_noise(content).strip()
    return ""


def _format_table(table, max_rows=MAX_TABLE_ROWS_IN_CONTEXT):
    headers = table.get("column_headers") or []
    rows = table.get("table_data") or []
    lines = []
    if headers:
        lines.append("| " + " | ".join(str(h) for h in headers) + " |")
        lines.append("| " + " | ".join("---" for _ in headers) + " |")
    shown = 0
    for row in rows[:max_rows * 2]:
        if not isinstance(row, (list, tuple)):
            row = [row]
        cleaned = []
        for cell in row:
            if cell is None:
                cleaned.append("—")
            else:
                t = str(cell).strip().replace("......", "").replace("....", "").replace("..", "").strip()
                cleaned.append(t if t != "" else "—")
        if all(c == "—" or c == "" for c in cleaned):
            continue
        if all(re.fullmatch(r"[.\s—]*", c or "") for c in cleaned):
            continue
        lines.append("| " + " | ".join(cleaned) + " |")
        shown += 1
        if shown >= max_rows:
            break
    if len(rows) > max_rows:
        lines.append(f"| ... ({len(rows) - max_rows} more rows) |")
    return "\n".join(lines)


def build_evidence_context(results, tables, document_evidence):
    """Build a grounded evidence block from full-document content.

    Returns (context_string, sources) where sources maps reference ids to the
    original evidence objects used for citation validation.
    """
    sources = {
        "documents": {},
        "chunks": {},
        "tables": {},
    }
    blocks = []

    ordered_results = sorted(
        results,
        key=lambda doc: doc.get("document_relevance_score")
        or doc.get("reranker_score")
        or doc.get("hybrid_score")
        or doc.get("relevance_score")
        or doc.get("similarity_score")
        or 0.0,
        reverse=True,
    )

    used_context_chars = 0

    for index, document in enumerate(ordered_results, start=1):
        doc_id = str(document.get("document_id", ""))
        title = document.get("title") or "Untitled document"
        score = document.get("relevance_score") or document.get(
            "similarity_score"
        )
        sources["documents"][doc_id] = document

        header = (
            f"DOCUMENT {index}: {doc_id} - \"{title}\""
            + (f" (relevance_score={score})" if score is not None else "")
        )
        blocks.append(header)
        used_context_chars += len(header) + 1

        evidence = document_evidence.get(doc_id, {})
        chunks = evidence.get("chunks", [])
        doc_tables = evidence.get("tables", [])

        # Group chunks by section for a readable, document-wide narrative.
        by_section = defaultdict(list)
        for chunk in chunks:
            section = chunk.get("section_title") or "unspecified section"
            by_section[section].append(chunk)

        for section_name in sorted(by_section, key=lambda s: s.lower()):
            if used_context_chars >= MAX_TOTAL_CONTEXT_CHARS:
                break
            section_chunks = by_section[section_name]
            blocks.append(f"  SECTION: {section_name}")
            used_context_chars += len(section_name) + 12
            for chunk in section_chunks:
                if used_context_chars >= MAX_TOTAL_CONTEXT_CHARS:
                    break
                text = _passage_text(chunk)
                if not text:
                    continue
                chunk_id = str(chunk.get("chunk_id", ""))
                page = chunk.get("page_start")
                page_label = f", page {page}" if page is not None else ""
                entry = (
                    f"  CHUNK {chunk_id} (section: {section_name}"
                    f"{page_label}): {text}"
                )
                if len(entry) > 900:
                    entry = _trim_to_word_boundary(entry, 900) + "…"
                blocks.append(entry)
                used_context_chars += len(entry) + 1
                sources["chunks"][chunk_id] = {
                    "document_id": doc_id,
                    "chunk": chunk,
                }

        for table in doc_tables:
            if used_context_chars >= MAX_TOTAL_CONTEXT_CHARS:
                break
            table_id = str(table.get("table_id", ""))
            ttitle = (
                table.get("table_title")
                or table.get("title")
                or f"Table {table.get('table_index', '?')}"
            )
            page = table.get("page_start")
            page_label = f", page {page}" if page is not None else ""
            entry = (
                f"  TABLE {table_id} - \"{ttitle}\" (document {doc_id}"
                f"{page_label}):\n{_format_table(table)}"
            )
            if len(entry) > 1200:
                entry = _trim_to_word_boundary(entry, 1200) + "…"
            blocks.append(entry)
            used_context_chars += len(entry) + 1
            sources["tables"][table_id] = table

    # Top-level relevant tables returned at response root (may span docs).
    for table in tables:
        table_id = str(table.get("table_id", ""))
        if table_id in sources["tables"]:
            continue
        if used_context_chars >= MAX_TOTAL_CONTEXT_CHARS:
            break
        doc_id = str(table.get("document_id", ""))
        ttitle = (
            table.get("table_title")
            or table.get("title")
            or f"Table {table.get('table_index', '?')}"
        )
        page = table.get("page_start")
        page_label = f", page {page}" if page is not None else ""
        entry = (
            f"  TABLE {table_id} - \"{ttitle}\" (document {doc_id}"
            f"{page_label}):\n{_format_table(table)}"
        )
        if len(entry) > 1200:
            entry = _trim_to_word_boundary(entry, 1200) + "…"
        blocks.append(entry)
        used_context_chars += len(entry) + 1
        sources["tables"][table_id] = table

    return "\n".join(blocks), sources


def _trim_to_word_boundary(text, max_chars):
    """Trim text to max_chars without cutting a word mid-way."""
    if len(text) <= max_chars:
        return text
    cut = text.rfind(" ", 0, max_chars)
    if cut <= 0:
        return text[:max_chars]
    return text[:cut]


def _clean_quote_snippet(text, max_chars=MAX_QUOTE_SNIPPET_CHARS):
    """Return a snippet snapped to word/sentence boundaries, no mid-word cut."""
    if not text:
        return ""
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= max_chars:
        return text
    sentence_end = -1
    for m in re.finditer(r"[.!?]\s+", text[:max_chars]):
        sentence_end = m.end()
    if sentence_end > 0:
        return text[:sentence_end].strip()
    cut = text.rfind(" ", 0, max_chars)
    if cut <= 0:
        return text[:max_chars]
    return text[:cut].strip()


# --------------------------------------------------
# 6. STAGE 2 -- REDUCE: GENERATIVE SYNTHESIS
# --------------------------------------------------


def _build_prompt(query, per_document_evidence_list):
    """Build the synthesis prompt from per-document evidence (reduce stage)."""
    sections = []
    for idx, ev in enumerate(per_document_evidence_list, start=1):
        parts = [
            f"DOCUMENT {idx}: {ev['document_id']} - \"{ev['title']}\"",
        ]
        if ev.get("published_date"):
            parts.append(f"  Published: {ev['published_date']}")
        if ev.get("source_name"):
            parts.append(f"  Source: {ev['source_name']}")
        if ev.get("overview"):
            parts.append(f"  OVERVIEW ({ev['document_id']}):\n{ev['overview'][:1500]}")
        if ev.get("findings"):
            parts.append(f"  FINDINGS ({ev['document_id']}):\n{ev['findings'][:2000]}")
        for table in ev.get("tables", []):
            parts.append(
                f"  TABLE {table['table_id']} - \"{table['table_title']}\" "
                f"(document {ev['document_id']}, "
                f"page {table.get('page_start')}"
                + (f"-{table.get('page_end')}" if table.get('page_end') else "")
                + f", {table['row_count']} rows):\n"
                + "\n".join(table["rows_preview"][:MAX_TABLE_ROWS_IN_CONTEXT])
            )
        if ev.get("gap_text"):
            parts.append(f"  STATED LIMITATIONS ({ev['document_id']}):\n{ev['gap_text'][:1000]}")
        sections.append("\n".join(parts))

    context = "\n\n".join(sections)

    return f"""
You are a meticulous academic research analyst. Write a comprehensive,
research-paper-grade summary using ONLY the per-document evidence below.
The evidence was extracted from the full stored chunks/sections and tables
of each matched document. Synthesize across documents and tables; do not
merely list them.

SEARCH QUERY: {query}

PER-DOCUMENT EVIDENCE:
{context}

Return valid JSON with exactly these keys:
- executive_synthesis: A direct, coherent answer/overview of how the
  retrieved papers address the query, citing document_id, chunk_id, and
  table_id. Synthesize findings across documents rather than repeating each.
- key_findings_methods_quantitative_highlights: Core methodologies, scope,
  cohorts/regions/timeframes, datasets, and exact figures/trends from
  relevant_passages and relevant_tables. Preserve full numbers (e.g.
  5,090,977) and weekly/state-level table trends rather than fragmented
  digit tokens.
- research_gaps_limitations: Concrete, evidence-grounded limitations:
  narrow timeframes, missing control/baseline/causal modeling, reporting or
  spelling inconsistencies across tables/text, small or single-site samples,
  unaddressed policy questions. Do not use generic boilerplate such as
  "Gaps below are structural observations".
- actionable_research_directions: Specific hypotheses, comparative analyses,
  or follow-up paper angles a researcher can build on, grounded in the
  retrieved evidence.
- citations: array of objects {{"document_id": "...", "chunk_id": "...",
  "table_id": "...", "section_title": "...", "page_number": <int or null>,
  "quote_snippet": "..."}} listing the evidence used to support the summary.

Grounding rules:
- Every number, percentage, cohort, region, timeframe, method, and finding
  must be traceable to the evidence above. Never invent statistics or papers.
- Reference citations in the text as [1], [2], ... matching the citations
  array order.
- Do not cite any document_id, chunk_id, or table_id that is not present in
  the evidence above.
- table_id may be null when the evidence is a passage; chunk_id may be null
  when the evidence is a table.
- quote_snippet must be a verbatim excerpt from the evidence, snapped to a
  word boundary, never cut mid-word.
- If the evidence does not support a section, write:
  "Not supported by the retrieved evidence."
"""


def _validate_citation(citation, sources):
    if not isinstance(citation, dict):
        return False
    document_id = citation.get("document_id")
    chunk_id = citation.get("chunk_id")
    table_id = citation.get("table_id")
    if document_id is None and chunk_id is None and table_id is None:
        return False
    if document_id is not None and document_id not in sources["documents"]:
        return False
    if chunk_id is not None and chunk_id not in sources["chunks"]:
        return False
    if table_id is not None and table_id not in sources["tables"]:
        return False
    return True


def _clean_model_output(data, sources):
    if not isinstance(data, dict):
        return None
    cleaned = {}
    for key in SUMMARY_KEYS:
        value = data.get(key)
        if key == "citations":
            valid_citations = []
            seen = set()
            if isinstance(value, list):
                for citation in value:
                    if not _validate_citation(citation, sources):
                        continue
                    key_tuple = (
                        citation.get("document_id"),
                        citation.get("chunk_id"),
                        citation.get("table_id"),
                    )
                    if key_tuple in seen:
                        continue
                    seen.add(key_tuple)
                    snippet = citation.get("quote_snippet") or ""
                    citation = dict(citation)
                    citation["quote_snippet"] = _clean_quote_snippet(snippet)
                    valid_citations.append(citation)
                    if len(valid_citations) >= MAX_CITATIONS:
                        break
            cleaned["citations"] = valid_citations
        else:
            val = str(value).strip() if value is not None else ""
            if not val or val.lower() in (
                "not supported by the retrieved evidence.",
                "not supported by the retrieved evidence",
            ):
                # Leave gaps/directions empty (the UI hides them) rather than
                # padding with stock text that is the same for every paper.
                if key in ("research_gaps_limitations", "actionable_research_directions"):
                    val = ""
                else:
                    val = "Not supported by the retrieved evidence."
            elif key == "executive_synthesis":
                val = research_brief.tidy_legacy_text(val)
            else:
                val = research_brief.tidy_legacy_text(val, as_points=True)
            cleaned[key] = val
    return cleaned


def _generate_summary(query, per_document_evidence, sources):
    """LLM generation stage. Returns (data, status) or (None, STATUS_UNAVAILABLE).

    Provider chain: Groq (primary) -> Gemini -> OpenAI (last backup)
    -> None (extractive).

    A single document gets the structured research-brief prompt
    (search/research_brief.py); several documents keep the synthesis prompt.
    """
    single = per_document_evidence[0] if len(per_document_evidence) == 1 else None
    if single is not None:
        # Instructions come first in this prompt and the evidence is already
        # bounded, so no blind truncation is needed.
        prompt = research_brief.build_brief_prompt(query, single)
    else:
        prompt = _build_prompt(query, per_document_evidence)
        # Bound prompt size to avoid 413 Payload Too Large.
        MAX_PROMPT_CHARS = 12000
        if len(prompt) > MAX_PROMPT_CHARS:
            prompt = prompt[:MAX_PROMPT_CHARS] + "\n...[truncated]..."

    def _clean(data):
        if single is not None and research_brief.looks_like_brief(data):
            brief = research_brief.clean_brief(data, single)
            if brief is None:
                return None
            return {**research_brief.brief_to_legacy(brief, single.get("document_id")), "brief": brief}
        return _clean_model_output(data, sources)

    # 1. Try Groq first (primary provider).
    if GROQ_API_KEY and GROQ_KEY_POOL:
        try:
            if single is not None:
                parsed, model_used = _generate_with_groq(prompt, max_tokens=3500, reasoning_effort="low")
            else:
                parsed, model_used = _generate_with_groq(prompt)
            cleaned = _clean(parsed)
            if cleaned is not None:
                return cleaned, STATUS_GENERATED, model_used
        except Exception as error:
            print(f"[GROQ SUMMARY FAILED] {type(error).__name__}: {error}")

    # 2. Fall back to Gemini (secondary provider).
    if GEMINI_KEY_POOL and API_KEY is not None:
        for _ in range(len(GEMINI_KEY_POOL)):
            client = _create_client()
            if client is None:
                break
            try:
                response, used_model = _generate_with_model_fallback(
                    client=client,
                    contents=[prompt],
                    description="Query-aligned full-document search-result summarization",
                )
                data = parse_json_response(response.text)
                cleaned = _clean(data)
                if cleaned is not None:
                    return cleaned, STATUS_GENERATED, used_model
            except Exception as error:
                print(f"[GEMINI SUMMARY FAILED] {type(error).__name__}")
                if _get_error_status_code(error) == 413:
                    break
                continue

    # 3. Last backup: OpenAI.
    if chat_backup.OPENAI.is_available():
        try:
            answer = chat_backup.OPENAI.generate(
                prompt, step="summary", json_output=True, max_tokens=4096
            )
            cleaned = _clean(parse_json_response(answer.text))
            if cleaned is not None:
                return cleaned, STATUS_GENERATED, answer.model
        except Exception as error:
            print(f"[OPENAI SUMMARY FAILED] {type(error).__name__}")

    return None, STATUS_UNAVAILABLE, None


# --------------------------------------------------
# 7. SMART EXTRACTIVE FALLBACK (REDUCE)
# --------------------------------------------------


_YEAR_TOKEN = re.compile(r"(19|20)\d{2}")
_CONTROL_WORDS = ("control", "baseline", "placebo", "control group")


def _first_sentence(text):
    text = re.sub(r"\s+", " ", text or "").strip()
    if not text:
        return ""
    match = re.match(r"^(.*?[.!?])\s+", text)
    return (match.group(1) if match else text[:400]).strip()



_YEAR_TOKEN = re.compile(r"\b(19|20)\d{2}\b")
_ARXIV_TOKEN = re.compile(r"arXiv:\d{4}\.\d{5}(v\d+)?", re.I)
_POSTAL_TOKEN = re.compile(r"\b\d{5}\b")

_METRIC_TERMS = (
    "%", "p <", "p =", "p<", "p=", "auc", "auroc", "auprc", "f1", "f-score",
    "accuracy", "rmse", "mse", "mae", "n =", "n=", "samples", "cohort",
    "participants", "subjects", "patients", "\u00b1", "fold", "mean",
    "std", "sd", "ci", "95%", "precision", "recall", "sensitivity",
    "specificity", "dice", "iou", "brier", "c-index", "hazard",
)


def _is_metric_sentence(sentence):
    """True if the sentence reports a genuine empirical/metric finding."""
    low = sentence.lower()
    return any(term in low for term in _METRIC_TERMS)


def _meaningful_numbers(sentence):
    """Extract numbers excluding bare years, arXiv IDs, postal codes, and citation indices."""
    cleaned = re.sub(r"\[\d+\]", " ", sentence)
    cleaned = re.sub(r"\[\d+\.\s*", " ", cleaned)
    cleaned = _ARXIV_TOKEN.sub(" ", cleaned)
    nums = re.findall(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?", cleaned)
    out = []
    for n in nums:
        if _YEAR_TOKEN.fullmatch(n):
            continue
        if _POSTAL_TOKEN.fullmatch(n):
            continue
        out.append(n)
    return out




def _clean_prose_sentence(sentence):
    """Strip surrounding index noise (e.g. "19 —", "1.") and trim whitespace."""
    sent = sentence.strip()
    if not sent:
        return ""
    sent = re.sub(r"^\s*\d+\s*[—–-]\s*", "", sent)
    sent = re.sub(r"^\s*\d+\s*\.\s+", "", sent)
    sent = re.sub(r"^\s*\d+\s+", "", sent)
    sent = re.sub(r"\.\s*\.+", ".", sent)
    sent = re.sub(r"\s+", " ", sent).strip()
    return sent


def _is_duplicate_sentence(sentence, seen):
    key = re.sub(r"\W+", "", sentence.lower())
    return key in seen or len(key) < 12


def _extractive_summary(query, results, tables, document_evidence):
    """Deterministic, evidence-only summary used when generation is unavailable.

    Two-stage: extract per-document evidence, then synthesize across documents
    into the four sections. No generic boilerplate.
    """
    query_terms = _query_terms(query)

    ordered_results = sorted(
        results,
        key=lambda doc: doc.get("document_relevance_score")
        or doc.get("reranker_score")
        or doc.get("hybrid_score")
        or doc.get("relevance_score")
        or doc.get("similarity_score")
        or 0.0,
        reverse=True,
    )

    # Stage 1: extract per-document evidence.
    per_doc_evidence = []
    for document in ordered_results:
        doc_id = str(document.get("document_id", ""))
        evidence = document_evidence.get(doc_id, {})
        per_doc_evidence.append(extract_per_document_evidence(document, evidence, query))

    citations = []
    citation_index = 0

    def add_citation(document_id=None, chunk_id=None, table_id=None, quote=""):
        nonlocal citation_index
        citation_index += 1
        citations.append({
            "document_id": document_id,
            "chunk_id": chunk_id,
            "table_id": table_id,
            "quote_snippet": _clean_quote_snippet(quote),
            "section_title": None,
            "page_number": None,
        })

        # --- Executive synthesis (Overview): title + year/source + 2-3 distinct
    # scope/objective/approach/findings sentences per document. ---
    def _doc_context(ev):
        parts = []
        date = ev.get("published_date") if isinstance(ev, dict) else None
        year = None
        if date:
            m = _YEAR_TOKEN.search(str(date))
            if m:
                year = m.group(0)
        if year:
            parts.append(year)
        source = ev.get("source_name") if isinstance(ev, dict) else None
        if source:
            parts.append(source)
        return " · ".join(parts)

    if len(ordered_results) == 1:
        ev = per_doc_evidence[0]
        ctx = _doc_context(ev)
        header = f"\"{ev['title']}\""
        if ctx:
            header += f" ({ctx})"
        header += f" addresses the query \"{query}\"."
        synthesis_parts = [header]
    else:
        synthesis_parts = [
            f"{len(ordered_results)} retrieved document(s) address the query "
            f"\"{query}\" based on their full stored sections and tables."
        ]

    seen_sents = set()
    for ev in per_doc_evidence[:5]:
        doc_id = ev["document_id"]
        title = ev["title"]
        ctx = _doc_context(ev)
        lead = f"\"{title}\""
        if ctx:
            lead += f" ({ctx})"
        gathered = []
        for section_text in (ev.get("overview") or "", ev.get("findings") or ""):
            if not section_text.strip():
                continue
            for raw in re.split(r"(?<=[.!?])\s+", section_text):
                sent = _clean_prose_sentence(raw)
                if not sent:
                    continue
                if _is_duplicate_sentence(sent, seen_sents):
                    continue
                seen_sents.add(sent)
                gathered.append(sent)
                if len(gathered) >= 3:
                    break
            if len(gathered) >= 3:
                break
        if gathered:
            synth = lead + ": " + " ".join(gathered)
            if not synth.endswith("."):
                synth += "."
            synthesis_parts.append(synth)
            add_citation(document_id=doc_id, quote=" ".join(gathered))
        else:
            synthesis_parts.append(f"{lead} was retrieved for this query.")

    # --- Key findings, methods & quantitative highlights ---
    findings_parts = []
    seen_findings = set()

    # Pull 2-3 substantive points per document from methods/results/tables.
    for ev in per_doc_evidence[:5]:
        doc_id = ev["document_id"]
        title = ev["title"]
        search_text = (ev.get("overview") or "") + "\n" + (ev.get("findings") or "")
        if not search_text.strip():
            continue
        sentences = re.split(r"(?<=[.!?])\s+", search_text)
        points = []
        for sentence in sentences:
            sentence = sentence.strip()
            if not sentence:
                continue
            if _is_noisy_sentence(sentence):
                continue
            clean = _clean_prose_sentence(sentence)
            if not clean or re.match(r"^\d+\s*[—–-]\s*$", clean):
                continue
            if _is_duplicate_sentence(clean, seen_findings):
                continue
            has_metric = bool(_meaningful_numbers(clean)) or any(
                t in clean.lower() for t in _METRIC_TERMS
            )
            if not has_metric:
                continue
            seen_findings.add(clean)
            points.append(clean)
            if len(points) >= 3:
                break
        for pt in points:
            findings_parts.append(f"\"{title}\" ({doc_id}): {pt}.")
            add_citation(document_id=doc_id, quote=pt)

    # Table findings.
    for table in tables:
        table_id = str(table.get("table_id", ""))
        doc_id = str(table.get("document_id", ""))
        title = table.get("table_title") or table.get("title") or "Untitled table"
        headers = table.get("column_headers") or []
        rows = table.get("table_data") or []
        if headers and rows:
            key = (doc_id, table_id)
            if key in seen_findings:
                continue
            seen_findings.add(key)
            page = table.get("page_start")
            findings_parts.append(
                f"Table \"{title}\" ({table_id}, document {doc_id}"
                + (f", page {page}" if page is not None else "") + f": "
                f"columns {', '.join(str(h) for h in headers[:6])}; "
                f"{len(rows)} data row(s)."
            )
            add_citation(
                document_id=doc_id,
                table_id=table_id,
                quote=", ".join(str(h) for h in headers[:6]),
            )

    if not findings_parts:
        # Fall back to a clean methodology/scope takeaway when no genuine
        # quantitative metric exists in the retrieved evidence.
        fallback_added = False
        for ev in per_doc_evidence[:3]:
            overview = ev.get("overview") or ""
            for sentence in re.split(r"(?<=[.!?])\s+", overview):
                sentence = sentence.strip()
                if len(sentence) >= 25 and not _is_noisy_sentence(sentence):
                    clean = _clean_prose_sentence(sentence)
                    findings_parts.append(
                        f"\"{ev['title']}\" ({ev['document_id']}): {clean}."
                    )
                    add_citation(document_id=ev["document_id"], quote=clean)
                    fallback_added = True
                    break
            if fallback_added:
                break
        if not fallback_added:
            findings_parts.append(
                "No numeric findings or structured table data were extracted "
                "from the retrieved evidence."
            )

# --- Research gaps & limitations (evidence-grounded, no boilerplate) ---
    gap_parts = []
    years = []
    for document in ordered_results:
        date = document.get("published_date")
        if date:
            match = _YEAR_TOKEN.search(str(date))
            if match:
                years.append(int(match.group(0)))
    pandemic = any(
        "covid" in (ev.get("overview") or "").lower()
        or "pandemic" in (ev.get("overview") or "").lower()
        or "covid" in (ev.get("findings") or "").lower()
        or "pandemic" in (ev.get("findings") or "").lower()
        for ev in per_doc_evidence
    )
    if years:
        if pandemic and min(years) <= 2021:
            gap_parts.append(
                f"The evidence spans {min(years)}-{max(years)} "
                f"({len(years)} dated document(s)), so findings reflect an "
                "early-pandemic snapshot and may not reflect later developments."
            )
        else:
            gap_parts.append(
                f"The retrieved corpus spans {min(years)}-{max(years)} "
                f"({len(years)} dated document(s)); findings reflect that "
                "temporal window and may not generalize to other periods."
            )
    else:
        gap_parts.append(
            "No publication dates were reported in the retrieved metadata, "
            "so the temporal coverage of the evidence cannot be confirmed."
        )
    has_control = any(
        word in (ev.get("gap_text") or "").lower()
        or word in (ev.get("overview") or "").lower()
        or word in (ev.get("findings") or "").lower()
        for ev in per_doc_evidence
        for word in _CONTROL_WORDS
    )
    if not has_control:
        gap_parts.append(
            "No retrieved passage reports a control, baseline, placebo, or "
            "control-group comparison, so causal claims cannot be assessed "
            "from this evidence."
        )
    gap_signals_found = any(ev.get("gap_text") for ev in per_doc_evidence)
    if gap_signals_found:
        gap_parts.append(
            "The retrieved documents themselves acknowledge limitations, "
            "small samples, or reporting inconsistencies; these should be "
            "checked against the full text before drawing conclusions."
        )
    gap_parts.append(
        f"The evidence base comprises {len(ordered_results)} document(s) "
        f"and {len(tables)} table(s); studies outside this corpus are not "
        "represented."
    )

    # --- Actionable research directions ---
    direction_parts = []
    if ordered_results:
        top = ordered_results[0]
        top_id = str(top.get("document_id", ""))
        top_title = top.get("title") or "Untitled document"
        direction_parts.append(
            f"Compare the methodology and findings reported in "
            f"\"{top_title}\" ({top_id}) against the other retrieved "
            "documents to test consistency across studies."
        )
    if tables:
        direction_parts.append(
            "Replicate and extend the tabulated figures using "
            "individual-level records from the cited documents, where "
            "available, to assess whether the reported trends hold."
        )
    if years:
        direction_parts.append(
            f"Extend the {min(years)}-{max(years)} timeframe with newer "
            "studies to assess whether findings persist or change over time."
        )
    direction_parts.append(
        "Investigate causal or policy questions not addressed by the "
        "retrieved evidence, using it as a baseline rather than proof."
    )

    all_citations = citations[:MAX_CITATIONS]
    return {
        "executive_synthesis": "\n".join(synthesis_parts),
        "key_findings_methods_quantitative_highlights": "\n".join(findings_parts),
        "research_gaps_limitations": "\n".join(gap_parts),
        "actionable_research_directions": "\n".join(direction_parts),
        "citations": all_citations,
    }, STATUS_EXTRACTIVE


# --------------------------------------------------
# 8. PUBLIC API
# --------------------------------------------------


def build_summary(query, results, tables, total_results=0, document_evidence=None):
    """Build a query-aligned summary for search results.

    Never raises: model failures fall back to an extractive summary, and an
    empty result set returns a no-results status object.

    When ``total_results > 0``, never returns ``status: "unavailable"``
    unless summarization is explicitly disabled via
    ``SUMMARIZATION_ENABLED=false``.

    ``document_evidence`` may carry evidence preloaded once for several
    documents (see :func:`load_full_document_evidence`); when omitted it
    is loaded here exactly as before. Passing it only avoids repeated
    identical database loads — prompts, evidence selection, generation,
    and fallbacks are unchanged.

    Returns a dict matching api.schemas.search.SearchSummary.
    """
    if not SUMMARIZATION_ENABLED:
        return {
            "status": STATUS_UNAVAILABLE,
            "model_used": None,
            "executive_synthesis": "Summarization is disabled by configuration.",
            "key_findings_methods_quantitative_highlights": "",
            "research_gaps_limitations": "",
            "actionable_research_directions": "",
            "citations": [],
        }

    if not query or not query.strip():
        return {
            "status": STATUS_UNAVAILABLE,
            "model_used": None,
            "executive_synthesis": "No search query provided.",
            "key_findings_methods_quantitative_highlights": "",
            "research_gaps_limitations": "",
            "actionable_research_directions": "",
            "citations": [],
        }

    if total_results == 0 or not results:
        return {
            "status": STATUS_NO_RESULTS,
            "model_used": None,
            "executive_synthesis": "No documents were retrieved for this query.",
            "key_findings_methods_quantitative_highlights": "Not supported by the retrieved evidence.",
            "research_gaps_limitations": "Not supported by the retrieved evidence.",
            "actionable_research_directions": "Not supported by the retrieved evidence.",
            "citations": [],
        }

    query_stripped = query.strip()

    # Stage 1: load full stored chunks/tables for each matched document.
    doc_ids = [
        str(doc.get("document_id"))
        for doc in results
        if doc.get("document_id") is not None
    ]
    document_evidence = (
        document_evidence
        if document_evidence is not None
        else load_full_document_evidence(doc_ids, query_stripped)
    )

    # Stage 2: extract per-document evidence for context + reduce.
    per_document_evidence = []
    for document in results:
        doc_id = str(document.get("document_id", ""))
        evidence = document_evidence.get(doc_id, {})
        per_document_evidence.append(
            extract_per_document_evidence(document, evidence, query_stripped)
        )

    context, sources = build_evidence_context(
        results, tables, document_evidence
    )

    # Try LLM generation first.
    generated, status, model_used = _generate_summary(
        query_stripped, per_document_evidence, sources
    )
    if generated is not None:
        generated["status"] = status
        generated.setdefault("model_used", model_used)
        return generated

    # Fallback to smart extractive summary (never "unavailable" here).
    extractive, _ = _extractive_summary(
        query_stripped, results, tables, document_evidence
    )
    extractive["status"] = STATUS_EXTRACTIVE
    extractive["model_used"] = None
    for key in SUMMARY_KEYS:
        if key != "citations" and isinstance(extractive.get(key), str):
            extractive[key] = research_brief.tidy_legacy_text(
                extractive[key], as_points=key != "executive_synthesis"
            )
    if len(per_document_evidence) == 1:
        try:
            brief = research_brief.extractive_brief(per_document_evidence[0])
        except Exception as error:  # noqa: BLE001 - the legacy fields still stand
            print(f"[SUMMARY] Extractive brief failed: {type(error).__name__}: {error}")
            brief = None
        if brief is not None:
            extractive["brief"] = brief
    return extractive


def build_summary_status_only(reason="unavailable"):
    """Return a neutral status object when the endpoint must not be delayed."""
    return {
        "status": STATUS_UNAVAILABLE if reason != "no_results" else STATUS_NO_RESULTS,
        "model_used": None,
        "executive_synthesis": "Summarization is unavailable for this request.",
        "key_findings_methods_quantitative_highlights": "",
        "research_gaps_limitations": "",
        "actionable_research_directions": "",
        "citations": [],
        "message": reason,
    }
