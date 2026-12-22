"""Thread-safe in-memory TTL caching for the user-search path.

Two kinds of entries are cached, with different invalidation rules:

* **Query embeddings** depend only on the query text and the embedding
  model, so they survive corpus changes (a new document does not
  change what a query embeds to).
* **Search / summary results** depend on the corpus contents, so their
  keys embed a monotonically increasing *corpus version*.
  :func:`bump_corpus_version` is called whenever documents are
  ingested, saved/updated, reprocessed, or their content is replaced,
  which makes every previously cached search result unreachable.
  Entries also expire after a TTL as a second line of defence, so a
  stale result can never be served indefinitely even if a mutation
  site is missed.

Values are deep-copied on the way in and out so callers can never
mutate cached state (and vice versa), keeping cached results
byte-for-byte identical to freshly computed ones.
"""

from __future__ import annotations

import copy
import os
import threading
import time
from collections import OrderedDict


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


def embedding_ttl_seconds():
    return _env_float("SEARCH_EMBEDDING_CACHE_TTL_SECONDS", 3600)


def embedding_max_entries():
    return max(1, _env_int("SEARCH_EMBEDDING_CACHE_MAX_ENTRIES", 512))


def search_ttl_seconds():
    return _env_float("SEARCH_RESULT_CACHE_TTL_SECONDS", 120)


def search_max_entries():
    return max(1, _env_int("SEARCH_RESULT_CACHE_MAX_ENTRIES", 128))


# --------------------------------------------------
# Corpus version
# --------------------------------------------------

_corpus_version = 0
_corpus_version_lock = threading.Lock()


def get_corpus_version() -> int:
    with _corpus_version_lock:
        return _corpus_version


def bump_corpus_version() -> int:
    """Mark the corpus as changed; stale search entries become unreachable."""
    global _corpus_version
    with _corpus_version_lock:
        _corpus_version += 1
        return _corpus_version


# --------------------------------------------------
# Generic TTL/LRU cache
# --------------------------------------------------


class TTLCache:
    """Small thread-safe TTL cache with LRU eviction."""

    def __init__(self, max_entries=128, ttl_seconds=120):
        self._max_entries = max(1, int(max_entries))
        self._ttl_seconds = float(ttl_seconds)
        self._entries = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key):
        now = time.monotonic()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            expires_at, value = entry
            if expires_at <= now:
                del self._entries[key]
                return None
            self._entries.move_to_end(key)
            return copy.deepcopy(value)

    def set(self, key, value):
        ttl = self._ttl_seconds
        if ttl <= 0:
            return
        expires_at = time.monotonic() + ttl
        with self._lock:
            self._entries[key] = (expires_at, copy.deepcopy(value))
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_entries:
                self._entries.popitem(last=False)

    def get_or_set(self, key, producer):
        cached = self.get(key)
        if cached is not None:
            return cached
        value = producer()
        self.set(key, value)
        return copy.deepcopy(value)

    def clear(self):
        with self._lock:
            self._entries.clear()

    def __len__(self):
        with self._lock:
            return len(self._entries)


_embedding_cache = TTLCache(
    max_entries=embedding_max_entries(),
    ttl_seconds=embedding_ttl_seconds(),
)

_search_cache = TTLCache(
    max_entries=search_max_entries(),
    ttl_seconds=search_ttl_seconds(),
)


def clear_all_caches():
    """Clear embedding and search caches (corpus version unchanged)."""
    _embedding_cache.clear()
    _search_cache.clear()


def normalize_cache_query(query) -> str:
    if not isinstance(query, str):
        return ""
    return " ".join(query.strip().lower().split())


# --------------------------------------------------
# Query-embedding cache (corpus-independent)
# --------------------------------------------------


def get_cached_query_embedding(query, model_name, producer):
    """Return the query embedding, generating and caching it on a miss.

    ``producer`` is called with the original (unnormalized) query so
    downstream behaviour is identical to calling it directly.
    """
    key = ("embedding", model_name or "", normalize_cache_query(query))
    return _embedding_cache.get_or_set(key, lambda: producer(query))


# --------------------------------------------------
# Search/summary result cache (corpus-versioned)
# --------------------------------------------------


def search_cache_key(query, *, limit, include_summaries=True, corpus_version=None):
    if corpus_version is None:
        corpus_version = get_corpus_version()
    return (
        "search",
        normalize_cache_query(query),
        int(limit),
        bool(include_summaries),
        int(corpus_version),
    )


def get_cached_search_result(query, *, limit, include_summaries=True):
    return _search_cache.get(
        search_cache_key(
            query, limit=limit, include_summaries=include_summaries
        )
    )


def cache_search_result(query, value, *, limit, include_summaries=True):
    _search_cache.set(
        search_cache_key(
            query, limit=limit, include_summaries=include_summaries
        ),
        value,
    )


def document_summary_cache_key(query, document_id, corpus_version=None):
    if corpus_version is None:
        corpus_version = get_corpus_version()
    return (
        "document-summary",
        normalize_cache_query(query),
        str(document_id),
        int(corpus_version),
    )


def get_cached_document_summary(query, document_id):
    return _search_cache.get(document_summary_cache_key(query, document_id))


def cache_document_summary(query, document_id, value):
    _search_cache.set(document_summary_cache_key(query, document_id), value)
