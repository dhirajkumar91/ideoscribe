"""Research Environment Manager orchestrating detection, validation, and persistence."""

from __future__ import annotations

from typing import Any, Callable

from execution.environments.environment_detector import detect_machine
from execution.environments.environment_validator import validate_environment_config
from execution.environments.framework_detector import detect_frameworks
from execution.environments.gpu_detector import detect_gpus
from execution.environments.python_detector import detect_python_environment
from execution.environments.storage_detector import (
    default_storage_paths,
    inspect_storage_configuration,
)
from execution.monitoring.resource_monitor import snapshot_resources
from research_core.exceptions import (
    AnalysisNotFoundError,
    ResearchInputValidationError,
)
from research_core.frameworks import canonical_framework
from research_core.ownership import (
    OwnershipContext,
    OwnershipViolationError,
    ResourceOwnershipRecord,
    authorize_resource_access,
)

_SENSITIVE_CONFIG_KEYS = ("API_KEY", "SECRET", "PASSWORD", "TOKEN", "CREDENTIAL", "PRIVATE_KEY")


def _sanitize_environment_config(raw: dict[str, Any] | None) -> dict[str, Any]:
    cleaned: dict[str, Any] = {}
    for key, value in (raw or {}).items():
        key_str = str(key).strip()
        upper = key_str.upper()
        if any(part in upper for part in _SENSITIVE_CONFIG_KEYS) or upper == "ENV" or upper == "ENVIRONMENT":
            raise ResearchInputValidationError(
                f"Environment configuration key '{key_str}' cannot store credentials or environment secrets."
            )
        cleaned[key_str] = value
    return cleaned


