"""Brave Web Search REST adapter."""

from __future__ import annotations

import os
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from research_core.providers.llm.errors import redact_secrets
from research_core.services.search_orchestrator.schemas import (
    SearchResult,
    extract_doi,
    normalize_canonical_url,
    parse_published_datetime,
)
from research_core.services.web_search import WebSearchError


class BraveSearchAdapter:
    """Official Brave Search Web API client."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        endpoint: str | None = None,
        timeout_seconds: float | None = None,
        max_results: int | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        from research_core.config import PlatformSettings

        cfg = PlatformSettings.from_env().search_orchestration
        self._api_key = (
            api_key if api_key is not None else os.getenv("BRAVE_SEARCH_API_KEY", "") or cfg.brave_api_key
        ).strip()
        self.endpoint = (endpoint or cfg.brave_endpoint or "https://api.search.brave.com/res/v1/web/search").strip()
        self.timeout_seconds = max(2.0, float(timeout_seconds if timeout_seconds is not None else cfg.brave_timeout_seconds))
        self.max_results = max(1, int(max_results if max_results is not None else cfg.brave_max_results))
        self._client = http_client

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    def search(self, query: str, *, max_results: int | None = None, freshness: str | None = None) -> list[SearchResult]:
        if not self.is_configured:
            raise WebSearchError(
                "BRAVE_SEARCH_API_KEY is not configured.", category="authentication_failed", retryable=False
            )
        clean_q = str(query or "").strip()
        if not clean_q:
            raise WebSearchError("Search query cannot be empty.", category="invalid_query", retryable=False)

        count = max(1, min(int(max_results or self.max_results), 20))
        params: dict[str, Any] = {"q": clean_q, "count": count}
        if freshness:
            params["freshness"] = freshness

        headers = {
            "Accept": "application/json",
            "X-Subscription-Token": self._api_key,
        }
        own_client = self._client is None
        client = self._client or httpx.Client(timeout=self.timeout_seconds)
        t0 = time.perf_counter()
        try:
            resp = client.get(self.endpoint, headers=headers, params=params)
        except httpx.TimeoutException as exc:
            raise WebSearchError("Brave search request timed out.", category="timeout", retryable=True) from exc
        except httpx.RequestError as exc:
            raise WebSearchError(
                f"Brave search connection failed: {redact_secrets(type(exc).__name__)}",
                category="provider_unavailable",
                retryable=True,
            ) from exc
        finally:
            if own_client:
                client.close()

        if resp.status_code in (401, 403):
            raise WebSearchError("Brave Search authentication failed.", category="authentication_failed", retryable=False)
        if resp.status_code == 429:
            raise WebSearchError("Brave Search rate limit exceeded.", category="rate_limited", retryable=True)
        if resp.status_code >= 400:
            raise WebSearchError(
                f"Brave Search returned HTTP {resp.status_code}.",
                category="provider_unavailable",
                retryable=resp.status_code >= 500,
            )

        data = resp.json() or {}
        web_block = (data.get("web") or {}).get("results") or []
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        results: list[SearchResult] = []
        for item in web_block:
            raw_url = str(item.get("url") or "").strip()
            norm_url = normalize_canonical_url(raw_url)
            if not norm_url:
                continue
            domain = urlparse(norm_url).netloc
            snippet = SearchResult.clean_external(item.get("description") or "", max_len=600)
            doi = extract_doi(None, raw_url, f"{item.get('title', '')} {snippet}")
            source_type = "scholarly" if (doi or any(d in domain for d in ("arxiv.org", "acm.org", "ieee.org", "springer.com", "nature.com"))) else "web"
            results.append(
                SearchResult(
                    source_provider="brave",
                    providers_found_by=["brave"],
                    url=raw_url,
                    normalized_url=norm_url,
                    canonical_url=norm_url,
                    doi=doi,
                    title=SearchResult.clean_external(item.get("title") or domain, max_len=300),
                    snippet=snippet or None,
                    highlights=[snippet] if snippet else [],
                    content=None,
                    published_at=parse_published_datetime(item.get("page_age") or item.get("age")),
                    domain=domain,
                    relevance_score=None,
                    source_type=source_type,
                    provider_metadata={"latency_ms": latency_ms},
                )
            )
        return results
