"""
Gemini embeddings exposed as a LangChain ``Embeddings`` model.

Both pipelines share this one model:

* ingestion embeds chunks, tables and figures with
  :meth:`GeminiEmbeddings.embed_titled_documents` (or the standard
  :meth:`embed_documents`), and
* retrieval embeds the user's query with :meth:`GeminiEmbeddings.embed_query`.

Because it implements the LangChain interface, the model can also be handed
to any LangChain component (retrievers, vector stores, chains) as-is.

Behaviour
---------
* Model ``gemini-embedding-2`` with 768-dimensional output.
* Task-specific input formats: documents are sent as
  ``"title: <title> | text: <text>"`` and queries as
  ``"task: search result | query: <query>"``.
* Batching: up to MAX_TEXTS_PER_REQUEST texts go in one request. Each text is
  sent as its own Content, so every text still gets its own vector, identical
  to embedding it alone. The free tier limits requests per day, so batching
  also stretches the daily quota by the same factor.
* Fallback: every GEMINI_API_KEY* in .env is used (GEMINI_API_KEY,
  GEMINI_API_KEY2, GEMINI_API_KEY_3, GEMINI_API_KEYS=a,b,...). A key that hits
  a limit rests for as long as Google asks (a day for daily quotas, seconds
  for per-minute limits) and the request moves straight on to the next key.
  When every key is out, EmbeddingQuotaExhausted says when one comes back,
  instead of retrying for minutes.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Sequence
from functools import lru_cache

from dotenv import load_dotenv
from google import genai
from google.genai import types
from langchain_core.embeddings import Embeddings

from key_pool import MASK, KeyPool, _status_code, env_keys, retry_after_seconds
from usage_tracking import record_embedding


load_dotenv()

MODEL_NAME = "gemini-embedding-2"
EMBEDDING_DIMENSION = 768

# Gemini accepts up to 100 texts per embedding request.
MAX_TEXTS_PER_REQUEST = 100
# Roughly 15k tokens per request, so one request stays within free-tier
# per-minute token limits.
MAX_CHARS_PER_REQUEST = 60_000
# Per-minute limits clear within a minute, so waiting for a key is worth it
# up to this long while processing documents. Daily limits are never waited on.
MAX_WAIT_FOR_KEY_SECONDS = 65
# A user's search should not hang: wait at most this long for a key.
MAX_WAIT_FOR_QUERY_KEY_SECONDS = 5


class EmbeddingQuotaExhausted(RuntimeError):
    """Every Gemini API key is rate-limited or out of quota for now."""

    def __init__(self, message, ready_in_seconds):
        super().__init__(message)
        self.ready_in_seconds = ready_in_seconds


# --------------------------------------------------
# Input formatting and request planning
# --------------------------------------------------


def format_document_text(text, title=None):
    """The input format gemini-embedding-2 expects for a retrievable document."""
    document_title = title.strip() if title and title.strip() else "none"
    return f"title: {document_title} | text: {text.strip()}"


def format_query_text(query):
    """The input format gemini-embedding-2 expects for a search query."""
    return f"task: search result | query: {query.strip()}"


def plan_requests(texts):
    """
    Group texts into requests: at most MAX_TEXTS_PER_REQUEST texts and
    MAX_CHARS_PER_REQUEST characters each. Returns lists of indexes.
    """

    groups = []
    current = []
    current_chars = 0

    for index, text in enumerate(texts):
        length = len(text)

        if current and (
            len(current) >= MAX_TEXTS_PER_REQUEST
            or current_chars + length > MAX_CHARS_PER_REQUEST
        ):
            groups.append(current)
            current = []
            current_chars = 0

        current.append(index)
        current_chars += length

    if current:
        groups.append(current)

    return groups


def _format_wait(seconds):
    if seconds == float("inf"):
        return "an unknown time"
    seconds = int(seconds)
    if seconds >= 3600:
        return f"about {round(seconds / 3600, 1)} h"
    if seconds >= 60:
        return f"about {round(seconds / 60)} min"
    return f"{seconds} s"


def _classify_error(error):
    """
    How to treat a failed request: ("bad_request", None) is a problem with the
    input itself (retrying with another key cannot help); otherwise
    (kind, seconds) tells how long that key should rest.
    """

    status = _status_code(error)
    text = str(error)

    if status == 429 or "RESOURCE_EXHAUSTED" in text:
        delay = retry_after_seconds(error)

        if "PerDay" in text:
            return "daily quota", delay or 3600.0

        return "rate limit", delay or 60.0

    if status in (401, 403):
        return "invalid or unauthorised key", 6 * 3600.0

    if status == 400:
        return "bad_request", None

    # 5xx, timeouts, network errors: brief rest, try another key.
    return "temporary error", 10.0


# --------------------------------------------------
# Key pool and clients (process-wide, created on first use)
# --------------------------------------------------


class _GeminiKeyPool:
    """The API keys, their rotation/cool-down state and one client per key."""

    def __init__(self, api_keys):
        if not api_keys:
            raise ValueError(
                "GEMINI_API_KEY is missing from environment variables."
            )

        self.api_keys = list(api_keys)
        self.pool = KeyPool(self.api_keys, cooldown_seconds=15)
        self._clients = {}
        self._clients_lock = threading.Lock()

    def client(self, key):
        with self._clients_lock:
            if key not in self._clients:
                self._clients[key] = genai.Client(api_key=key)
            return self._clients[key]


@lru_cache(maxsize=1)
def _key_pool():
    return _GeminiKeyPool(env_keys("GEMINI_API_KEY"))


# --------------------------------------------------
# LangChain embeddings model
# --------------------------------------------------


class GeminiEmbeddings(Embeddings):
    """LangChain ``Embeddings`` backed by Gemini, with key-pool fallback."""

    model = MODEL_NAME
    dimension = EMBEDDING_DIMENSION

    # -- LangChain interface ------------------------------------------

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Embed untitled documents (LangChain interface)."""
        return self.embed_titled_documents([(text, None) for text in texts])

    def embed_query(self, text: str) -> list[float]:
        """Embed a user's search query; waits at most a few seconds for a key."""
        if not text or not text.strip():
            raise ValueError("Query cannot be empty.")

        return self._embed_contents(
            [format_query_text(text)],
            max_wait_seconds=MAX_WAIT_FOR_QUERY_KEY_SECONDS,
            step="embed_query",
        )[0]

    # -- Extensions ---------------------------------------------------

    def embed_titled_documents(
        self,
        items: Sequence[tuple[str, str | None]],
    ) -> list[list[float]]:
        """
        Embed research-paper texts in as few requests as possible.

        Args:
            items: (text, title) pairs; texts must not be empty. The title is
                the section/table/figure heading the text belongs to.

        Returns:
            A list of 768-float vectors, in the same order as items.
        """

        texts = []

        for text, title in items:
            if not text or not text.strip():
                raise ValueError("Text cannot be empty.")
            texts.append(format_document_text(text, title))

        vectors = [None] * len(texts)

        for group in plan_requests(texts):
            group_vectors = self._embed_contents(
                [texts[index] for index in group]
            )

            for index, vector in zip(group, group_vectors):
                vectors[index] = vector

        return vectors

    def unavailable_reason(self):
        """
        None if a key is usable now (or within the normal short wait),
        otherwise a message saying when embeddings can run again. Lets a batch
        stop before extracting PDFs it could not embed.
        """

        keys = _key_pool()
        ready_in = keys.pool.next_ready_in()

        if ready_in <= MAX_WAIT_FOR_KEY_SECONDS:
            return None

        return (
            f"Paused: all {len(keys.api_keys)} Gemini API key(s) are out of "
            f"quota. The next one is usable again in {_format_wait(ready_in)}; "
            f"the remaining documents stay pending."
        )

    def warm_up(self):
        """Create the Gemini client for the first key (no network call)."""
        keys = _key_pool()
        return keys.client(keys.api_keys[0]) is not None

    # -- Transport ----------------------------------------------------

    def _embed_contents(
        self,
        texts,
        max_wait_seconds=MAX_WAIT_FOR_KEY_SECONDS,
        step="embed_documents",
    ):
        """Embed already-formatted texts in one request, falling back across keys."""

        keys = _key_pool()
        contents = [types.Content(parts=[types.Part(text=text)]) for text in texts]
        config = types.EmbedContentConfig(output_dimensionality=self.dimension)

        last_error = None
        # Enough attempts to try every key, plus a retry after a short wait.
        max_attempts = 2 * len(keys.api_keys) + 2

        for _ in range(max_attempts):
            ready_in = keys.pool.next_ready_in()

            if ready_in > 0:
                if ready_in > max_wait_seconds:
                    raise EmbeddingQuotaExhausted(
                        f"All {len(keys.api_keys)} Gemini API key(s) are "
                        f"rate-limited or out of quota; the next one is "
                        f"usable again in {_format_wait(ready_in)}.",
                        ready_in,
                    ) from last_error

                time.sleep(ready_in)

            key = keys.pool.next()

            try:
                response = keys.client(key).models.embed_content(
                    model=self.model,
                    contents=contents,
                    config=config,
                )

            except Exception as error:
                kind, cooldown = _classify_error(error)

                if kind == "bad_request":
                    raise

                keys.pool.mark_failed(key, cooldown=cooldown)
                print(
                    f"Gemini key {MASK(key)}: {kind}; resting it for "
                    f"{_format_wait(cooldown)} and trying the next key."
                )
                last_error = error
                continue

            record_embedding(response, texts, self.model, step)

            vectors = [embedding.values for embedding in response.embeddings]

            if len(vectors) != len(texts):
                raise ValueError(
                    f"Expected {len(texts)} embeddings, received {len(vectors)}."
                )

            for vector in vectors:
                if len(vector) != self.dimension:
                    raise ValueError(
                        f"Expected {self.dimension} dimensions, "
                        f"received {len(vector)}."
                    )

            return vectors

        raise RuntimeError(
            f"Embedding request failed after {max_attempts} attempts: {last_error}"
        ) from last_error


@lru_cache(maxsize=1)
def get_embeddings() -> GeminiEmbeddings:
    """The process-wide embeddings model used by ingestion and retrieval."""
    return GeminiEmbeddings()
