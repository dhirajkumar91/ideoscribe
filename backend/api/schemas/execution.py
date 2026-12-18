"""API request and response schemas for Phase 6 Sandboxed Model Execution."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from research_core.schemas.execution import ExecutionRequestConfig


class SubmitExecutionRequest(ExecutionRequestConfig):
    """Validated submission payload inheriting bounded server-enforced resource caps."""


class CancelExecutionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(default="Cancelled by researcher", max_length=300)


class RetryExecutionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    gpu_confirmed: bool | None = None