class ResearchEnvironmentService:
    """High-level service managing hardware/software detection, validation, and owner persistence."""

    def __init__(
        self,
        repository: Any | None = None,
        *,
        machine_detector: Callable[..., dict[str, Any]] = detect_machine,
        python_detector: Callable[..., dict[str, Any]] = detect_python_environment,
        gpu_detector: Callable[..., dict[str, Any]] = detect_gpus,
        framework_detector: Callable[..., dict[str, dict[str, Any]]] = detect_frameworks,
        resource_snapshot_fn: Callable[..., dict[str, Any]] = snapshot_resources,
    ) -> None:
        self.repository = repository
        self._detect_machine = machine_detector
        self._detect_python = python_detector
        self._detect_gpu = gpu_detector
        self._detect_frameworks = framework_detector
        self._snapshot_resources = resource_snapshot_fn

    def _resolve_project_scope(self, owner_id: str, project_id: str | None) -> str | None:
        if not project_id:
            return None
        if self.repository is None:
            return project_id
        project = self.repository.resolve_project(owner_id, project_id)
        if project is None:
            raise AnalysisNotFoundError("Project was not found for this user.")
        return project["id"]

    def detect_environment(
        self,
        *,
        owner_id: str,
        project_id: str | None = None,
        requested_framework: str | None = None,
        requested_device: str = "cpu",
        min_disk_gb: float = 2.0,
        required_python_spec: str | None = None,
        required_packages: dict[str, str] | list[str] | None = None,
        storage_overrides: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        resolved_project_id = self._resolve_project_scope(owner_id, project_id)
        storage_paths = default_storage_paths(project_id=resolved_project_id, overrides=storage_overrides)
        machine = self._detect_machine(storage_paths["research_storage_root"])
        python_env = self._detect_python(required_packages=required_packages)
        gpu = self._detect_gpu()
        frameworks = self._detect_frameworks(gpu_summary=gpu)

        other_roots: list[str] = []
        if self.repository is not None:
            other_roots = self.repository.list_other_project_storage_roots(
                owner_id,
                exclude_project_id=resolved_project_id,
            )

        storage = inspect_storage_configuration(
            storage_paths,
            project_id=resolved_project_id,
            other_project_roots=other_roots,
        )
        validation = validate_environment_config(
            machine=machine,
            python_env=python_env,
            frameworks=frameworks,
            gpu=gpu,
            storage=storage,
            requested_framework=requested_framework,
            requested_device=requested_device,
            min_disk_gb=min_disk_gb,
            required_python_spec=required_python_spec,
            required_packages=required_packages,
        )
        resources = self._snapshot_resources(storage_paths["research_storage_root"])

        recommended_setup = {
            "compute_provider": "local",
            "recommended_device": gpu.get("recommended_device", "cpu"),
            "recommended_framework": next(
                (fw for fw in ("torch", "tensorflow", "jax") if (frameworks.get(fw) or {}).get("installed")),
                "none",
            ),
            "recommendations": validation["recommendations"],
        }

        return {
            "project_id": resolved_project_id,
            "machine": machine,
            "python_environment": python_env,
            "frameworks": frameworks,
            "gpu": gpu,
            "storage": storage,
            "resources": resources,
            "validation": validation,
            "recommended_setup": recommended_setup,
        }

    def create_environment(
        self,
        *,
        owner_id: str,
        environment_name: str,
        project_id: str | None = None,
        framework: str | None = None,
        compute_provider: str = "local",
        device_type: str = "cpu",
        min_disk_gb: float = 2.0,
        required_python_spec: str | None = None,
        required_packages: dict[str, str] | list[str] | None = None,
        storage_overrides: dict[str, str] | None = None,
        environment_config: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if self.repository is None:
            raise RuntimeError("Repository is required to persist environments.")
        if compute_provider not in {"local", "remote_future"}:
            raise ResearchInputValidationError("compute_provider must be 'local' or 'remote_future'.")

        sanitized_cfg = _sanitize_environment_config(environment_config)
        sanitized_cfg.update({
            "min_disk_gb": min_disk_gb,
            "required_python_spec": required_python_spec,
            "required_packages": required_packages or {},
        })

        detection = self.detect_environment(
            owner_id=owner_id,
            project_id=project_id,
            requested_framework=framework,
            requested_device=device_type,
            min_disk_gb=min_disk_gb,
            required_python_spec=required_python_spec,
            required_packages=required_packages,
            storage_overrides=storage_overrides,
        )
        validation = detection["validation"]
        selected_fw = (framework or detection["recommended_setup"]["recommended_framework"] or "none").strip().lower()
        canonical_fw = canonical_framework(selected_fw) or "none"
        detector_key = {"pytorch": "torch"}.get(canonical_fw, canonical_fw)
        fw_ver = (detection["frameworks"].get(detector_key) or {}).get("version")

        storage_paths = {role: info["path"] for role, info in detection["storage"]["paths"].items()}

        return self.repository.create({
            "owner_id": owner_id,
            "project_id": detection["project_id"],
            "environment_name": environment_name.strip(),
            "operating_system": f"{detection['machine']['os_name']} {detection['machine']['os_release']}".strip(),
            "python_executable": detection["python_environment"]["current_executable"],
            "python_version": detection["python_environment"]["current_version"],
            "framework": canonical_fw,
            "framework_version": fw_ver,
            "compute_provider": compute_provider,
            "device_type": device_type.strip().lower(),
            "storage_config": storage_paths,
            "environment_config": sanitized_cfg,
            "validation_status": validation["status"],
            "validation_report": validation,
            "is_active": True,
        })

    def _require_owned(self, owner_id: str, environment_id: str) -> dict[str, Any]:
        if self.repository is None:
            raise RuntimeError("Repository is required.")
        env = self.repository.get(owner_id, environment_id)
        if env is None:
            raise AnalysisNotFoundError("Research environment was not found.")
        ctx = OwnershipContext(
            owner_id=owner_id,
            project_id=env["project_id"],
            scope="project" if env["project_id"] else "general",
        )
        authorize_resource_access(
            ctx,
            ResourceOwnershipRecord(
                resource_id=env["id"],
                resource_type="conversation",  # shared owner/project check works for nullable project_id
                owner_id=env["owner_id"],
                project_id=env["project_id"],
            ) if not env["project_id"] else ResourceOwnershipRecord(
                resource_id=env["id"],
                resource_type="project",
                owner_id=env["owner_id"],
                project_id=env["project_id"],
            ),
        )
        return env

    def get_environment(self, *, owner_id: str, environment_id: str) -> dict[str, Any]:
        return self._require_owned(owner_id, environment_id)

    def list_environments(
        self,
        *,
        owner_id: str,
        project_id: str | None = None,
        include_inactive: bool = False,
    ) -> list[dict[str, Any]]:
        if self.repository is None:
            raise RuntimeError("Repository is required.")
        resolved_project_id = self._resolve_project_scope(owner_id, project_id) if project_id else None
        return self.repository.list(owner_id, project_id=resolved_project_id, include_inactive=include_inactive)

    def validate_environment(self, *, owner_id: str, environment_id: str) -> dict[str, Any]:
        existing = self._require_owned(owner_id, environment_id)
        cfg = existing.get("environment_config") or {}
        detection = self.detect_environment(
            owner_id=owner_id,
            project_id=existing.get("project_id"),
            requested_framework=None if existing.get("framework") == "none" else existing.get("framework"),
            requested_device=existing.get("device_type", "cpu"),
            min_disk_gb=float(cfg.get("min_disk_gb", 2.0)),
            required_python_spec=cfg.get("required_python_spec"),
            required_packages=cfg.get("required_packages"),
            storage_overrides=existing.get("storage_config") or {},
        )
        validation = detection["validation"]
        updated = self.repository.update(
            owner_id,
            environment_id,
            {
                "validation_status": validation["status"] if existing.get("is_active") else "inactive",
                "validation_report": validation,
            },
        )
        return updated or existing

    def update_environment(
        self,
        *,
        owner_id: str,
        environment_id: str,
        changes: dict[str, Any],
    ) -> dict[str, Any]:
        existing = self._require_owned(owner_id, environment_id)
        env_cfg = dict(existing.get("environment_config") or {})
        if "environment_config" in changes and changes["environment_config"] is not None:
            env_cfg.update(_sanitize_environment_config(changes["environment_config"]))
        for cfg_key in ("min_disk_gb", "required_python_spec", "required_packages"):
            if cfg_key in changes and changes[cfg_key] is not None:
                env_cfg[cfg_key] = changes[cfg_key]

        storage_cfg = dict(existing.get("storage_config") or {})
        if "storage_overrides" in changes and changes["storage_overrides"] is not None:
            for k, v in changes["storage_overrides"].items():
                if v is not None:
                    storage_cfg[k] = v

        target_fw = changes.get("framework") if changes.get("framework") is not None else existing.get("framework")
        target_dev = changes.get("device_type") if changes.get("device_type") is not None else existing.get("device_type")
        target_provider = (
            changes.get("compute_provider")
            if changes.get("compute_provider") is not None
            else existing.get("compute_provider")
        )

        detection = self.detect_environment(
            owner_id=owner_id,
            project_id=existing.get("project_id"),
            requested_framework=None if target_fw == "none" else target_fw,
            requested_device=target_dev or "cpu",
            min_disk_gb=float(env_cfg.get("min_disk_gb", 2.0)),
            required_python_spec=env_cfg.get("required_python_spec"),
            required_packages=env_cfg.get("required_packages"),
            storage_overrides=storage_cfg,
        )
        fw_alias = {"pytorch": "torch", "tf": "tensorflow"}.get(str(target_fw or "none").lower(), str(target_fw or "none").lower())
        fw_ver = (detection["frameworks"].get(fw_alias) or {}).get("version")
        validation = detection["validation"]

        update_payload = {
            "environment_name": (changes.get("environment_name") or existing["environment_name"]).strip(),
            "framework": fw_alias,
            "framework_version": fw_ver,
            "compute_provider": target_provider,
            "device_type": str(target_dev or "cpu").strip().lower(),
            "storage_config": {role: info["path"] for role, info in detection["storage"]["paths"].items()},
            "environment_config": env_cfg,
            "validation_status": validation["status"] if existing.get("is_active") else "inactive",
            "validation_report": validation,
        }
        updated = self.repository.update(owner_id, environment_id, update_payload)
        if updated is None:
            raise AnalysisNotFoundError("Research environment was not found.")
        return updated

    def deactivate_environment(self, *, owner_id: str, environment_id: str) -> dict[str, Any]:
        self._require_owned(owner_id, environment_id)
        updated = self.repository.update(
            owner_id,
            environment_id,
            {"is_active": False, "validation_status": "inactive"},
        )
        if updated is None:
            raise AnalysisNotFoundError("Research environment was not found.")
        return updated
