"""HTTP contracts for the research workspace and chat adapter."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ProjectSyncRequest(BaseModel):
    external_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=5000)


class ConversationCreateRequest(BaseModel):
    title: str = Field(default="Research conversation", max_length=200)
    scope: Literal["general", "project", "selected"] | None = None
    selected_paper_ids: list[str] = Field(default_factory=list, max_length=50)
    web_search_enabled: bool = False


class ConversationUpdateRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    web_search_enabled: bool | None = None


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=20000)
    web_search_enabled: bool = False
    client_message_id: str | None = Field(default=None, max_length=128)
    ui_action: str | None = Field(default=None, max_length=64)
    selected_experiment_id: str | None = Field(default=None, max_length=128)
    selected_code_project_id: str | None = Field(default=None, max_length=128)


class ResearchNoteRequest(BaseModel):
    title: str = Field(default="Research note", max_length=200)
    content: str = Field(min_length=1, max_length=20000)
    paper_id: str | None = None


class ProjectResearchRequest(BaseModel):
    paper_ids: list[str] = Field(min_length=1, max_length=20)
    configuration: dict | None = None

