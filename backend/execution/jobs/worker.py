"""Separate background ExecutionWorker that stages snapshots, prepares images, runs containers, and cleans up."""

from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from pathlib import Path
from typing import Any

from adapters.persistence.postgres_execution import PostgresExecutionRepository
from execution.jobs.eligibility import _verify_code_snapshot_integrity
from execution.jobs.job_manager import default_sandbox_executor
from execution.jobs.job_queue import ExecutionJobQueue
from execution.sandbox.artifact_collector import collect_sandbox_artifacts
from execution.sandbox.base import SandboxExecutor, SandboxMount, SandboxSpec
from execution.sandbox.dataset_mounter import stage_verified_dataset_for_job
from execution.sandbox.docker_executor import SandboxRuntimeUnavailableError
from execution.sandbox.environment_preparer import prepare_execution_environment
from execution.sandbox.log_collector import BoundedLogCollector, redact_sensitive_text
from execution.sandbox.synthetic_harness import HARNESS_SOURCE, SYNTHETIC_ENTRY_POINT, is_synthetic_request
from research_core.config import PlatformSettings
from research_core.schemas.execution import ExecutionRequestConfig, SandboxSecurityPolicy
from research_core.storage.base import DatasetStore, ExperimentArtifactStore


def _stage_verified_code_snapshot(files_snapshot: dict[str, str], code_dir: Path) -> None:
    root = Path(code_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    for rel_path, content in sorted(files_snapshot.items()):
        target = (root / rel_path).resolve()
        if not target.is_relative_to(root):
            raise ValueError(f"Unsafe snapshot file path '{rel_path}'.")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(content), encoding="utf-8")


