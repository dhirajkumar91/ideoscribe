"""Durable PostgreSQL-backed execution job queue facade."""

from __future__ import annotations

from typing import Any

from adapters.persistence.postgres_execution import PostgresExecutionRepository


class ExecutionJobQueue:
    """Wraps durable claim, heartbeat, transition, and stale-worker recovery."""

    def __init__(self, repository: PostgresExecutionRepository) -> None:
        self._repo = repository

    def claim_next(self, worker_id: str) -> dict[str, Any] | None:
        return self._repo.claim_next_queued_job(worker_id)

    def heartbeat(self, job_id: str, worker_id: str) -> None:
        self._repo.heartbeat_job(job_id, worker_id)

    def transition(
        self,
        job_id: str,
        *,
        to_status: str,
        message: str = "",
        details: dict[str, Any] | None = None,
        owner_id: str | None = None,
        fields: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return self._repo.transition_job(
            job_id,
            to_status=to_status,
            message=message,
            details=details,
            owner_id=owner_id,
            fields=fields,
        )

    def recover_stale(self, *, stale_after_seconds: int = 120) -> list[str]:
        return self._repo.recover_stale_jobs(stale_after_seconds=stale_after_seconds)
