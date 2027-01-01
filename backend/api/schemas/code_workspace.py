"""HTTP schemas for Phase 5 Code Generation & Editable Research Code Workspace."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class GenerateCodeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_name: str | None = Field(default=None, max_length=200)
    dataset_split_id: str | None = None
    framework_version: str | None = Field(default=None, max_length=40)
    task_type: Literal["auto", "audio_classification", "speech_recognition"] | None = None


class EditWorkspaceFileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str
    change_summary: str = Field(default="Edited workspace file", max_length=500)


class CreateWorkspaceFileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relative_path: str = Field(min_length=1, max_length=500)
    content: str
    change_summary: str = Field(default="Added workspace file", max_length=500)


class ApproveCodeProjectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_notes: str = Field(default="", max_length=2000)
