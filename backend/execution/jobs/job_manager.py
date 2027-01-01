"""Owner-scoped ExecutionJobManager orchestrating submission, cancellation, retries, and telemetry queries."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from adapters.persistence.postgres_execution import PostgresExecutionRepository
from execution.jobs.eligibility import validate_execution_eligibility
from execution.monitoring.resource_monitor import snapshot_resources
from execution.sandbox.base import SandboxExecutor
from execution.sandbox.docker_executor import DockerSandboxExecutor
from research_core.config import PlatformSettings
from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.schemas.execution import ExecutionRequestConfig


def default_sandbox_executor(settings: PlatformSettings | None = None) -> DockerSandboxExecutor:
    cfg = settings or PlatformSettings.from_env()
    staging_root = Path(cfg.storage.experiment_artifacts_dir).expanduser().resolve() / "_staging"
    allowed_roots = [
        Path(cfg.storage.models_dir).expanduser().resolve(),
        Path(cfg.storage.datasets_dir).expanduser().resolve(),
        Path(cfg.storage.experiment_artifacts_dir).expanduser().resolve(),
        staging_root,
    ]
    return DockerSandboxExecutor(allowed_roots=allowed_roots)


class ExecutionJobManager:
    """API-facing job lifecycle manager; never executes researcher code inside the web process."""

    def __init__(
        self,
        repository: PostgresExecutionRepository | None = None,
        *,
        executor: SandboxExecutor | None = None,
        settings: PlatformSettings | None = None,
    ) -> None:
        self._repo = repository or PostgresExecutionRepository()
        self._settings = settings or PlatformSettings.from_env()
        self._executor = executor or default_sandbox_executor(self._settings)

    def submit_job(
        self,
        *,
        owner_id: str,
        code_project_id: str,
        request: ExecutionRequestConfig,
        capabilities: dict[str, Any] | None = None,
        retried_from_job_id: str | None = None,
    ) -> dict[str, Any]:
        eligible = validate_execution_eligibility(
            repo=self._repo,
            owner_id=owner_id,
            code_project_id=code_project_id,
            request=request,
            executor=self._executor,
            capabilities=capabilities,
        )
        cp = eligible["code_project"]
        policy = eligible["security_policy"]
        req_payload = request.model_dump(mode="json")
        req_payload["code_generation_version_id"] = eligible["code_version"]["id"]
        req_payload["architecture_version_id"] = eligible["architecture_version"]["id"]
        # None for the synthetic check, which runs without a dataset.
        dataset_ver_id = (eligible.get("dataset_version") or {}).get("id")
        dataset_split_id = (eligible.get("dataset_split") or {}).get("id")
        req_payload["dataset_version_id"] = dataset_ver_id
        req_payload["dataset_split_id"] = dataset_split_id

        msg = "Execution job queued after eligibility verification."
        if retried_from_job_id:
            msg = f"Retry execution job queued from prior job '{retried_from_job_id}'."

        return self._repo.create_job(
            {
                "owner_id": owner_id,
                "project_id": cp["project_id"],
                "code_project_id": cp["id"],
                "code_generation_version_id": eligible["code_version"]["id"],
                "architecture_version_id": eligible["architecture_version"]["id"],
                "dataset_version_id": dataset_ver_id,
                "dataset_split_id": dataset_split_id,
                "methodology_id": eligible["methodology"]["id"],
                "environment_id": eligible["environment"]["id"],
                "retried_from_job_id": retried_from_job_id,
                "framework": eligible["provenance"]["framework"],
                "status": "queued",
                "execution_config": req_payload,
                "resource_policy": policy.model_dump(mode="json"),
                "execution_provenance": eligible["provenance"],
            },
            initial_event_message=msg,
        )

    def get_job(self, owner_id: str, execution_id: str) -> dict[str, Any]:
        job = self._repo.get_job(owner_id, execution_id)
        if job is None:
            raise AnalysisNotFoundError(f"Execution job '{execution_id}' not found.")
        return job

    def list_project_jobs(self, owner_id: str, project_id_or_external: str) -> list[dict[str, Any]]:
        proj = self._repo.resolve_project(owner_id, project_id_or_external)
        if proj is None:
            raise AnalysisNotFoundError(f"Research project '{project_id_or_external}' not found.")
        return self._repo.list_jobs(owner_id, proj["id"])

    def cancel_job(
        self,
        owner_id: str,
        execution_id: str,
        *,
        reason: str = "Cancelled by researcher",
    ) -> dict[str, Any]:
        job = self.get_job(owner_id, execution_id)
        status = job["status"]
        if status in {"succeeded", "failed", "timed_out", "cancelled", "rejected"}:
            return job
        if status == "queued":
            return self._repo.transition_job(
                execution_id,
                owner_id=owner_id,
                to_status="cancelled",
                message="Queued job cancelled prior to worker claim.",
                fields={"cancellation_reason": reason, "failure_category": "user_cancelled"},
            )
        if status in {"preparing", "running"}:
            updated = self._repo.transition_job(
                execution_id,
                owner_id=owner_id,
                to_status="cancelling",
                message="Cancellation requested; signalling sandbox runtime.",
                fields={"cancellation_reason": reason},
            )
            if job.get("sandbox_id"):
                try:
                    self._executor.cancel_sandbox(job["sandbox_id"])
                except Exception:
                    pass
            return updated
        return job

    def retry_job(
        self,
        owner_id: str,
        execution_id: str,
        *,
        gpu_confirmed: bool | None = None,
        capabilities: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        prior = self.get_job(owner_id, execution_id)
        if prior["status"] not in {"failed", "timed_out", "cancelled", "worker_interrupted"}:
            raise ResearchInputValidationError(
                f"Cannot retry job in status '{prior['status']}'; only terminal failed/cancelled/timed_out jobs can be retried."
            )
        cfg = ExecutionRequestConfig.model_validate(prior["execution_config"])
        if gpu_confirmed is not None:
            cfg = cfg.model_copy(update={"gpu_confirmed": bool(gpu_confirmed)})
        return self.submit_job(
            owner_id=owner_id,
            code_project_id=prior["code_project_id"],
            request=cfg,
            capabilities=capabilities,
            retried_from_job_id=prior["id"],
        )

    def list_logs(
        self,
        owner_id: str,
        execution_id: str,
        *,
        after_seq: int = 0,
        limit: int = 100,
    ) -> dict[str, Any]:
        job = self.get_job(owner_id, execution_id)
        entries = self._repo.list_logs(owner_id, job["id"], after_seq=after_seq, limit=limit)
        next_seq = entries[-1]["seq"] if entries else after_seq
        return {"execution_id": job["id"], "entries": entries, "next_after_seq": next_seq}

    def list_events(self, owner_id: str, execution_id: str) -> list[dict[str, Any]]:
        job = self.get_job(owner_id, execution_id)
        return self._repo.list_events(owner_id, job["id"])

    def list_artifacts(self, owner_id: str, execution_id: str) -> dict[str, Any]:
        job = self.get_job(owner_id, execution_id)
        artifacts = self._repo.list_artifacts(owner_id, job["id"])
        samples = self._repo.list_resource_samples(owner_id, job["id"])
        return {"execution_id": job["id"], "artifacts": artifacts, "resource_samples": samples}

    def download_artifact(self, owner_id: str, execution_id: str, artifact_id: str) -> dict[str, Any]:
        """Return verified binary bytes and safe download metadata for an owner-scoped artifact."""
        import hashlib
        from adapters.storage.local_stores import LocalExperimentArtifactStore
        from research_core.storage.base import StorageSecurityError, StoredObjectRef

        job = self.get_job(owner_id, execution_id)
        artifact = self._repo.get_artifact(owner_id, job["id"], artifact_id)
        if artifact is None:
            raise AnalysisNotFoundError(f"Artifact '{artifact_id}' not found on execution '{execution_id}'.")

        storage_uri = str(artifact.get("storage_uri") or "")
        prefix = "local://experiment_artifact/"
        if not storage_uri.startswith(prefix):
            raise StorageSecurityError("Artifact storage_uri must reference platform ExperimentArtifactStore.")
        rel_path = storage_uri[len(prefix):]
        parts = rel_path.split("/")
        if len(parts) != 4:
            raise StorageSecurityError("Malformed stored artifact reference.")

        ref = StoredObjectRef(
            object_id=parts[2],
            kind="experiment_artifact",
            owner_id=owner_id,
            project_id=job["project_id"],
            relative_path=rel_path,
            filename=parts[3],
            sha256=artifact["sha256"],
            size_bytes=int(artifact["size_bytes"]),
            storage_uri=storage_uri,
            content_type=artifact.get("media_type") or "application/octet-stream",
        )
        store = LocalExperimentArtifactStore(self._settings.storage.experiment_artifacts_dir)
        raw = store.get_artifact(ref)
        if hashlib.sha256(raw).hexdigest() != artifact["sha256"]:
            raise StorageSecurityError("Artifact SHA-256 checksum verification failed.")

        safe_name = Path(str(artifact.get("relative_path") or "artifact")).name
        return {
            "filename": safe_name,
            "media_type": artifact.get("media_type") or "application/octet-stream",
            "sha256": artifact["sha256"],
            "content": raw,
        }

    def get_capabilities(self) -> dict[str, Any]:
        return self._executor.detect_capabilities()

    def get_resources(self) -> dict[str, Any]:
        return {"host": snapshot_resources(), "runtime_capabilities": self._executor.detect_capabilities()}
