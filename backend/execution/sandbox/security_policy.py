"""Fail-closed sandbox security policy validation and mount containment checks."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable

from research_core.exceptions import ResearchCoreError
from research_core.ownership import SandboxBoundaryError, assert_execution_sandbox_boundary
from research_core.schemas.execution import ExecutionRequestConfig, SandboxSecurityPolicy

_SAFE_CONTAINER_MOUNTS = frozenset({"/workspace/code", "/workspace/data", "/workspace/output"})
_FORBIDDEN_HOST_PARTS = frozenset({"docker.sock", "/etc", "/root", "/proc", "/sys", "/var/run"})


class SecurityPolicyViolationError(ResearchCoreError):
    """Raised whenever sandbox construction violates mandatory security invariants."""


def assert_mount_safe(
    host_path: Path,
    container_path: str,
    *,
    allowed_roots: Iterable[Path],
    read_only: bool,
) -> Path:
    """Validate that host_path is contained within an approved storage root with no symlink/traversal escape."""
    raw = str(host_path)
    if "\x00" in raw or ".." in raw.replace("\\", "/").split("/"):
        raise SecurityPolicyViolationError("Host mount path contains forbidden traversal or null bytes.")
    lowered = raw.replace("\\", "/").lower()
    if any(part in lowered for part in _FORBIDDEN_HOST_PARTS):
        raise SecurityPolicyViolationError(f"Host mount path '{raw}' targets a forbidden system location.")

    resolved = Path(host_path).expanduser().resolve()
    if resolved == resolved.parent:
        raise SecurityPolicyViolationError("Mounting filesystem root is forbidden.")
    if resolved.is_symlink():
        raise SecurityPolicyViolationError("Host mount path cannot be a symlink.")

    # Walk parents inside allowed roots to detect symlinked intermediate dirs
    roots_resolved = [Path(r).expanduser().resolve() for r in allowed_roots]
    if not any(resolved == root or resolved.is_relative_to(root) for root in roots_resolved):
        raise SecurityPolicyViolationError(
            f"Mount path '{resolved}' is outside authorized platform storage roots."
        )

    for root in roots_resolved:
        if resolved == root or resolved.is_relative_to(root):
            cur = resolved
            while cur != root:
                if cur.exists() and cur.is_symlink():
                    raise SecurityPolicyViolationError("Symlink component detected inside mount path.")
                cur = cur.parent
            break

    if container_path not in _SAFE_CONTAINER_MOUNTS:
        raise SecurityPolicyViolationError(f"Unauthorized container mount target: '{container_path}'.")
    if container_path == "/workspace/data" and not read_only:
        raise SecurityPolicyViolationError("Dataset mount must be strictly read-only.")
    return resolved


def build_security_policy(request: ExecutionRequestConfig) -> SandboxSecurityPolicy:
    """Construct immutable container security policy strictly on the server side."""
    if request.network_enabled:
        raise SecurityPolicyViolationError("Unrestricted network access is forbidden by sandbox security policy.")
    return SandboxSecurityPolicy(
        run_as_non_root=True,
        uid=65532,
        gid=65532,
        privileged=False,
        host_pid=False,
        host_network=False,
        mount_docker_sock=False,
        network_mode="none",
        read_only_root_fs=True,
        code_mount_read_only=True,
        dataset_mount_read_only=True,
        cap_drop=["ALL"],
        no_new_privileges=True,
        pids_limit=64,
        cpu_cores=request.cpu_cores,
        memory_mb=request.ram_mb,
        timeout_seconds=request.timeout_seconds,
        max_output_bytes=min(request.max_disk_mb * 1024 * 1024, 256 * 1024 * 1024),
        max_output_files=request.max_output_files,
        max_log_bytes=request.max_log_bytes,
    )


def validate_sandbox_runtime_inputs(
    *,
    policy: SandboxSecurityPolicy,
    mounts: Iterable[tuple[Path, str, bool]],
    allowed_roots: Iterable[Path],
    env_vars: dict[str, str],
) -> None:
    """Fail closed if environment variables or mount targets violate sandbox boundaries."""
    try:
        assert_execution_sandbox_boundary(
            env=env_vars,
            mounts=[str(m[0]) for m in mounts],
        )
    except SandboxBoundaryError as exc:
        raise SecurityPolicyViolationError(str(exc)) from exc

    for host_p, cont_p, ro in mounts:
        assert_mount_safe(host_p, cont_p, allowed_roots=allowed_roots, read_only=ro)

    # Re-validate SandboxSecurityPolicy model invariants explicitly
    SandboxSecurityPolicy.model_validate(policy.model_dump())
