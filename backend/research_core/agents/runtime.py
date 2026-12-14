
"""Streaming facade for the compiled research agent."""

from __future__ import annotations

from typing import Any, Iterator


class ResearchAgentRuntime:
    def __init__(self, graph: Any):
        self.graph = graph

    def stream(
        self,
        message: str,
        *,
        context: dict[str, Any],
        history: list[dict[str, str]] | None = None,
        thread_id: str,
        cancel_event: Any | None = None,
    ) -> Iterator[dict[str, Any]]:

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

        config = {
            "configurable": {"thread_id": thread_id, "cancel_event": cancel_event},
            "recursion_limit": 2 * 12 + 5,
        }

        answer_parts: list[str] = []
        final_status = "completed"
        emitted_events: set[str] = set()
        collected_sources: list[dict[str, Any]] = []
        seen_source_urls: set[str] = set()

        def _collect_sources(event: dict[str, Any]) -> None:
            if event.get("event") != "tool_result":
                return
            for source in event.get("data", {}).get("sources") or []:
                if not isinstance(source, dict):
                    continue
                url = source.get("url")
                if url and url not in seen_source_urls:
                    seen_source_urls.add(url)
                    collected_sources.append({**source, "index": len(collected_sources) + 1})

        yield {
            "event": "agent_status",
            "data": {"status": "Thinking"},
        }

        try:
            graph_stream = self.graph.stream(
                state,
                config=config,
                stream_mode=["values", "custom"],
            )
            for mode, payload in graph_stream:
                if cancel_event is not None and cancel_event.is_set():
                    final_status = "cancelled"
                    break

                if mode == "custom":
                    event = payload

                    if event.get("event") == "message_delta":
                        content = event.get("data", {}).get("content", "")
                        if content:
                            answer_parts.append(content)
                        yield event
                        continue

                    identity = repr(event)
                    if identity not in emitted_events:
                        emitted_events.add(identity)
                        yield event

                elif mode == "values":
                    if payload.get("source_ledger"):
                        collected_sources = list(payload["source_ledger"])
                        seen_source_urls = {s["url"] for s in collected_sources if isinstance(s, dict) and s.get("url")}
                    for event in payload.get("events", []):
                        if not payload.get("source_ledger"):
                            _collect_sources(event)
                        identity = repr(event)
                        if identity not in emitted_events:
                            emitted_events.add(identity)
                            yield event

                    if payload.get("status"):
                        final_status = payload["status"]

            if cancel_event is not None and cancel_event.is_set():
                final_status = "cancelled"
            if final_status == "cancelled":
                close = getattr(graph_stream, "close", None)
                if callable(close):
                    close()

        except Exception:
            final_status = "failed"
            raise

        answer = "".join(answer_parts)

        complete_data: dict[str, Any] = {
            "content": answer,
            "status": final_status,
        }
        if collected_sources:
            complete_data["sources"] = collected_sources

        yield {
            "event": "message_complete",
            "data": complete_data,
        }
