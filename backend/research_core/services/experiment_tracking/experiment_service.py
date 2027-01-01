"""Core Experiment management, immutable configuration versioning, and comparison orchestration."""

from __future__ import annotations

from typing import Any

from research_core.exceptions import AnalysisNotFoundError, ResearchInputValidationError
from research_core.schemas.experiment_tracking import (
    ConfigVersionCreateInput,
    ExperimentCompareInput,
    ExperimentCreateInput,
    ExperimentUpdateInput,
)
from research_core.services.experiment_tracking.experiment_comparison import compare_experiment_entries
from research_core.services.experiment_tracking.experiment_validator import validate_experiment_references
from research_core.services.experiment_tracking.experiment_versioning import (
    build_config_version_record,
    diff_configurations,
)


class ExperimentService:
    def __init__(self, repository: Any) -> None:
        self._repo = repository

    def create_experiment(
        self,
        *,
        owner_id: str,
        project_id: str,
        payload: ExperimentCreateInput,
    ) -> dict[str, Any]:
        resolved = validate_experiment_references(
            repo=self._repo,
            owner_id=owner_id,
            project_id=project_id,
            config=payload.configuration,
        )
        canonical_pid = resolved["project"]["id"]
        cfg_dict = payload.configuration.model_dump(mode="json")
        if cfg_dict.get("methodology_version") is None:
            cfg_dict["methodology_version"] = resolved["methodology"].get("version")

        return self._repo.create_experiment_with_initial_config(
            experiment_data={
                "owner_id": owner_id,
                "project_id": canonical_pid,
                "name": payload.name.strip(),
                "description": payload.description,
                "research_objective": payload.research_objective.strip(),
                "hypothesis_id": cfg_dict["hypothesis_id"],
                "solution_design_id": cfg_dict["solution_design_id"],
                "methodology_id": cfg_dict["methodology_id"],
                "model_design_id": cfg_dict["model_design_id"],
                "dataset_version_id": cfg_dict["dataset_version_id"],
                "dataset_split_id": cfg_dict["dataset_split_id"],
                "environment_id": cfg_dict["environment_id"],
                "framework": cfg_dict["framework"].strip().lower(),
                "status": "active",
                "tags": list(payload.tags or []),
            },
            config_data=build_config_version_record(
                experiment_id="",
                owner_id=owner_id,
                project_id=canonical_pid,
                version_number=1,
                parent_version_id=None,
                configuration=cfg_dict,
                change_summary=payload.change_summary,
            ),
        )

    def list_experiments(self, owner_id: str, project_id: str) -> list[dict[str, Any]]:
        proj = self._repo.resolve_project(owner_id, project_id)
        if proj is None:
            raise AnalysisNotFoundError(f"Research project '{project_id}' not found.")
        return self._repo.list_experiments(owner_id, proj["id"])

    def get_experiment(self, owner_id: str, experiment_id: str) -> dict[str, Any]:
        exp = self._repo.get_experiment(owner_id, experiment_id)
        if exp is None:
            raise AnalysisNotFoundError(f"Experiment '{experiment_id}' not found.")
        configs = self._repo.list_config_versions(owner_id, exp["id"])
        runs = self._repo.list_runs_for_experiment(owner_id, exp["id"])
        if hasattr(self._repo, "get_execution_job") and hasattr(self._repo, "sync_run_from_job"):
            synced_runs = []
            for run in runs:
                job = self._repo.get_execution_job(owner_id, run["execution_job_id"]) if run.get("execution_job_id") else None
                if job and job.get("status") and job["status"] != run.get("status"):
                    run = self._repo.sync_run_from_job(run["id"], job)
                synced_runs.append({**run, "execution_job": job} if job is not None else run)
            runs = synced_runs
        return {**exp, "config_versions": configs, "runs": runs}

    def update_experiment(
        self,
        *,
        owner_id: str,
        experiment_id: str,
        payload: ExperimentUpdateInput,
    ) -> dict[str, Any]:
        exp = self._repo.get_experiment(owner_id, experiment_id)
        if exp is None:
            raise AnalysisNotFoundError(f"Experiment '{experiment_id}' not found.")
        updates = {k: v for k, v in payload.model_dump(exclude_none=True).items()}
        if not updates:
            return exp
        return self._repo.update_experiment_metadata(owner_id, exp["id"], updates)

    def archive_experiment(self, owner_id: str, experiment_id: str) -> dict[str, Any]:
        exp = self._repo.get_experiment(owner_id, experiment_id)
        if exp is None:
            raise AnalysisNotFoundError(f"Experiment '{experiment_id}' not found.")
        return self._repo.update_experiment_metadata(owner_id, exp["id"], {"status": "archived"})

    def create_configuration_version(
        self,
        *,
        owner_id: str,
        experiment_id: str,
        payload: ConfigVersionCreateInput,
    ) -> dict[str, Any]:
        exp = self._repo.get_experiment(owner_id, experiment_id)
        if exp is None:
            raise AnalysisNotFoundError(f"Experiment '{experiment_id}' not found.")
        if exp.get("status") == "archived":
            raise ResearchInputValidationError("Cannot create configuration versions on an archived experiment.")

        resolved = validate_experiment_references(
            repo=self._repo,
            owner_id=owner_id,
            project_id=exp["project_id"],
            config=payload.configuration,
        )
        parent_id = payload.parent_version_id or exp.get("current_config_version_id")
        if parent_id:
            parent_ver = self._repo.get_config_version(owner_id, exp["id"], parent_id)
            if parent_ver is None:
                raise ResearchInputValidationError("Parent configuration version does not belong to this experiment.")

        cfg_dict = payload.configuration.model_dump(mode="json")
        if cfg_dict.get("methodology_version") is None:
            cfg_dict["methodology_version"] = resolved["methodology"].get("version")

        existing = self._repo.list_config_versions(owner_id, exp["id"])
        next_ver_num = (max((v["version_number"] for v in existing), default=0)) + 1

        record = build_config_version_record(
            experiment_id=exp["id"],
            owner_id=owner_id,
            project_id=exp["project_id"],
            version_number=next_ver_num,
            parent_version_id=parent_id,
            configuration=cfg_dict,
            change_summary=payload.change_summary,
        )
        return self._repo.append_config_version(owner_id, exp["id"], record)

    def list_configurations(self, owner_id: str, experiment_id: str) -> list[dict[str, Any]]:
        exp = self._repo.get_experiment(owner_id, experiment_id)
        if exp is None:
            raise AnalysisNotFoundError(f"Experiment '{experiment_id}' not found.")
        return self._repo.list_config_versions(owner_id, exp["id"])

    def get_configuration(self, owner_id: str, experiment_id: str, version_id: str) -> dict[str, Any]:
        ver = self._repo.get_config_version(owner_id, experiment_id, version_id)
        if ver is None:
            raise AnalysisNotFoundError(f"Configuration version '{version_id}' not found.")
        return ver

    def diff_configuration(
        self,
        *,
        owner_id: str,
        experiment_id: str,
        version_id: str,
        against_version_id: str | None = None,
    ) -> dict[str, Any]:
        target = self.get_configuration(owner_id, experiment_id, version_id)
        base_id = against_version_id or target.get("parent_version_id")
        if not base_id:
            return {
                "experiment_id": experiment_id,
                "base_version_id": None,
                "target_version_id": version_id,
                "identical": False,
                "change_count": 0,
                "changes": [],
                "note": "Initial configuration version has no parent version to diff against.",
            }
        base = self.get_configuration(owner_id, experiment_id, base_id)
        diff = diff_configurations(base["configuration_json"], target["configuration_json"])
        return {
            "experiment_id": experiment_id,
            "base_version_id": base["id"],
            "base_version_number": base["version_number"],
            "target_version_id": target["id"],
            "target_version_number": target["version_number"],
            **diff,
        }

    def compare_experiments(self, owner_id: str, payload: ExperimentCompareInput) -> dict[str, Any]:
        entries: list[dict[str, Any]] = []
        seen_run_ids: set[str] = set()

        for run_id in payload.run_ids:
            run = self._repo.get_run(owner_id, run_id)
            if run is None:
                raise AnalysisNotFoundError(f"Experiment run '{run_id}' not found.")
            if run["id"] in seen_run_ids:
                continue
            seen_run_ids.add(run["id"])
            exp = self._repo.get_experiment(owner_id, run["experiment_id"])
            cfg_ver = self._repo.get_config_version(owner_id, run["experiment_id"], run["config_version_id"])
            job = self._repo.get_execution_job(owner_id, run["execution_job_id"])
            metrics = self._repo.list_metrics_for_run(owner_id, run["id"])
            samples = self._repo.list_resource_samples_for_job(owner_id, run["execution_job_id"])
            entries.append({
                "experiment_id": run["experiment_id"],
                "experiment_name": (exp or {}).get("name"),
                "run_id": run["id"],
                "run_number": run["run_number"],
                "status": (job or {}).get("status") or run["status"],
                "config_version_number": (cfg_ver or {}).get("version_number"),
                "config_sha256": (cfg_ver or {}).get("config_sha256"),
                "configuration": (cfg_ver or {}).get("configuration_json") or {},
                "architecture_version_id": run.get("architecture_version_id"),
                "code_generation_version_id": run.get("code_generation_version_id"),
                "dataset_version_id": run.get("dataset_version_id"),
                "dataset_split_id": run.get("dataset_split_id"),
                "environment_id": run.get("environment_id"),
                "duration_seconds": (job or {}).get("duration_seconds"),
                "resource_summary": {"sample_count": len(samples)},
                "metrics": metrics,
            })

        for exp_id in payload.experiment_ids:
            exp = self._repo.get_experiment(owner_id, exp_id)
            if exp is None:
                raise AnalysisNotFoundError(f"Experiment '{exp_id}' not found.")
            runs = self._repo.list_runs_for_experiment(owner_id, exp["id"])
            latest_run = runs[0] if runs else None
            if latest_run and latest_run["id"] in seen_run_ids:
                continue
            if latest_run:
                seen_run_ids.add(latest_run["id"])
            cfg_ver_id = latest_run["config_version_id"] if latest_run else exp.get("current_config_version_id")
            cfg_ver = self._repo.get_config_version(owner_id, exp["id"], cfg_ver_id) if cfg_ver_id else None
            job = self._repo.get_execution_job(owner_id, latest_run["execution_job_id"]) if latest_run else None
            metrics = self._repo.list_metrics_for_run(owner_id, latest_run["id"]) if latest_run else []
            entries.append({
                "experiment_id": exp["id"],
                "experiment_name": exp["name"],
                "run_id": latest_run["id"] if latest_run else None,
                "run_number": latest_run["run_number"] if latest_run else None,
                "status": ((job or {}).get("status") or latest_run["status"]) if latest_run else exp["status"],
                "config_version_number": (cfg_ver or {}).get("version_number"),
                "config_sha256": (cfg_ver or {}).get("config_sha256"),
                "configuration": (cfg_ver or {}).get("configuration_json") or {},
                "architecture_version_id": (cfg_ver or {}).get("architecture_version_id"),
                "code_generation_version_id": (cfg_ver or {}).get("code_generation_version_id"),
                "dataset_version_id": (cfg_ver or {}).get("dataset_version_id"),
                "dataset_split_id": (cfg_ver or {}).get("dataset_split_id"),
                "environment_id": (cfg_ver or {}).get("environment_id"),
                "duration_seconds": (job or {}).get("duration_seconds"),
                "resource_summary": {},
                "metrics": metrics,
            })

        return compare_experiment_entries(entries, metric_names=payload.metric_names)
