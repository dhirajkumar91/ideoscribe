"""Experiment artifact registry view over existing Phase 6 immutable artifacts."""

from __future__ import annotations

from typing import Any

from research_core.exceptions import AnalysisNotFoundError


class ExperimentArtifactService:
    """Associates Phase 6 ExecutionArtifact records with Experiment Runs without duplicating storage."""

    def __init__(self, repository: Any) -> None:
        self._repo = repository

    def list_run_artifacts(self, owner_id: str, run_id: str) -> dict[str, Any]:
        run = self._repo.get_run(owner_id, run_id)
        if run is None:
            raise AnalysisNotFoundError(f"Experiment run '{run_id}' not found.")
        artifacts = self._repo.list_artifacts_for_job(owner_id, run["execution_job_id"])
        # Never expose raw local filesystem paths; preserve storage_uri + checksum metadata
        safe_artifacts = [
            {
                "id": a["id"],
                "execution_job_id": a["job_id"],
                "experiment_id": run["experiment_id"],
                "run_id": run["id"],
                "relative_path": a["relative_path"],
                "artifact_type": a["artifact_type"],
                "size_bytes": a["size_bytes"],
                "sha256": a["sha256"],
                "media_type": a["media_type"],
                "storage_uri": a["storage_uri"],
                "created_at": a["created_at"],
            }
            for a in artifacts
        ]
        return {
            "run_id": run["id"],
            "experiment_id": run["experiment_id"],
            "execution_job_id": run["execution_job_id"],
            "artifacts": safe_artifacts,
        }
