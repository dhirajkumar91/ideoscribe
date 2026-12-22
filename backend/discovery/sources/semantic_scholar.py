
import os
import random
import threading
import time

import requests

from discovery.normalizer import normalize_metadata
from discovery.sources.base import BaseSourceAdapter


SEMANTIC_SCHOLAR_API_URL = (
    "https://api.semanticscholar.org/graph/v1/paper/search"
)

# Bounded 429 handling: a couple of retries with capped exponential
# backoff + jitter, so a rate-limited Semantic Scholar never stalls
# the admin discovery request (other sources still contribute).
_MAX_RETRIES_CAP = 3

_pacing_lock = threading.Lock()
_last_request_at = None


def _env_float(name, default):
    try:
        return float(os.getenv(name, "") or default)
    except (TypeError, ValueError):
        return float(default)


def _env_int(name, default):
    try:
        return int(os.getenv(name, "") or default)
    except (TypeError, ValueError):
        return int(default)


def _api_key():
    return (
        os.getenv("SEMANTIC_SCHOLAR_API_KEY")
        or os.getenv("S2_API_KEY")
        or ""
    ).strip()


def _headers():
    api_key = _api_key()
    return {"x-api-key": api_key} if api_key else {}


def _max_retries():
    return max(0, min(_MAX_RETRIES_CAP, _env_int("SEMANTIC_SCHOLAR_MAX_RETRIES", 2)))


def _base_backoff_seconds():
    return max(0.0, _env_float("SEMANTIC_SCHOLAR_BASE_BACKOFF_SECONDS", 0.5))


def _max_backoff_seconds():
    return max(0.0, _env_float("SEMANTIC_SCHOLAR_MAX_BACKOFF_SECONDS", 4.0))


def _min_interval_seconds():
    return max(
        0.0,
        _env_float("SEMANTIC_SCHOLAR_MIN_INTERVAL_SECONDS", 1.0),
    )


def _timeout_seconds():
    return _env_float("SEMANTIC_SCHOLAR_TIMEOUT_SECONDS", 30)


def _enforce_pacing():
    """Space consecutive Semantic Scholar requests by a minimum interval."""
    global _last_request_at

    interval = _min_interval_seconds()

    with _pacing_lock:
        now = time.monotonic()
        if interval > 0 and _last_request_at is not None:
            wait = interval - (now - _last_request_at)
            if wait > 0:
                time.sleep(wait)
                now = time.monotonic()
        _last_request_at = now


def _parse_retry_after(response):
    headers = getattr(response, "headers", None) or {}
    try:
        value = headers.get("Retry-After") or headers.get("retry-after")
    except AttributeError:
        return None

    if value is None:
        return None

    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return None


def _backoff_seconds(attempt, response=None):
    """Exponential backoff step for *attempt*, capped, plus jitter."""
    cap = _max_backoff_seconds()
    retry_after = _parse_retry_after(response) if response is not None else None

    if retry_after is not None:
        base_delay = min(cap, retry_after)
    else:
        base_delay = min(cap, _base_backoff_seconds() * (2 ** attempt))

    jitter = random.uniform(0, 0.25 * base_delay) if base_delay > 0 else 0.0

    return min(cap, base_delay + jitter) if cap > 0 else 0.0


def _get_with_bounded_retries(params):
    """GET the search endpoint, retrying only 429s with bounded backoff."""
    max_retries = _max_retries()
    headers = _headers()
    timeout = _timeout_seconds()

    for attempt in range(max_retries + 1):
        _enforce_pacing()

        try:
            response = requests.get(
                SEMANTIC_SCHOLAR_API_URL,
                params=params,
                headers=headers,
                timeout=timeout,
            )
        except requests.RequestException as exc:
            raise RuntimeError(
                f"Semantic Scholar search failed: {exc}"
            ) from exc

        if getattr(response, "status_code", None) == 429:
            if attempt < max_retries:
                time.sleep(_backoff_seconds(attempt, response))
                continue
            raise RuntimeError(
                "Semantic Scholar search failed: 429 Too Many Requests "
                f"after {max_retries} retries"
            )

        try:
            response.raise_for_status()
        except requests.RequestException as exc:
            raise RuntimeError(
                f"Semantic Scholar search failed: {exc}"
            ) from exc

        return response

    raise RuntimeError("Semantic Scholar search failed: 429 Too Many Requests")


def search_semantic_scholar(topic, max_results=10):
    if not topic or not topic.strip():
        raise ValueError("Search topic cannot be empty.")

    if max_results < 1:
        raise ValueError("max_results must be at least 1.")

    fields = (
        "title,abstract,authors,year,externalIds,url,"
        "openAccessPdf,publicationDate"
    )

    params = {
        "query": topic.strip(),
        "limit": min(max_results, 100),
        "fields": fields,
    }

    response = _get_with_bounded_retries(params)

    data = response.json()

    papers = []

    for paper in data.get("data", []):
        authors = []

        for author in paper.get("authors") or []:
            author_name = author.get("name")

            if author_name:
                authors.append(author_name)

        external_ids = paper.get("externalIds") or {}
        doi = external_ids.get("DOI")

        paper_id = paper.get("paperId")
        source_url = paper.get("url")

        if not source_url and paper_id:
            source_url = (
                f"https://www.semanticscholar.org/paper/{paper_id}"
            )

        open_access_pdf = paper.get("openAccessPdf") or {}
        pdf_url = open_access_pdf.get("url")

        published_date = paper.get("publicationDate")

        if not published_date and paper.get("year"):
            published_date = f"{paper['year']}-01-01"

        metadata = {
            "title": paper.get("title"),
            "abstract": paper.get("abstract"),
            "authors": authors,
            "published_date": published_date,
            "source_name": "semantic_scholar",
            "external_id": paper_id,
            "doi": doi,
            "source_url": source_url,
            "pdf_url": pdf_url,
            "matched_keywords": [topic.strip()],
        }

        papers.append(normalize_metadata(metadata))

    return papers


class SemanticScholarAdapter(BaseSourceAdapter):

    source_name = "semantic_scholar"

    def search(self, topic: str, max_results: int = 10) -> list[dict]:
        return search_semantic_scholar(topic, max_results)
