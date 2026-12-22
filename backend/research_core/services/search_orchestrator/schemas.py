"""Normalized search schemas, URL/DOI normalization, and prompt-injection safety."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from pydantic import BaseModel, Field

from research_core.services.copilot.research_search import sanitize_external_text

_TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "gclid",
    "fbclid",
    "ref",
}
_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b")


def normalize_canonical_url(raw_url: str | None) -> str:
    txt = str(raw_url or "").strip()
    if not txt:
        return ""
    parsed = urlparse(txt)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return ""
    host = parsed.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    clean_query = urlencode(
        [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=False) if k.lower() not in _TRACKING_PARAMS]
    )
    path = parsed.path.rstrip("/") or ""
    return urlunparse((parsed.scheme.lower(), host, path, "", clean_query, ""))


def extract_doi(raw_doi: str | None, url: str = "", text: str = "") -> str | None:
    if raw_doi:
        cleaned = re.sub(r"^https?://(dx\.)?doi\.org/", "", str(raw_doi).strip(), flags=re.IGNORECASE)
        if cleaned:
            return cleaned.lower()
    for src in (url, text):
        m = _DOI_RE.search(src or "")
        if m:
            return m.group(1).rstrip(".,;)").lower()
    return None


def parse_published_datetime(raw: Any) -> datetime | None:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    txt = str(raw or "").strip()
    if not txt:
        return None
    for candidate in (txt, f"{txt}-01-01" if len(txt) == 4 and txt.isdigit() else txt):
        try:
            dt = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    return None


def content_hash(text: str | None) -> str | None:
    clean = re.sub(r"\s+", " ", str(text or "")).strip()
    if len(clean) < 80:
        return None
    return hashlib.sha256(clean.encode("utf-8")).hexdigest()[:32]


class SearchResult(BaseModel):
    """Normalized search result item returned by all search orchestrator adapters."""

    source_provider: str
    providers_found_by: list[str] = Field(default_factory=list)
    url: str
    normalized_url: str
    canonical_url: str = ""
    doi: str | None = None
    content_hash: str | None = None
    title: str
    snippet: str | None = None
    highlights: list[str] = Field(default_factory=list)
    content: str | None = None
    published_at: datetime | None = None
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    domain: str | None = None
    relevance_score: float | None = None
    source_type: str | None = None  # scholarly | web | docs | preprint
    provider_metadata: dict[str, Any] = Field(default_factory=dict)

    @staticmethod
    def clean_external(value: Any, *, max_len: int = 1200) -> str:
        return sanitize_external_text(value, max_len=max_len)


class CoverageAssessment(BaseModel):
    unique_source_count: int = 0
    domain_diversity_count: int = 0
    dated_source_count: int = 0
    scholarly_count: int = 0
    non_scholarly_count: int = 0
    provider_errors: dict[str, str] = Field(default_factory=dict)
    adequate: bool = False
    fallback_recommended: bool = False
    reasons: list[str] = Field(default_factory=list)


class OrchestratedSearchResponse(BaseModel):
    query: str
    mode: str
    providers_invoked: list[str] = Field(default_factory=list)
    fallback_triggered: bool = False
    jina_fetched_urls: list[str] = Field(default_factory=list)
    results: list[SearchResult] = Field(default_factory=list)
    coverage: CoverageAssessment = Field(default_factory=CoverageAssessment)
    errors: dict[str, str] = Field(default_factory=dict)
    telemetry: dict[str, Any] = Field(default_factory=dict)
