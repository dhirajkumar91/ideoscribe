"""Project ownership, resource authorization, and execution-sandbox boundary guards."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Literal

from research_core.exceptions import ResearchCoreError

ResourceScope = Literal["general", "project", "selected"]
ResourceType = Literal[
    "project",
    "document",
    "analysis_report",
    "conversation",
    "dataset",
    "model",
    "experiment",
    "artifact",
    "manuscript",
]

_PROJECT_BOUND_TYPES: frozenset[str] = frozenset({
    "project",
    "document",
    "analysis_report",
    "dataset",
    "model",
    "experiment",
    "artifact",
    "manuscript",
})

_FORBIDDEN_SANDBOX_ENV_KEYS: frozenset[str] = frozenset({
    "GEMINI_API_KEY",
    "DB_USER",
    "DB_PASSWORD",
    "DB_HOST",
    "DB_PORT",
    "DB_NAME",
    "DATABASE_URL",
    "TAVILY_API_KEY",
    "SERPER_API_KEY",
    "GROQ_API_KEY",
    "SMTP_USER",
    "SMTP_PASSWORD",
    "REDIS_URL",
})

_SENSITIVE_ENV_FRAGMENTS = ("API_KEY", "SECRET", "PASSWORD", "TOKEN", "CREDENTIAL", "PRIVATE_KEY")


class OwnershipViolationError(ResearchCoreError):
    """Raised when a caller or agent attempts cross-owner, cross-project, or out-of-scope access."""


class SandboxBoundaryError(ResearchCoreError):
    """Raised when a proposed execution configuration exposes secrets or forbidden host mounts."""


@dataclass(frozen=True)
class OwnershipContext:
    owner_id: str
    project_id: str | None = None
    scope: ResourceScope = "project"
    authorized_paper_ids: tuple[str, ...] = ()
    authorized_dataset_ids: tuple[str, ...] = ()
    authorized_model_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.owner_id or not self.owner_id.strip():
            raise OwnershipViolationError("OwnershipContext requires a non-empty owner_id.")
        if self.scope not in {"general", "project", "selected"}:
            raise OwnershipViolationError(f"Unsupported scope: {self.scope}")
        if self.scope != "general" and (not self.project_id or not self.project_id.strip()):
            raise OwnershipViolationError("Project-scoped OwnershipContext requires a project_id.")
        if self.scope == "selected" and not self.authorized_paper_ids:
            raise OwnershipViolationError("Selected-paper OwnershipContext requires authorized_paper_ids.")


@dataclass(frozen=True)
class ResourceOwnershipRecord:
    resource_id: str
    resource_type: ResourceType
    owner_id: str
    project_id: str | None = None


def authorize_resource_access(context: OwnershipContext, resource: ResourceOwnershipRecord) -> None:
    """Enforce owner, project, and scope boundaries before reading or mutating a resource."""
    if not resource.owner_id or resource.owner_id != context.owner_id:
        raise OwnershipViolationError(
            f"Owner mismatch for {resource.resource_type} '{resource.resource_id}'."
        )

    if context.scope == "general":
        if resource.resource_type in _PROJECT_BOUND_TYPES or resource.project_id is not None:
            raise OwnershipViolationError(
                f"General scope cannot access project-bound {resource.resource_type} '{resource.resource_id}'."
            )
        return

    if resource.project_id is not None and resource.project_id != context.project_id:
        raise OwnershipViolationError(
            f"Project mismatch for {resource.resource_type} '{resource.resource_id}'."
        )

    if context.scope == "selected":
        if resource.resource_type == "document" and resource.resource_id not in context.authorized_paper_ids:
            raise OwnershipViolationError(
                f"Document '{resource.resource_id}' is not authorized in selected scope."
            )
        if (
            resource.resource_type == "dataset"
            and context.authorized_dataset_ids
            and resource.resource_id not in context.authorized_dataset_ids
        ):
            raise OwnershipViolationError(
                f"Dataset '{resource.resource_id}' is not authorized in selected scope."
            )
        if (
            resource.resource_type == "model"
            and context.authorized_model_ids
            and resource.resource_id not in context.authorized_model_ids
        ):
            raise OwnershipViolationError(
                f"Model '{resource.resource_id}' is not authorized in selected scope."
            )


def assert_execution_sandbox_boundary(
    *,
    env: dict[str, str] | None = None,
    mounts: Iterable[str] | None = None,
) -> None:
    """Validate that future execution workers never receive backend secrets or host/Docker access."""
    for key in (env or {}):
        upper = str(key).strip().upper()
        if upper in _FORBIDDEN_SANDBOX_ENV_KEYS or any(part in upper for part in _SENSITIVE_ENV_FRAGMENTS):
            raise SandboxBoundaryError(f"Sandbox environment variable '{key}' is forbidden.")

    for mount in (mounts or ()):
        normalized = str(mount).strip().replace("\\", "/").lower()
        if (
            "docker.sock" in normalized
            or normalized in {"/", "c:/", "c:", "/etc", "/root", "/home"}
            or ".." in normalized.split("/")
        ):
            raise SandboxBoundaryError(f"Sandbox host mount '{mount}' is forbidden.")
