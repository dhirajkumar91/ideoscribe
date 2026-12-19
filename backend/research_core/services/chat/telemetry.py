"""Structured performance telemetry for fast and research chat requests."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class ChatPerformanceTracker:
    """Tracks fine-grained timestamps and counters without logging sensitive payloads."""

    route: str = "unknown"
    error_category: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    llm_call_count: int = 0
    tool_call_count: int = 0
    db_query_count: int = 0
    retrieval_count: int = 0
    conversation_lookup_ms: float | None = None
    user_persistence_ms: float | None = None
    assistant_persistence_ms: float | None = None
    gemini_setup_ms: float | None = None
    timestamps: dict[str, float] = field(default_factory=dict)
    _perf: dict[str, float] = field(default_factory=dict)

    def mark(self, name: str, *, at_wall: float | None = None, at_perf: float | None = None) -> None:
        self.timestamps[name] = at_wall if at_wall is not None else time.time()
        self._perf[name] = at_perf if at_perf is not None else time.perf_counter()

    def _span_ms(self, start: str, end: str) -> float | None:
        t0 = self._perf.get(start)
        t1 = self._perf.get(end)
        if t0 is None or t1 is None:
            return None
        return round(max(0.0, (t1 - t0) * 1000.0), 2)

    @property
    def total_latency_ms(self) -> float | None:
        return self._span_ms("request_received", "response_completed")

    @property
    def ttft_ms(self) -> float | None:
        return self._span_ms("request_received", "llm_first_token")

    @property
    def routing_latency_ms(self) -> float | None:
        return self._span_ms("routing_started", "routing_completed")

    @property
    def context_loading_latency_ms(self) -> float | None:
        return self._span_ms("context_loading_started", "context_loading_completed")

    @property
    def db_latency_ms(self) -> float | None:
        return self._span_ms("authentication_completed", "routing_started")

    @property
    def retrieval_latency_ms(self) -> float | None:
        return self.context_loading_latency_ms

    @property
    def llm_latency_ms(self) -> float | None:
        return self._span_ms("llm_request_started", "llm_completed")

    @property
    def auth_ms(self) -> float | None:
        return self._span_ms("request_received", "authentication_completed")

    @property
    def gemini_first_token_ms(self) -> float | None:
        return self._span_ms("llm_request_started", "llm_first_token")

    def summary(self, *, include_timestamps: bool = True) -> dict[str, Any]:
        data: dict[str, Any] = {
            "route": self.route,
            "total_latency_ms": self.total_latency_ms,
            "ttft_ms": self.ttft_ms,
            "auth_ms": self.auth_ms,
            "conversation_lookup_ms": self.conversation_lookup_ms,
            "user_persistence_ms": self.user_persistence_ms,
            "routing_latency_ms": self.routing_latency_ms,
            "context_loading_latency_ms": self.context_loading_latency_ms,
            "gemini_setup_ms": self.gemini_setup_ms,
            "gemini_first_token_ms": self.gemini_first_token_ms,
            "llm_latency_ms": self.llm_latency_ms,
            "assistant_persistence_ms": self.assistant_persistence_ms,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "llm_call_count": self.llm_call_count,
            "tool_call_count": self.tool_call_count,
            "db_query_count": self.db_query_count,
            "retrieval_count": self.retrieval_count,
            "error_category": self.error_category or None,
        }
        if include_timestamps:
            data["timestamps"] = dict(self.timestamps)
        return data

    def log_summary(self, *, conversation_id: str = "", execution_id: str = "") -> None:
        logger.info(
            "chat_request_metrics conversation_id=%s execution_id=%s route=%s total_ms=%s "
            "ttft_ms=%s routing_ms=%s context_ms=%s llm_ms=%s llm_calls=%d tool_calls=%d "
            "db_queries=%d retrievals=%d in_tokens=%d out_tokens=%d error_category=%s",
            conversation_id or "-",
            execution_id or "-",
            self.route,
            self.total_latency_ms,
            self.ttft_ms,
            self.routing_latency_ms,
            self.context_loading_latency_ms,
            self.llm_latency_ms,
            self.llm_call_count,
            self.tool_call_count,
            self.db_query_count,
            self.retrieval_count,
            self.input_tokens,
            self.output_tokens,
            self.error_category or "none",
        )
