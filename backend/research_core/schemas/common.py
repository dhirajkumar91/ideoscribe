"""Shared typed results for host-independent analysis workflows."""

from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


class ProviderMetadata(BaseModel):
    provider: str
    model: str
    usage: dict[str, Any] | None = None


class AnalysisMetadata(BaseModel):
    analysis_id: str | None = Field(default_factory=lambda: str(uuid4()))
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    status: Literal["success"] = "success"
    requested_model: str | None = None
    provider: ProviderMetadata


class FlexibleOutput(BaseModel):
    """Validate an object response while retaining the source prompt's fields."""

    model_config = ConfigDict(extra="allow")

    @classmethod
    def from_object(cls, value: Any):
        if not isinstance(value, dict):
            raise ValueError("Expected a JSON object")
        return cls.model_validate(value)
