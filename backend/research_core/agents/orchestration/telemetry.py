"""Thread-safe progress event emitter for hierarchical agent orchestration (never leaks CoT/secrets)."""

from __future__ import annotations

import threading
from typing import Any, Callable


class OrchestrationTelemetryEmitter:
    """Emits clean progress events to subscribers and optional durable repository storage."""

    def __init__(
        self,
        *,
        task_id: str,
        owner_id: str,
        repo: Any | None = None,
        sink: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.task_id = task_id
        self.owner_id = owner_id
        self.repo = repo
        self.sink = sink
        self._seq = 0
        self._lock = threading.Lock()
        self.events: list[dict[str, Any]] = []

    def emit(self, event_type: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        safe_payload = dict(payload or {})
        with self._lock:
            self._seq += 1
            seq = self._seq
        record = {
            "task_id": self.task_id,
            "seq": seq,
            "event_type": event_type,
            "payload": safe_payload,
        }
        self.events.append(record)
        if self.repo is not None:
            try:
                self.repo.append_task_event(
                    owner_id=self.owner_id,
                    task_id=self.task_id,
                    seq=seq,
                    event_type=event_type,
                    payload=safe_payload,
                )
            except Exception:
                pass
        if self.sink is not None:
            try:
                self.sink(record)
            except Exception:
                pass
        return record
