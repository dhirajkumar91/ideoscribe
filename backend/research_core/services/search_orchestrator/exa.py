"""Exa semantic search adapter."""

from __future__ import annotations

import logging
import os
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from research_core.providers.llm.errors import redact_secrets
from research_core.services.search_orchestrator.schemas import (
    SearchResult,
    content_hash,
    extract_doi,
    normalize_canonical_url,
    parse_published_datetime,
)
from research_core.services.web_search import WebSearchError

logger = logging.getLogger(__name__)
EXA_SEARCH_ENDPOINT = "https://api.exa.ai/search"


class ExaSearchAdapter:
    """Official Exa REST API client (POST https://api.exa.ai/search)."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        search_type: str | None = None,
        num_results: int | None = None,
        timeout_seconds: float | None = None,
        max_text_characters: int | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        from research_core.config import PlatformSettings

        cfg = PlatformSettings.from_env().search_orchestration
        self._api_key = (api_key if api_key is not None else os.getenv("EXA_API_KEY", "") or cfg.exa_api_key).strip()
        self.search_type = (search_type or cfg.exa_search_type or "auto").strip()
        self.num_results = max(1, int(num_results if num_results is not None else cfg.exa_num_results))
        self.timeout_seconds = max(2.0, float(timeout_seconds if timeout_seconds is not None else cfg.exa_timeout_seconds))
        self.max_text_characters = max(
            200, int(max_text_characters if max_text_characters is not None else cfg.exa_max_text_characters)
        )
        self._client = http_client

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    def search(self, query: str, *, num_results: int | None = None, include_text: bool = True) -> list[SearchResult]:
        if not self.is_configured:
            raise WebSearchError("EXA_API_KEY is not configured.", category="authentication_failed", retryable=False)
        clean_q = str(query or "").strip()
        if not clean_q:
            raise WebSearchError("Search query cannot be empty.", category="invalid_query", retryable=False)

        count = max(1, min(int(num_results or self.num_results), 20))
        payload: dict[str, Any] = {
            "query": clean_q,
            "type": self.search_type,
            "numResults": count,
        }
        if include_text:
            payload["contents"] = {
                "text": {"maxCharacters": self.max_text_characters},
                "highlights": {"numSentences": 3, "highlightsPerUrl": 2},
            }

        headers = {
            "x-api-key": self._api_key,
            "Content-Type": "application/json",
        }
        own_client = self._client is None
        client = self._client or httpx.Client(timeout=self.timeout_seconds)
        t0 = time.perf_counter()
        try:
            resp = client.post(EXA_SEARCH_ENDPOINT, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise WebSearchError("Exa search request timed out.", category="timeout", retryable=True) from exc
        except httpx.RequestError as exc:
            raise WebSearchError(
                f"Exa search connection failed: {redact_secrets(type(exc).__name__)}",
                category="provider_unavailable",
                retryable=True,
            ) from exc
        finally:
            if own_client:
                client.close()

        if resp.status_code in (401, 403):
            raise WebSearchError("Exa authentication failed.", category="authentication_failed", retryable=False)
        if resp.status_code == 429:
            raise WebSearchError("Exa rate limit or quota exceeded.", category="rate_limited", retryable=True)
        if resp.status_code >= 400:
            raise WebSearchError(
                f"Exa returned HTTP {resp.status_code}.",
                category="provider_unavailable",
                retryable=resp.status_code >= 500,
            )

        data = resp.json() or {}
        results: list[SearchResult] = []
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        for item in data.get("results") or []:
            raw_url = str(item.get("url") or "").strip()
            norm_url = normalize_canonical_url(raw_url)
            if not norm_url:
                continue
            raw_text = item.get("text")
            clean_content = SearchResult.clean_external(raw_text, max_len=self.max_text_characters) if raw_text else None
            highlights = [
                SearchResult.clean_external(h, max_len=400)
                for h in (item.get("highlights") or [])
                if SearchResult.clean_external(h, max_len=400)
            ]
            snippet_src = highlights[0] if highlights else (clean_content[:400] if clean_content else "")
            domain = urlparse(norm_url).netloc
            doi = extract_doi(None, raw_url, f"{item.get('title', '')} {snippet_src}")
            source_type = "scholarly" if (doi or any(d in domain for d in ("arxiv.org", "acm.org", "ieee.org", "nature.com", "sciencedirect.com", "pubmed"))) else "web"
            results.append(
                SearchResult(
                    source_provider="exa",
                    providers_found_by=["exa"],
                    url=raw_url,
                    normalized_url=norm_url,
                    canonical_url=norm_url,
                    doi=doi,
                    content_hash=content_hash(clean_content),
                    title=SearchResult.clean_external(item.get("title") or domain, max_len=300),
                    snippet=snippet_src or None,
                    highlights=highlights,
                    content=clean_content,
                    published_at=parse_published_datetime(item.get("publishedDate")),
                    domain=domain,
                    relevance_score=float(item["score"]) if isinstance(item.get("score"), (int, float)) else None,
                    source_type=source_type,
                    provider_metadata={
                        "author": SearchResult.clean_external(item.get("author"), max_len=140) if item.get("author") else None,
                        "latency_ms": latency_ms,
                    },
                )
            )
        return results
