"""
Backup chat models, used only after the main provider has failed.

* Gap tools: Gemini -> Groq -> OpenAI
  (see research_core/providers/llm/gemini_with_backup.py). Research chat picks
  its models with research_core/providers/llm/model_router.py instead.
* Summaries and session titles: Groq -> Gemini -> OpenAI. The summarizer has
  its own Groq code, so it only uses ``OPENAI`` from here.

Groq offers an OpenAI-compatible API, so one class serves both. Embeddings
never use a backup: vectors from different models cannot be compared.

A key that fails (rate limit, no credits, invalid) is skipped for a while, so
a broken backup does not slow requests. GROQ_BACKUP=off or OPENAI_BACKUP=off
disables one.
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass
from typing import Any, Iterator

from key_pool import KeyPool, env_keys
from usage_tracking import CHARS_PER_TOKEN, record_chat_completion, record_usage

ACCOUNT_PAUSE_SECONDS = 600
RATE_LIMIT_PAUSE_SECONDS = 30


class BackupError(Exception):
    """The backup is unavailable or returned no usable answer."""


@dataclass
class BackupResponse:
    text: str
    model: str
    usage: dict[str, int]


class ChatBackup:
    def __init__(self, provider, *, model_settings, timeout, base_url=None, lowest_effort="none"):
        self.provider = provider
        self._prefix = provider.upper()
        # (environment variable, default model), in the order they are tried.
        self._model_settings = model_settings
        self._default_timeout = timeout
        self._base_url = base_url
        self._lowest_effort = lowest_effort
        self._lock = threading.Lock()
        self._keys: list[str] = []
        self._pool = KeyPool([])
        self._clients: dict[str, Any] = {}

    def models(self):
        names = [os.getenv(name, "").strip() or default for name, default in self._model_settings]
        return list(dict.fromkeys(names))

    def is_available(self):
        """True when it is on and at least one key is set and not paused."""
        if os.getenv(f"{self._prefix}_BACKUP", "on").strip().lower() in ("0", "false", "no", "off"):
            return False
        return self._key_pool().next_ready_in() == 0

    def generate(
        self,
        prompt: str,
        *,
        step: str,
        system: str | None = None,
        json_output: bool = False,
        schema: Any | None = None,
        max_tokens: int | None = None,
        reasoning_effort: str = "low",
    ) -> BackupResponse:
        """Return a complete answer, or raise."""
        json_output = json_output or schema is not None
        request = self._request(prompt, system, json_output, schema, max_tokens, reasoning_effort)

        def ask(client, model):
            response = client.chat.completions.create(model=model, **self._for_model(request, model))
            record_chat_completion(response.usage, model, step=step, provider=self.provider)
            choice = response.choices[0] if response.choices else None
            if choice is None or not choice.message.content:
                raise BackupError("empty response")
            if json_output and choice.finish_reason == "length":
                raise BackupError("JSON answer was cut off")
            return BackupResponse(choice.message.content, model, _usage_dict(response.usage))

        last_error = None
        for key, model in self._attempts():
            try:
                return ask(self._client(key), model)
            except Exception as error:  # noqa: BLE001
                last_error = error
                if not self._try_next(key, model, error):
                    break
        raise last_error or BackupError(f"{self.provider} backup is off, not configured or paused")

    def stream(
        self,
        prompt: str,
        *,
        step: str,
        system: str | None = None,
        max_tokens: int | None = None,
        reasoning_effort: str = "low",
    ) -> Iterator[str]:
        """Yield the answer piece by piece; never restarts a begun answer."""
        request = self._request(prompt, system, False, None, max_tokens, reasoning_effort)
        last_error = None
        for key, model in self._attempts():
            started = False
            try:
                for text in self._stream_once(self._client(key), model, request, step):
                    started = True
                    yield text
                if started:
                    return
                raise BackupError("empty stream")
            except Exception as error:  # noqa: BLE001
                last_error = error
                if not self._try_next(key, model, error) or started:
                    break
        raise last_error or BackupError(f"{self.provider} backup is off, not configured or paused")

    def _stream_once(self, client, model, request, step):
        usage, received = None, 0
        try:
            with client.chat.completions.create(
                model=model, **self._for_model(request, model), stream=True, stream_options={"include_usage": True}
            ) as chunks:
                for chunk in chunks:
                    usage = chunk.usage or usage
                    text = chunk.choices[0].delta.content if chunk.choices else None
                    if text:
                        received += len(text)
                        yield text
        finally:
            if usage is not None:
                record_chat_completion(usage, model, step=step, provider=self.provider)
            elif received:
                # The reader stopped early, before the token counts arrived.
                sent = sum(len(message["content"]) for message in request["messages"])
                record_usage(
                    provider=self.provider, model=model, step=step,
                    input_tokens=sent // CHARS_PER_TOKEN,
                    output_tokens=received // CHARS_PER_TOKEN,
                    estimated=True,
                )

    def _for_model(self, request, model):
        """Drop reasoning_effort for Groq models that reject our values (Qwen)."""
        if self.provider == "groq" and "gpt-oss" not in model:
            return {k: v for k, v in request.items() if k != "reasoning_effort"}
        return request

    def _attempts(self):
        """Yield (key, model) pairs: every model on each ready key, once."""
        if not self.is_available():
            return
        pool = self._key_pool()
        used = set()
        for _ in range(len(self._keys)):
            if pool.next_ready_in() > 0:
                return
            key = pool.next()
            if key in used:
                return
            used.add(key)
            for model in self.models():
                yield key, model

    def _try_next(self, key, model, error):
        """Pause the key if needed; return False when another try is pointless."""
        status = getattr(error, "status_code", None)
        code = str(getattr(error, "code", None) or "")
        print(f"[{self._prefix} BACKUP FAILED] {model}: {code or status or type(error).__name__}")
        if status in (401, 403) or code in ("credit_balance_exhausted", "insufficient_quota"):
            self._pool.mark_failed(key, cooldown=ACCOUNT_PAUSE_SECONDS)
            return True
        if status == 429:
            self._pool.mark_failed(key, cooldown=RATE_LIMIT_PAUSE_SECONDS)
            return True
        # Too large, or the service is down: the same for every key and model.
        return isinstance(error, BackupError) or status in (400, 404)

    def _key_pool(self):
        keys = env_keys(f"{self._prefix}_API_KEY")
        with self._lock:
            if keys != self._keys:
                self._keys, self._pool, self._clients = keys, KeyPool(keys), {}
            return self._pool

    def _client(self, key):
        with self._lock:
            if key not in self._clients:
                from openai import OpenAI

                self._clients[key] = OpenAI(
                    api_key=key,
                    base_url=self._base_url,
                    timeout=float(os.getenv(f"{self._prefix}_TIMEOUT_SECONDS") or self._default_timeout),
                    max_retries=0,
                )
            return self._clients[key]

    def _request(self, prompt, system, json_output, schema, max_tokens, reasoning_effort):
        instructions = [system] if system else []
        if json_output:
            instructions.append("Return only one valid JSON object.")
        if schema is not None:
            if hasattr(schema, "model_json_schema"):
                schema = schema.model_json_schema()
            instructions.append(
                "It must match this JSON Schema:\n" + json.dumps(schema, separators=(",", ":"))
            )
        messages = [{"role": "user", "content": prompt}]
        if instructions:
            messages.insert(0, {"role": "system", "content": "\n\n".join(instructions)})
        request: dict[str, Any] = {
            "messages": messages,
            "reasoning_effort": self._lowest_effort if reasoning_effort == "none" else reasoning_effort,
        }
        if json_output:
            request["response_format"] = {"type": "json_object"}
        if max_tokens is not None:
            request["max_completion_tokens"] = max_tokens
        return request


def _usage_dict(usage):
    if usage is None:
        return {}
    return {
        "input_tokens": usage.prompt_tokens,
        "output_tokens": usage.completion_tokens,
        "total_tokens": usage.total_tokens,
    }


GROQ = ChatBackup(
    "groq",
    model_settings=[
        ("GROQ_MODEL", "openai/gpt-oss-120b"),
        ("GROQ_FAST_MODEL", "openai/gpt-oss-20b"),
    ],
    timeout=25,
    base_url="https://api.groq.com/openai/v1",
    lowest_effort="low",  # gpt-oss cannot turn reasoning off
)
OPENAI = ChatBackup("openai", model_settings=[("OPENAI_MODEL", "gpt-6-luna")], timeout=60)
