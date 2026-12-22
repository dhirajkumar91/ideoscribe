"""Gemini provider that asks Groq, then OpenAI, when every Gemini attempt has failed."""

from __future__ import annotations

import logging
import time
from typing import Any

import chat_backup
from research_core.exceptions import ProviderGenerationError

from .base import LLMResponse
from .gemini import GeminiProvider

logger = logging.getLogger(__name__)

# These mean our own request is wrong; another provider would only hide the bug.
_REQUEST_ERRORS = {"invalid_structured_output_schema", "invalid_model_request"}
_BACKUPS = (chat_backup.GROQ, chat_backup.OPENAI)
_REASONING_EFFORT = {"fast_chat": "none", "reasoning": "medium"}


class GeminiWithBackupProvider(GeminiProvider):
    """GeminiProvider with Groq and OpenAI as backups for text prompts.

    Prompts holding a PDF stay on Gemini: the file is uploaded to Google.
    """

    def _backups_for(self, error: ProviderGenerationError, prompt: Any) -> list[Any]:
        """Backups that may answer this prompt, in order; empty when none may."""
        reason = error.diagnostics.get("provider_error_classification")
        if reason in _REQUEST_ERRORS or self._prompt_text(prompt) is None:
            return []
        backups = [backup for backup in _BACKUPS if backup.is_available()]
        if backups:
            logger.warning("Gemini failed (%s); trying %s", reason, [b.provider for b in backups])
        return backups

    @staticmethod
    def _prompt_text(prompt: Any) -> str | None:
        if isinstance(prompt, str):
            return prompt
        if isinstance(prompt, list) and all(isinstance(part, str) for part in prompt):
            return "\n\n".join(prompt)
        return None

    def _backup_options(self, max_output_tokens: int | None) -> dict[str, Any]:
        return {
            "step": self.lane,
            "system": self.system_instruction,
            "max_tokens": max_output_tokens if max_output_tokens is not None else self.max_output_tokens,
            "reasoning_effort": _REASONING_EFFORT.get(self.lane, "low"),
        }

    def generate(
        self,
        prompt: str | list[Any],
        *,
        response_mime_type: str | None = None,
        response_schema: Any | None = None,
        max_output_tokens: int | None = None,
        **options: Any,
    ) -> LLMResponse:
        try:
            return super().generate(
                prompt,
                response_mime_type=response_mime_type,
                response_schema=response_schema,
                max_output_tokens=max_output_tokens,
                **options,
            )
        except ProviderGenerationError as error:
            gemini_error = error

        for backup in self._backups_for(gemini_error, prompt):
            started = time.perf_counter()
            try:
                answer = backup.generate(
                    self._prompt_text(prompt),
                    json_output=response_mime_type == "application/json",
                    schema=response_schema,
                    **self._backup_options(max_output_tokens),
                )
            except Exception as error:  # noqa: BLE001
                logger.warning("%s backup failed (%s)", backup.provider, type(error).__name__)
                continue
            latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
            self.last_call_metrics = {
                "model": answer.model,
                "llm_latency_ms": latency_ms,
                "ttft_ms": latency_ms,
                "retry_count": 0,
                "input_tokens": answer.usage.get("input_tokens", 0),
                "output_tokens": answer.usage.get("output_tokens", 0),
                "streaming": False,
            }
            return LLMResponse(
                text=answer.text, model=answer.model, provider=backup.provider, usage=answer.usage
            )
        raise gemini_error

    def generate_stream(
        self,
        prompt: str | list[Any],
        *,
        max_output_tokens: int | None = None,
        **options: Any,
    ):
        started_answer = False
        try:
            for text in super().generate_stream(
                prompt, max_output_tokens=max_output_tokens, **options
            ):
                started_answer = True
                yield text
            return
        except ProviderGenerationError as error:
            # A second answer must not be appended to a half-finished one.
            if started_answer:
                raise
            gemini_error = error

        for backup in self._backups_for(gemini_error, prompt):
            self.last_call_metrics = {"model": backup.models()[0], "streaming": True}
            try:
                for text in backup.stream(
                    self._prompt_text(prompt), **self._backup_options(max_output_tokens)
                ):
                    started_answer = True
                    yield text
                return
            except Exception as error:  # noqa: BLE001
                logger.warning("%s backup failed (%s)", backup.provider, type(error).__name__)
                if started_answer:
                    break
        raise gemini_error
