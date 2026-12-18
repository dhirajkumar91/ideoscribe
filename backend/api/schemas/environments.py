"""HTTP contracts for Phase 2 Research Environment Manager endpoints."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class EnvironmentDetectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: str | None = None
    requested_framework: str | None = Field(default=None, max_length=60)
    requested_device: Literal["cpu", "cuda", "gpu", "auto"] = "cpu"
    min_disk_gb: float = Field(default=2.0, ge=0.0, le=100000.0)
    required_python_spec: str | None = Field(default=None, max_length=80)
    required_packages: dict[str, str] | list[str] | None = None
    storage_overrides: dict[str, str] | None = None


class EnvironmentCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    environment_name: str = Field(min_length=1, max_length=200)
    project_id: str | None = None
    framework: str | None = Field(default=None, max_length=60)
    compute_provider: Literal["local", "remote_future"] = "local"
    device_type: Literal["cpu", "cuda", "gpu", "auto"] = "cpu"
    min_disk_gb: float = Field(default=2.0, ge=0.0, le=100000.0)
    required_python_spec: str | None = Field(default=None, max_length=80)
    required_packages: dict[str, str] | list[str] | None = None
    storage_overrides: dict[str, str] | None = None
    environment_config: dict[str, Any] = Field(default_factory=dict)


class EnvironmentPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    environment_name: str | None = Field(default=None, min_length=1, max_length=200)
    framework: str | None = Field(default=None, max_length=60)
    compute_provider: Literal["local", "remote_future"] | None = None
    device_type: Literal["cpu", "cuda", "gpu", "auto"] | None = None
    min_disk_gb: float | None = Field(default=None, ge=0.0, le=100000.0)
    required_python_spec: str | None = Field(default=None, max_length=80)
    required_packages: dict[str, str] | list[str] | None = None
    storage_overrides: dict[str, str] | None = None
    environment_config: dict[str, Any] | None = None