class ExecutionWorker:
    """Dedicated execution worker process; never called inline from FastAPI request handlers."""

    def __init__(
        self,
        *,
        repository: PostgresExecutionRepository | None = None,
        executor: SandboxExecutor | None = None,
        settings: PlatformSettings | None = None,
        dataset_store: DatasetStore | None = None,
        artifact_store: ExperimentArtifactStore | None = None,
        worker_id: str | None = None,
    ) -> None:
        self._repo = repository or PostgresExecutionRepository()
        self._queue = ExecutionJobQueue(self._repo)
        self._settings = settings or PlatformSettings.from_env()
        self._executor = executor or default_sandbox_executor(self._settings)
        self._dataset_store = dataset_store
        self._artifact_store = artifact_store
        self.worker_id = worker_id or f"worker-{uuid.uuid4().hex[:8]}"

    def run_once(self) -> dict[str, Any] | None:
        if not self._settings.sandbox.enabled:
            return None
        claimed = self._queue.claim_next(self.worker_id)
        if claimed is None:
            return None
        return self.process_job(claimed)

    def run_loop(
        self,
        *,
        poll_interval_seconds: float = 2.0,
        max_jobs: int | None = None,
        stale_after_seconds: int = 120,
    ) -> int:
        processed = 0
        while max_jobs is None or processed < max_jobs:
            self._queue.recover_stale(stale_after_seconds=stale_after_seconds)
            result = self.run_once()
            if result is None:
                time.sleep(max(0.05, poll_interval_seconds))
                continue
            processed += 1
        return processed

    def process_job(self, job: dict[str, Any]) -> dict[str, Any]:
        job_id = job["id"]
        owner_id = job["owner_id"]
        project_id = job["project_id"]
        policy = SandboxSecurityPolicy.model_validate(job["resource_policy"])
        req_cfg = ExecutionRequestConfig.model_validate(job["execution_config"])
        staging_root = (
            Path(self._settings.storage.experiment_artifacts_dir).expanduser().resolve()
            / "_staging"
            / owner_id
            / project_id
            / job_id
        )
        code_dir = staging_root / "code"
        data_dir = staging_root / "data"
        output_dir = staging_root / "output"

        log_collector = BoundedLogCollector(
            max_bytes=policy.max_log_bytes,
            extra_sensitive_values=[
                os.environ.get("DATABASE_URL", ""),
                os.environ.get("GEMINI_API_KEY", ""),
                os.environ.get("TAVILY_API_KEY", ""),
            ],
        )
        sandbox_id: str | None = None

        try:
            if not self._settings.sandbox.enabled:
                raise SandboxRuntimeUnavailableError(
                    "Sandbox execution is disabled by configuration (SANDBOX_EXECUTION_ENABLED=false)."
                )
            code_version = self._repo.get_code_version(
                owner_id,
                job["code_project_id"],
                version_id=job["code_generation_version_id"],
            )
            synthetic = is_synthetic_request(req_cfg)
            dataset_version = (
                self._repo.get_dataset_version(owner_id, job["dataset_version_id"])
                if job.get("dataset_version_id")
                else None
            )
            dataset_split = (
                self._repo.get_dataset_split(owner_id, job["dataset_split_id"])
                if job.get("dataset_split_id")
                else None
            )
            environment = self._repo.get_environment(owner_id, job["environment_id"])

            if not all([code_version, environment]):
                raise ValueError("Missing approved execution dependency snapshot during worker preparation.")
            if not synthetic and not all([dataset_version, dataset_split]):
                raise ValueError("Missing approved dataset/split snapshot during training worker preparation.")

            _verify_code_snapshot_integrity(code_version, None if synthetic else req_cfg.entry_point)
            _stage_verified_code_snapshot(code_version["files_snapshot"], code_dir)
            output_dir.mkdir(parents=True, exist_ok=True)
            if synthetic:
                # The app's own check script, added beside the verified snapshot; data_dir stays empty.
                harness_path = code_dir / SYNTHETIC_ENTRY_POINT
                harness_path.parent.mkdir(parents=True, exist_ok=True)
                harness_path.write_text(HARNESS_SOURCE, encoding="utf-8")
                data_dir.mkdir(parents=True, exist_ok=True)
            elif dataset_version is not None and dataset_split is not None:
                stage_verified_dataset_for_job(
                    dataset_version=dataset_version,
                    dataset_split=dataset_split,
                    staging_dir=data_dir,
                    dataset_store=self._dataset_store,
                )
            else:
                data_dir.mkdir(parents=True, exist_ok=True)
            dataset_mount = SandboxMount(host_path=data_dir, container_path="/workspace/data", read_only=True)

            # Controlled image build / cache reuse BEFORE network-disabled execution starts
            from execution.sandbox.environment_preparer import compute_environment_cache_key, parse_approved_requirements, resolve_approved_base_image

            req_txt = str((code_version.get("files_snapshot") or {}).get("requirements.txt") or "")
            approved_deps = parse_approved_requirements(req_txt, dependency_policy=req_cfg.dependency_policy)
            base_image = resolve_approved_base_image(
                framework=job["framework"],
                gpu_requested=req_cfg.gpu_requested,
            )
            dep_hash = compute_environment_cache_key(
                environment_id=environment["id"],
                base_image=base_image,
                approved_packages=approved_deps,
            )
            cached = self._repo.get_cached_image(environment["id"], dep_hash)
            prep = prepare_execution_environment(
                executor=self._executor,
                environment=environment,
                framework=job["framework"],
                requirements_txt=req_txt,
                dependency_policy=req_cfg.dependency_policy,
                gpu_requested=req_cfg.gpu_requested,
                cached_image=cached,
            )
            if not prep["cache_hit"]:
                self._repo.save_cached_image({
                    "owner_id": owner_id,
                    "environment_id": environment["id"],
                    "framework": job["framework"],
                    "base_image": prep["base_image"],
                    "dependency_hash": prep["dependency_hash"],
                    "image_tag": prep["image_tag"],
                    "image_digest": prep["image_digest"],
                    "dependency_lock": prep["dependency_lock"],
                })
            log_collector.append("env_prep", prep["prep_log"])
            self._queue.heartbeat(job_id, self.worker_id)

            # Respect cancellation queued before container launch
            latest = self._repo.get_job_internal(job_id)
            if latest and latest["status"] == "cancelling":
                self._repo.append_log_entries(
                    job_id=job_id, project_id=project_id, owner_id=owner_id, entries=log_collector.entries
                )
                return self._queue.transition(
                    job_id,
                    to_status="cancelled",
                    message="Job cancelled before sandbox launch.",
                    fields={"failure_category": "user_cancelled"},
                )

            spec = SandboxSpec(
                job_id=job_id,
                image_ref=prep["image_tag"],
                command=("python", f"/workspace/code/{req_cfg.entry_point}"),
                working_dir="/workspace/code",
                code_mount=SandboxMount(host_path=code_dir, container_path="/workspace/code", read_only=True),
                dataset_mount=dataset_mount,
                output_mount=SandboxMount(host_path=output_dir, container_path="/workspace/output", read_only=False),
                env_vars={
                    "PYTHONUNBUFFERED": "1",
                    # Run a file such as src/training/trainer.py directly and still import "src.…".
                    "PYTHONPATH": "/workspace/code",
                    "TOPICDOC_JOB_ID": job_id,
                    "TOPICDOC_EXECUTION_TYPE": "synthetic" if synthetic else "training",
                    "TOPICDOC_SEED": str(req_cfg.seed),
                    "TOPICDOC_BATCH_SIZE": str(req_cfg.batch_size),
                    "TOPICDOC_EPOCH_LIMIT": str(req_cfg.epoch_limit),
                    "TOPICDOC_LEARNING_RATE": str((req_cfg.training_config or {}).get("learning_rate") or ""),
                    "TOPICDOC_OPTIMIZER": str((req_cfg.training_config or {}).get("optimizer") or ""),
                    "TOPICDOC_DATASET_DIR": "/workspace/data",
                    "TOPICDOC_OUTPUT_DIR": "/workspace/output",
                },
                security_policy=policy,
                gpu_enabled=bool(req_cfg.gpu_requested),
            )
            sandbox_id = self._executor.create_sandbox(spec)
            self._queue.transition(
                job_id,
                to_status="running",
                message="Sandbox created and workload started.",
                details={"image_tag": prep["image_tag"], "image_digest": prep["image_digest"]},
                fields={"sandbox_id": sandbox_id},
            )

            samples: list[dict[str, Any]] = []

            def _is_cancelled() -> bool:
                self._queue.heartbeat(job_id, self.worker_id)
                cur = self._repo.get_job_internal(job_id)
                return bool(cur and cur["status"] == "cancelling")

            def _on_log(stream: str, text: str) -> None:
                log_collector.append(stream, text)

            def _on_sample(sample: dict[str, Any]) -> None:
                samples.append(sample)

            run_result = self._executor.run_sandbox(
                sandbox_id=sandbox_id,
                spec=spec,
                is_cancelled=_is_cancelled,
                on_log_chunk=_on_log,
                on_resource_sample=_on_sample,
            )

            all_samples = list(run_result.resource_samples or samples)
            self._repo.save_resource_samples(
                job_id=job_id, project_id=project_id, owner_id=owner_id, samples=all_samples
            )
            self._repo.append_log_entries(
                job_id=job_id, project_id=project_id, owner_id=owner_id, entries=log_collector.entries
            )

            artifacts = collect_sandbox_artifacts(
                output_dir=output_dir,
                owner_id=owner_id,
                project_id=project_id,
                job_id=job_id,
                artifact_store=self._artifact_store,
                max_files=policy.max_output_files,
                max_total_bytes=policy.max_output_bytes,
            )
            saved_artifacts = self._repo.save_artifacts(artifacts)

            output_manifest = {
                "artifact_count": len(saved_artifacts),
                "total_output_bytes": sum(a["size_bytes"] for a in saved_artifacts),
                "log_truncated": log_collector.truncated,
                "artifacts": [
                    {
                        "id": a["id"],
                        "relative_path": a["relative_path"],
                        "artifact_type": a["artifact_type"],
                        "sha256": a["sha256"],
                        "size_bytes": a["size_bytes"],
                    }
                    for a in saved_artifacts
                ],
                "image_tag": prep["image_tag"],
                "image_digest": prep["image_digest"],
            }

            final_status = run_result.status
            if final_status not in {"succeeded", "failed", "timed_out", "cancelled"}:
                final_status = "failed"
            error_summary = run_result.error_summary
            if synthetic and final_status == "failed":
                # The quick check writes the real reason; show it instead of "exited with code 1".
                try:
                    report = json.loads((output_dir / "synthetic_validation.json").read_text(encoding="utf-8"))
                    if report.get("error"):
                        error_summary = f"Quick test failed: {str(report['error'])[:450]}"
                except (OSError, ValueError):
                    pass

            return self._queue.transition(
                job_id,
                to_status=final_status,
                message=f"Execution finished with status '{final_status}'.",
                details={"exit_code": run_result.exit_code, "artifact_count": len(saved_artifacts)},
                fields={
                    "exit_code": run_result.exit_code,
                    "duration_seconds": run_result.duration_seconds,
                    "failure_category": run_result.failure_category,
                    "error_summary": error_summary,
                    "output_manifest": output_manifest,
                },
            )
        except SandboxRuntimeUnavailableError as exc:
            sanitized, _ = redact_sensitive_text(str(exc))
            log_collector.append("system", sanitized)
            self._repo.append_log_entries(
                job_id=job_id, project_id=project_id, owner_id=owner_id, entries=log_collector.entries
            )
            return self._queue.transition(
                job_id,
                to_status="failed",
                message="Sandbox runtime unavailable during worker execution.",
                fields={
                    "failure_category": "runtime_unavailable",
                    "error_summary": sanitized[:500],
                },
            )
        except Exception as exc:
            sanitized, _ = redact_sensitive_text(str(exc))
            log_collector.append("system", f"Execution worker failure: {sanitized}")
            self._repo.append_log_entries(
                job_id=job_id, project_id=project_id, owner_id=owner_id, entries=log_collector.entries
            )
            failure_cat = "internal_error"
            exc_name = type(exc).__name__
            if "ArtifactCollection" in exc_name:
                failure_cat = "artifact_collection_failed"
            elif "SecurityPolicy" in exc_name or "StorageSecurity" in exc_name:
                failure_cat = "security_policy_rejected"
            elif "prepare" in sanitized.lower():
                failure_cat = "environment_build_failed"
            return self._queue.transition(
                job_id,
                to_status="failed",
                message="Execution failed inside worker.",
                fields={
                    "failure_category": failure_cat,
                    "error_summary": sanitized[:500],
                },
            )
        finally:
            try:
                self._executor.cleanup_sandbox(sandbox_id)
            except Exception:
                pass
            if staging_root.exists():
                shutil.rmtree(staging_root, ignore_errors=True)


if __name__ == "__main__":
    import argparse
    import logging

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(description="Run standalone Ideoscribe ExecutionWorker.")
    parser.add_argument("--once", action="store_true", help="Process at most one queued job and exit.")
    parser.add_argument("--poll-interval", type=float, default=2.0, help="Seconds between queue polls.")
    parser.add_argument("--max-jobs", type=int, default=None, help="Maximum jobs to process before exiting.")
    args = parser.parse_args()
    worker = ExecutionWorker()
    if args.once:
        res = worker.run_once()
        print("processed" if res else "idle", res["id"] if res else "")
    else:
        worker.run_loop(poll_interval_seconds=args.poll_interval, max_jobs=args.max_jobs)
