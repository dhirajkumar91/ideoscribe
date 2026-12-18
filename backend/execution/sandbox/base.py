"""Executor abstraction and runtime contracts for sandboxed model execution."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from research_core.schemas.execution import SandboxSecurityPolicy


@dataclass(frozen=True)
class SandboxMount:
    host_path: Path
    container_path: str
    read_only: bool = True


@dataclass(frozen=True)
class SandboxSpec:
    job_id: str
    image_ref: str
    command: tuple[str, ...]
    working_dir: str
    code_mount: SandboxMount
    dataset_mount: SandboxMount | None
    output_mount: SandboxMount
    env_vars: dict[str, str]
    security_policy: SandboxSecurityPolicy
    gpu_enabled: bool = False


@dataclass
class SandboxRunResult:
    sandbox_id: str | None
    exit_code: int | None
    status: str  # succeeded | failed | timed_out | cancelled
    failure_category: str | None = None
    error_summary: str | None = None
    duration_seconds: float = 0.0
    stdout: str = ""
    stderr: str = ""
    resource_samples: list[dict[str, Any]] = field(default_factory=list)


class SandboxExecutor(ABC):
    """Abstract runtime backend for isolated researcher workload execution."""

    @abstractmethod
    def detect_capabilities(self) -> dict[str, Any]:
        """Inspect whether runtime CLI, daemon, Linux containers, and GPU passthrough work."""

    @abstractmethod
    def prepare_environment(
        self,
        *,
        image_spec: dict[str, Any],
        timeout_seconds: int = 120,
    ) -> dict[str, Any]:
        """Build or verify a controlled, credential-free execution image."""

    @abstractmethod
    def create_sandbox(self, spec: SandboxSpec) -> str:
        """Create a stopped sandbox from a validated SandboxSpec and return its ID."""

    @abstractmethod
    def run_sandbox(
        self,
        *,
        sandbox_id: str,
        spec: SandboxSpec,
        is_cancelled: Callable[[], bool] | None = None,
        on_log_chunk: Callable[[str, str], None] | None = None,
        on_resource_sample: Callable[[dict[str, Any]], None] | None = None,
    ) -> SandboxRunResult:
        """Start, monitor, enforce timeout/cancellation, and return execution outcome."""

    @abstractmethod
    def poll_resources(self, sandbox_id: str, *, policy: SandboxSecurityPolicy) -> dict[str, Any]:
        """Return live container resource limits & actual usage separate from host telemetry."""

    @abstractmethod
    def cancel_sandbox(self, sandbox_id: str) -> bool:
        """Terminate an active container without destroying host resources."""

    @abstractmethod
    def cleanup_sandbox(self, sandbox_id: str | None) -> None:
        """Always remove container and volatile runtime objects cleanly."""
