"""Pydantic v2 contracts and state machine for Phase 6 Sandboxed Model Execution."""

from __future__ import annotations

import posixpath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ExecutionJobStatus = Literal[
    "pending",
    "queued",
    "preparing",
    "running",
    "cancelling",
    "cancelled",
    "succeeded",
    "failed",
    "timed_out",
    "rejected",
]

ExecutionFailureCategory = Literal[
    "runtime_unavailable",
    "environment_build_failed",
    "dependency_resolution_failed",
    "sandbox_creation_failed",
    "security_policy_rejected",
    "dataset_validation_failed",
    "code_validation_failed",
    "resource_limit_exceeded",
    "execution_timeout",
    "user_cancelled",
    "process_failed",
    "artifact_collection_failed",
    "worker_interrupted",
    "internal_error",
]

VALID_JOB_TRANSITIONS: dict[str, frozenset[str]] = {
    "pending": frozenset({"queued", "rejected", "cancelled"}),
    "queued": frozenset({"preparing", "cancelling", "cancelled", "worker_interrupted", "failed"}),
    "preparing": frozenset({"running", "cancelling", "cancelled", "failed"}),
    "running": frozenset({"cancelling", "cancelled", "succeeded", "failed", "timed_out", "worker_interrupted"}),
    "cancelling": frozenset({"cancelled", "succeeded", "failed", "timed_out"}),
    "cancelled": frozenset(),
    "succeeded": frozenset(),
    "failed": frozenset(),
    "timed_out": frozenset(),
    "rejected": frozenset(),
}

# Server-side hard upper ceilings (never overrideable by client requests)
SERVER_MAX_CPU_CORES = 8.0
SERVER_MAX_RAM_MB = 16384
SERVER_MAX_TIMEOUT_SECONDS = 3600
SERVER_MAX_DISK_MB = 4096
SERVER_MAX_OUTPUT_FILES = 100
SERVER_MAX_OUTPUT_BYTES = 256 * 1024 * 1024
SERVER_MAX_LOG_BYTES = 2 * 1024 * 1024


def validate_safe_entrypoint(value: str) -> str:
    cleaned = str(value or "").replace("\\", "/").strip()
    if not cleaned or "\x00" in cleaned:
        raise ValueError("entry_point cannot be empty or contain null bytes.")
    if cleaned.startswith("/") or ":" in cleaned.split("/")[0]:
        raise ValueError("entry_point must be a project-relative path.")
    normalized = posixpath.normpath(cleaned)
    parts = normalized.split("/")
    if normalized in {".", ".."} or ".." in parts or not normalized.endswith(".py"):
        raise ValueError("entry_point must resolve safely to a .py script inside the project.")
    return normalized


class ExecutionRequestConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code_generation_version_id: str | None = None
    architecture_version_id: str | None = None
    dataset_version_id: str | None = None
    dataset_split_id: str | None = None
    environment_id: str = Field(min_length=1)
    entry_point: str = Field(default="src/training/trainer.py", min_length=1, max_length=300)
    training_config: dict[str, Any] = Field(default_factory=dict)
    batch_size: int = Field(default=32, ge=1, le=2048)
    epoch_limit: int = Field(default=5, ge=1, le=200)
    seed: int = Field(default=42, ge=0, le=2147483647)
    cpu_cores: float = Field(default=2.0, gt=0.0, le=SERVER_MAX_CPU_CORES)
    ram_mb: int = Field(default=2048, ge=128, le=SERVER_MAX_RAM_MB)
    gpu_requested: bool = False
    gpu_confirmed: bool = False
    timeout_seconds: int = Field(default=300, ge=10, le=SERVER_MAX_TIMEOUT_SECONDS)
    max_disk_mb: int = Field(default=1024, ge=64, le=SERVER_MAX_DISK_MB)
    max_output_files: int = Field(default=50, ge=1, le=SERVER_MAX_OUTPUT_FILES)
    max_log_bytes: int = Field(default=512 * 1024, ge=4096, le=SERVER_MAX_LOG_BYTES)
    dependency_policy: Literal["locked_approved_only", "base_image_only"] = "locked_approved_only"
    network_enabled: bool = False

    @field_validator("entry_point")
    @classmethod
    def _check_entry_point(cls, val: str) -> str:
        return validate_safe_entrypoint(val)

    @model_validator(mode="after")
    def _check_network_and_gpu_policy(self) -> "ExecutionRequestConfig":
        if self.network_enabled:
            raise ValueError("Unrestricted execution container network access is disabled by platform policy.")
        return self


class SandboxSecurityPolicy(BaseModel):
    """Immutable server-constructed container isolation policy."""

    model_config = ConfigDict(extra="forbid")

    run_as_non_root: bool = True
    uid: int = 65532
    gid: int = 65532
    privileged: bool = False
    host_pid: bool = False
    host_network: bool = False
    mount_docker_sock: bool = False
    network_mode: Literal["none"] = "none"
    read_only_root_fs: bool = True
    code_mount_read_only: bool = True
    dataset_mount_read_only: bool = True
    cap_drop: list[str] = Field(default_factory=lambda: ["ALL"])
    no_new_privileges: bool = True
    pids_limit: int = Field(default=64, ge=16, le=256)
    cpu_cores: float = Field(default=2.0, gt=0.0, le=SERVER_MAX_CPU_CORES)
    memory_mb: int = Field(default=2048, ge=128, le=SERVER_MAX_RAM_MB)
    tmpfs_size_mb: int = Field(default=256, ge=32, le=1024)
    timeout_seconds: int = Field(default=300, ge=10, le=SERVER_MAX_TIMEOUT_SECONDS)
    max_output_bytes: int = Field(default=SERVER_MAX_OUTPUT_BYTES, ge=1024)
    max_output_files: int = Field(default=SERVER_MAX_OUTPUT_FILES, ge=1)
    max_log_bytes: int = Field(default=512 * 1024, ge=4096)

    @model_validator(mode="after")
    def _enforce_invariants(self) -> "SandboxSecurityPolicy":
        if not self.run_as_non_root or self.uid == 0 or self.gid == 0:
            raise ValueError("Containers must run as a non-root UID/GID.")
        if self.privileged or self.host_pid or self.host_network or self.mount_docker_sock:
            raise ValueError("Privileged mode, host namespaces, and Docker socket mounting are forbidden.")
        if self.network_mode != "none":
            raise ValueError("Execution containers must enforce network_mode='none'.")
        if "ALL" not in self.cap_drop or not self.no_new_privileges:
            raise ValueError("Containers must drop ALL capabilities and enable no-new-privileges.")
        if not self.dataset_mount_read_only:
            raise ValueError("Dataset mounts must always be read-only.")
        return self


def can_transition(current_status: str, target_status: str) -> bool:
    allowed = VALID_JOB_TRANSITIONS.get(current_status, frozenset())
    return target_status in allowed
