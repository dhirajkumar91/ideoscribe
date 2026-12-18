"""Resource monitoring distinguishing host availability, container limits, and actual container usage."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from execution.monitoring.resource_monitor import snapshot_resources
from research_core.schemas.execution import SandboxSecurityPolicy


def sample_execution_resources(
    *,
    policy: SandboxSecurityPolicy,
    container_stats: dict[str, Any] | None = None,
    gpu_enabled_in_container: bool = False,
) -> dict[str, Any]:
    """Build a structured telemetry sample without mistaking host GPU presence for container GPU use."""
    host = snapshot_resources()
    usage = dict(container_stats or {})
    return {
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "host_availability": {
            "cpu_usage_percent": host.get("cpu_usage_percent"),
            "ram_available_bytes": host.get("ram_available_bytes"),
            "disk_free_bytes": host.get("disk_free_bytes"),
            "host_gpu_detected": bool(host.get("gpu_available")),
        },
        "container_limits": {
            "cpu_cores": policy.cpu_cores,
            "memory_mb": policy.memory_mb,
            "pids_limit": policy.pids_limit,
            "network_mode": policy.network_mode,
            "timeout_seconds": policy.timeout_seconds,
            "gpu_passthrough_enabled": bool(gpu_enabled_in_container),
        },
        "container_usage": {
            "cpu_percent": usage.get("cpu_percent"),
            "memory_used_mb": usage.get("memory_used_mb"),
            "memory_limit_mb": usage.get("memory_limit_mb"),
            "pids": usage.get("pids"),
            # Host GPU detection never proves the container used a GPU.
            "gpu_utilization_percent": usage.get("gpu_utilization_percent") if gpu_enabled_in_container else None,
            "gpu_memory_used_mb": usage.get("gpu_memory_used_mb") if gpu_enabled_in_container else None,
        },
    }
