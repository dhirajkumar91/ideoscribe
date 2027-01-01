"""Owner-scoped Phase 7 Experiment Tracking, Reproducibility, Metrics, Lineage, and Comparison API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from adapters.persistence.postgres_execution import PostgresExecutionRepository
from adapters.persistence.postgres_experiment_tracking import PostgresExperimentTrackingRepository
from api.client_identity import required_client_id
from api.schemas.experiment_tracking import (
    CancelRunRequest,
    ConfigVersionCreateInput,
    ExperimentCompareInput,
    ExperimentCreateInput,
    ExperimentLineageInput,
    ExperimentMetricInput,
    ExperimentRunSubmitInput,
    ExperimentUpdateInput,
    RetryRunRequest,
)
from execution.jobs import ExecutionEligibilityError, ExecutionJobManager
from execution.sandbox import SandboxRuntimeUnavailableError, SecurityPolicyViolationError, redact_sensitive_text
from research_core.exceptions import AnalysisNotFoundError, DocumentValidationError, ResearchInputValidationError
from research_core.ownership import OwnershipViolationError
from research_core.services.experiment_tracking import ExperimentRegistry
from research_core.storage.base import StorageSecurityError

router = APIRouter()


def _repository() -> PostgresExperimentTrackingRepository:
    return PostgresExperimentTrackingRepository()


def _registry() -> ExperimentRegistry:
    repo = _repository()
    exec_mgr = ExecutionJobManager(repository=PostgresExecutionRepository(session_factory=repo._session_factory))
    return ExperimentRegistry(repo, execution_manager=exec_mgr)


def _safe_error(exc: Exception) -> str:
    cleaned, _ = redact_sensitive_text(str(exc))
    return cleaned[:400]


def _handle_err(exc: Exception) -> HTTPException:
    if isinstance(exc, AnalysisNotFoundError):
        return HTTPException(status_code=404, detail=_safe_error(exc))
    if isinstance(exc, OwnershipViolationError):
        return HTTPException(status_code=403, detail=_safe_error(exc))
    if isinstance(exc, SandboxRuntimeUnavailableError):
        return HTTPException(status_code=503, detail=_safe_error(exc))
    if isinstance(
        exc,
        (
            ExecutionEligibilityError,
            ResearchInputValidationError,
            DocumentValidationError,
            StorageSecurityError,
            SecurityPolicyViolationError,
        ),
    ):
        return HTTPException(status_code=422, detail=_safe_error(exc))
    return HTTPException(status_code=500, detail="Unexpected experiment tracking failure.")


# ---- Experiments ----
@router.post("/projects/{project_id}/experiments")
def create_experiment(
    project_id: str,
    body: ExperimentCreateInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().experiments.create_experiment(owner_id=owner_id, project_id=project_id, payload=body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/projects/{project_id}/experiments")
def list_project_experiments(
    project_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return {"project_id": project_id, "experiments": _registry().experiments.list_experiments(owner_id, project_id)}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/experiments/{experiment_id}")
def get_experiment(
    experiment_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().experiments.get_experiment(owner_id, experiment_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.patch("/experiments/{experiment_id}")
def update_experiment(
    experiment_id: str,
    body: ExperimentUpdateInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().experiments.update_experiment(owner_id=owner_id, experiment_id=experiment_id, payload=body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/experiments/{experiment_id}/archive")
def archive_experiment(
    experiment_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().experiments.archive_experiment(owner_id, experiment_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


# ---- Configuration versions (append-only immutable snapshots) ----
@router.post("/experiments/{experiment_id}/configurations")
def create_experiment_configuration(
    experiment_id: str,
    body: ConfigVersionCreateInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().experiments.create_configuration_version(
            owner_id=owner_id, experiment_id=experiment_id, payload=body
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/experiments/{experiment_id}/configurations")
def list_experiment_configurations(
    experiment_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return {"experiment_id": experiment_id, "configurations": _registry().experiments.list_configurations(owner_id, experiment_id)}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/experiments/{experiment_id}/configurations/{version_id}")
def get_experiment_configuration(
    experiment_id: str,
    version_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().experiments.get_configuration(owner_id, experiment_id, version_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/experiments/{experiment_id}/configurations/{version_id}/diff")
def diff_experiment_configuration(
    experiment_id: str,
    version_id: str,
    against_version_id: str | None = Query(default=None),
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().experiments.diff_configuration(
            owner_id=owner_id,
            experiment_id=experiment_id,
            version_id=version_id,
            against_version_id=against_version_id,
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


# ---- Runs ----
@router.post("/experiments/{experiment_id}/runs")
def submit_experiment_run(
    experiment_id: str,
    body: ExperimentRunSubmitInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().runs.submit_run(owner_id=owner_id, experiment_id=experiment_id, payload=body)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/experiments/{experiment_id}/runs")
def list_experiment_runs(
    experiment_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return {"experiment_id": experiment_id, "runs": _registry().runs.list_runs(owner_id, experiment_id)}
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/experiment-runs/{run_id}")
def get_experiment_run(
    run_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().runs.get_run(owner_id, run_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/experiment-runs/{run_id}/cancel")
def cancel_experiment_run(
    run_id: str,
    body: CancelRunRequest = CancelRunRequest(),
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().runs.cancel_run(owner_id, run_id, reason=body.reason)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/experiment-runs/{run_id}/retry")
def retry_experiment_run(
    run_id: str,
    body: RetryRunRequest = RetryRunRequest(),
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().runs.retry_run(owner_id=owner_id, run_id=run_id, gpu_confirmed=body.gpu_confirmed)
    except Exception as exc:
        raise _handle_err(exc) from exc


# ---- Metrics ----
@router.get("/experiments/{experiment_id}/metrics")
def list_experiment_metrics(
    experiment_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().metrics.list_experiment_metrics(owner_id, experiment_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/experiment-runs/{run_id}/metrics")
def list_run_metrics(
    run_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().metrics.list_run_metrics(owner_id, run_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/experiment-runs/{run_id}/metrics")
def record_run_metric(
    run_id: str,
    body: ExperimentMetricInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().metrics.record_metric(owner_id=owner_id, run_id=run_id, payload=body)
    except Exception as exc:
        raise _handle_err(exc) from exc


# ---- Artifacts & Reproducibility ----
@router.get("/experiment-runs/{run_id}/artifacts")
def list_run_artifacts(
    run_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().artifacts.list_run_artifacts(owner_id, run_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/experiment-runs/{run_id}/artifacts/{artifact_id}/download")
def download_run_artifact(
    run_id: str,
    artifact_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        repo = _repository()
        run = repo.get_run(owner_id, run_id)
        if run is None:
            raise AnalysisNotFoundError(f"Experiment run '{run_id}' not found.")
        exec_mgr = ExecutionJobManager(repository=PostgresExecutionRepository(session_factory=repo._session_factory))
        downloaded = exec_mgr.download_artifact(owner_id, run["execution_job_id"], artifact_id)
        return Response(
            content=downloaded["content"],
            media_type=downloaded["media_type"],
            headers={
                "Content-Disposition": f'attachment; filename="{downloaded["filename"]}"',
                "X-Artifact-SHA256": downloaded["sha256"],
            },
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.get("/experiment-runs/{run_id}/reproducibility")
def get_run_reproducibility(
    run_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().runs.get_reproducibility(owner_id, run_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/experiment-runs/{run_id}/verify-reproducibility")
def verify_run_reproducibility(
    run_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().runs.verify_reproducibility(owner_id, run_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


# ---- Lineage & Comparison ----
@router.get("/experiments/{experiment_id}/lineage")
def get_experiment_lineage(
    experiment_id: str,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().lineage.list_lineage(owner_id, experiment_id)
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/experiments/{experiment_id}/lineage")
def add_experiment_lineage(
    experiment_id: str,
    body: ExperimentLineageInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().lineage.add_lineage_edge(
            owner_id=owner_id, child_experiment_id=experiment_id, payload=body
        )
    except Exception as exc:
        raise _handle_err(exc) from exc


@router.post("/experiments/compare")
def compare_experiments(
    body: ExperimentCompareInput,
    owner_id: str = Depends(required_client_id),
):
    try:
        return _registry().experiments.compare_experiments(owner_id, body)
    except Exception as exc:
        raise _handle_err(exc) from exc
