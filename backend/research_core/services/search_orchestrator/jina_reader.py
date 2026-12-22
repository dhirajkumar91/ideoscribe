"""Jina Reader selective full-page extractor (untrusted external data)."""

from __future__ import annotations

import logging
import os

import httpx

from research_core.providers.llm.errors import redact_secrets
from research_core.services.search_orchestrator.schemas import (
    SearchResult,
    content_hash,
    normalize_canonical_url,
)

logger = logging.getLogger(__name__)


class JinaReaderClient:
    """Fetches clean Markdown/text via https://r.jina.ai/{url} with strict size, timeout, and injection guards."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout_seconds: float | None = None,
        max_content_characters: int | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        from research_core.config import PlatformSettings

        cfg = PlatformSettings.from_env().search_orchestration
        self._api_key = (api_key if api_key is not None else os.getenv("JINA_API_KEY", "") or cfg.jina_api_key).strip()
        base = (base_url or cfg.jina_reader_base_url or "https://r.jina.ai/").strip()
        self.base_url = base if base.endswith("/") else f"{base}/"
        self.timeout_seconds = max(3.0, float(timeout_seconds if timeout_seconds is not None else cfg.jina_timeout_seconds))
        self.max_content_characters = max(
            500, int(max_content_characters if max_content_characters is not None else cfg.jina_max_content_characters)
        )
        self._client = http_client

    def fetch(self, target_url: str) -> str | None:
        norm = normalize_canonical_url(target_url)
        if not norm:
            return None
        endpoint = f"{self.base_url}{target_url.strip()}"
        headers = {"Accept": "text/plain"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        own_client = self._client is None
        client = self._client or httpx.Client(timeout=self.timeout_seconds)
        try:
            resp = client.get(endpoint, headers=headers)
            if resp.status_code >= 400:
                logger.info("Jina Reader HTTP %s for %s", resp.status_code, redact_secrets(target_url))
                return None
            raw = resp.text[: self.max_content_characters * 2]
            return SearchResult.clean_external(raw, max_len=self.max_content_characters) or None
        except (httpx.TimeoutException, httpx.RequestError) as exc:
            logger.info("Jina Reader fetch error (%s) for %s", type(exc).__name__, target_url)
            return None
        finally:
            if own_client:
                client.close()

    def enrich_missing(
        self,
        results: list[SearchResult],
        *,
        max_fetches: int = 3,
        min_existing_chars: int = 400,
    ) -> list[str]:
        """Populate `content` selectively where missing/incomplete without duplicate URL fetches."""
        fetched_urls: list[str] = []
        seen_urls: set[str] = set()
        for item in results:
            if len(fetched_urls) >= max_fetches:
                break
            if item.content and len(item.content.strip()) >= min_existing_chars:
                continue
            key = item.normalized_url or normalize_canonical_url(item.url)
            if not key or key in seen_urls:
                continue
            seen_urls.add(key)
            extracted = self.fetch(item.url)
            if extracted:
                item.content = extracted
                item.content_hash = content_hash(extracted)
                if not item.snippet:
                    item.snippet = extracted[:400]
                fetched_urls.append(item.url)
        return fetched_urls
