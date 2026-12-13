"""Streaming facade for a compiled research agent graph."""

from __future__ import annotations

from typing import Any, Iterator


class ResearchAgentRuntime:
    def __init__(self, graph: Any):
        self.graph = graph

    def stream(self, message: str, *, context: dict[str, Any], history: list[dict[str, str]] | None = None,
               thread_id: str, cancel_event: Any | None = None) -> Iterator[dict[str, Any]]:
        state = {
            "user_message": message,
            "context": context,
            "history": (history or [])[-12:],
            "observations": [],
            "events": [],
            "iterations": 0,
            "action": "",
            "answer": "",
        }
        final_state = state
        cancelled = False
        config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 2 * 12 + 3}
        for snapshot in self.graph.stream(state, config=config, stream_mode="values"):
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                break
            final_state = snapshot
            for item in snapshot.get("events", []):
                yield item
        answer = "" if cancelled else final_state.get("answer", "")
        for offset in range(0, len(answer), 120):
            yield {"event": "message_delta", "data": {"content": answer[offset:offset + 120]}}
        yield {"event": "message_complete", "data": {"content": answer, "status": "cancelled" if cancelled else final_state.get("status", "completed")}}

