"""Dispatcher bridging ChatRoute.EXECUTION to the existing Phase 6/7 execution infrastructure."""

from __future__ import annotations

import logging
from typing import Any, Iterator

from api.schemas.execution import SubmitExecutionRequest
from execution.jobs import ExecutionEligibilityError, ExecutionJobManager
from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.ownership import OwnershipViolationError

from .telemetry import ChatPerformanceTracker

logger = logging.getLogger(__name__)


class ChatExecutionDispatcher:
    """Safely inspect or submit sandboxed training/evaluation jobs without inline execution."""

    def __init__(
        self,
        *,
        job_manager_factory: Any | None = None,
        code_repo_factory: Any | None = None,
        experiment_repo_factory: Any | None = None,
    ) -> None:
        self._job_manager_factory = job_manager_factory
        self._code_repo_factory = code_repo_factory
        self._experiment_repo_factory = experiment_repo_factory

    def _job_manager(self) -> ExecutionJobManager:
        if self._job_manager_factory is not None:
            return self._job_manager_factory()
        from adapters.persistence.postgres_execution import PostgresExecutionRepository

        return ExecutionJobManager(repository=PostgresExecutionRepository())

    def _code_repo(self):
        if self._code_repo_factory is not None:
            return self._code_repo_factory()
        from adapters.persistence.postgres_code_workspace import PostgresCodeWorkspaceRepository

        return PostgresCodeWorkspaceRepository()

    def _experiment_repo(self):
        if self._experiment_repo_factory is not None:
            return self._experiment_repo_factory()
        from adapters.persistence.postgres_experiment_tracking import PostgresExperimentRepository

        return PostgresExperimentRepository()

    def _environment_id(self, owner_id: str, project_id: str, explicit_env_id: str | None = None) -> str | None:
        if explicit_env_id:
            return explicit_env_id
        try:
            from execution.environments import ResearchEnvironmentService

            envs = ResearchEnvironmentService().list_environments(owner_id=owner_id, project_id=project_id)
            for env in envs:
                if env.get("validation_status") in {"passed", "valid", "warnings"} or env.get("id"):
                    return str(env["id"])
        except Exception:  # noqa: BLE001
            pass
        return None

    def stream(
        self,
        message: str,
        *,
        owner_id: str,
        project: dict[str, Any] | None,
        selected_code_project_id: str | None = None,
        selected_experiment_id: str | None = None,
        selected_environment_id: str | None = None,
        entry_point: str = "src/training/trainer.py",
        tracker: ChatPerformanceTracker | None = None,
    ) -> Iterator[dict[str, Any]]:
        yield {
            "event": "agent_status",
            "data": {"status": "Checking sandbox execution environment...", "route": "execution"},
        }
        if tracker is not None:
            tracker.mark("llm_request_started")

        if project is None:
            msg = (
                "Experiment and training execution require a project workspace context. "
                "Open a project with generated, approved code and select your target code project or experiment."
            )
            if tracker is not None:
                tracker.mark("llm_first_token")
                tracker.mark("llm_completed")
            yield {"event": "message_delta", "data": {"content": msg}}
            yield {"event": "message_complete", "data": {"content": msg, "status": "completed", "route": "execution"}}
            return

        project_id = project["id"]
        manager = self._job_manager()

        # Submit directly when an approved code project is explicitly targeted in UI context.
        if selected_code_project_id:
            env_id = self._environment_id(owner_id, project_id, selected_environment_id)
            if not env_id:
                msg = (
                    f"Code project `{selected_code_project_id}` is selected, but no validated Research Environment "
                    "was found for this project. Detect and save an environment first before launching sandbox execution."
                )
                if tracker is not None:
                    tracker.mark("llm_first_token")
                    tracker.mark("llm_completed")
                yield {"event": "message_delta", "data": {"content": msg}}
                yield {"event": "message_complete", "data": {"content": msg, "status": "completed", "route": "execution"}}
                return
            try:
                job = manager.submit_job(
                    owner_id=owner_id,
                    code_project_id=selected_code_project_id,
                    request=SubmitExecutionRequest(environment_id=env_id, entry_point=entry_point),
                )
                if tracker is not None:
                    tracker.db_query_count += 2
                    tracker.mark("llm_first_token")
                    tracker.mark("llm_completed")
                text = (
                    f"Submitted sandbox execution job `{job['id']}` (`{job.get('status', 'queued')}`) "
                    f"for code project `{selected_code_project_id}` (environment `{env_id}`). "
                    "Monitor live logs and artifacts in the Experiments & Execution workspace."
                )
                yield {"event": "tool_result", "data": {"tool": "execution_submit", "status": "completed", "job_id": job["id"]}}
                yield {"event": "message_delta", "data": {"content": text}}
                yield {"event": "message_complete", "data": {"content": text, "status": "completed", "route": "execution", "task_id": job["id"]}}
                return
            except (ExecutionEligibilityError, AnalysisNotFoundError, OwnershipViolationError, ResearchInputValidationError) as exc:
                text = f"Could not start sandbox execution for code project `{selected_code_project_id}`: {exc}"
                if tracker is not None:
                    tracker.error_category = type(exc).__name__
                    tracker.mark("llm_first_token")
                    tracker.mark("llm_completed")
                yield {"event": "message_delta", "data": {"content": text}}
                yield {"event": "message_complete", "data": {"content": text, "status": "completed", "route": "execution"}}
                return
            except Exception as exc:  # noqa: BLE001
                logger.warning("Execution submission failed safely: %s", type(exc).__name__)
                text = f"Execution service could not queue the job right now: {exc}"
                if tracker is not None:
                    tracker.error_category = type(exc).__name__
                    tracker.mark("llm_first_token")
                    tracker.mark("llm_completed")
                yield {"event": "message_delta", "data": {"content": text}}
                yield {"event": "message_complete", "data": {"content": text, "status": "completed", "route": "execution"}}
                return

        # Otherwise gather lightweight execution & experiment overview so the researcher can trigger cleanly.
        try:
            jobs = manager.list_project_jobs(owner_id, project_id)
            code_projects = self._code_repo().list_code_projects(owner_id, project_id)
            experiments = self._experiment_repo().list_experiments(owner_id, project_id)
            if tracker is not None:
                tracker.db_query_count += 3
        except Exception as exc:  # noqa: BLE001
            logger.warning("Execution discovery failed: %s", type(exc).__name__)
            jobs, code_projects, experiments = [], [], []

        if tracker is not None:
            tracker.mark("llm_first_token")
            tracker.mark("llm_completed")

        lines = [f"Execution Workspace Status for **{project.get('name', 'Project')}**:"]
        if experiments:
            lines.append(f"- Configured experiments: {len(experiments)} (latest: `{experiments[0].get('name', experiments[0].get('id'))}`)")
        else:
            lines.append("- No controlled experiments created yet.")
        if code_projects:
            latest_cp = code_projects[0]
            lines.append(f"- Code projects available: {len(code_projects)} (latest: `{latest_cp.get('id')}`, status `{latest_cp.get('status', 'draft')}`).")
        else:
            lines.append("- No generated/approved code projects found yet. Generate and approve model code before sandboxed execution.")
        if jobs:
            latest_job = jobs[0]
            lines.append(f"- Recent execution job: `{latest_job.get('id')}` (`{latest_job.get('status')}`).")
        lines.append("\nGenerated code never executes inside the chat API process; launch or approve runs from the Experiments dashboard or Execution API (`/api/code-projects/{code_project_id}/executions`).")

        if selected_experiment_id:
            lines.insert(1, f"- Active selected experiment: `{selected_experiment_id}`")

        text = "\n".join(lines)
        yield {"event": "message_delta", "data": {"content": text}}
        yield {"event": "message_complete", "data": {"content": text, "status": "completed", "route": "execution"}}
