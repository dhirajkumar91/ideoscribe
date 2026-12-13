from pydantic import BaseModel, Field, field_validator


class ActivityItem(BaseModel):
    """One entry in the Recents list (no saved results, so the list stays small)."""

    id: str
    title: str
    kind: str
    pinned: bool
    title_generated: bool
    created_at: str | None = None
    last_activity_at: str | None = None
    # Search only: the question that matched, when the title didn't.
    matched_query: str | None = None


class ActivityList(BaseModel):
    items: list[ActivityItem]
    has_more: bool


class ActivityEntry(BaseModel):
    id: str
    query: str
    result_snapshot: dict
    created_at: str | None = None


class ActivityDetail(ActivityItem):
    entries: list[ActivityEntry]


class ActivityUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=200)
    pinned: bool | None = None

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, value):
        if value is None:
            return value
        value = " ".join(value.split())
        if not value:
            raise ValueError("Title cannot be empty.")
        return value


class ShareLink(BaseModel):
    """The owner's view of a chat's public link."""

    token: str
    title: str
    created_at: str | None = None
    updated_at: str | None = None
    question_count: int


class ShareStatus(BaseModel):
    shared: bool
    link: ShareLink | None = None


class SharedEntry(BaseModel):
    query: str
    result_snapshot: dict
    created_at: str | None = None


class SharedChatOut(BaseModel):
    """What anyone with the link sees: the chat as it was when shared."""

    title: str
    shared_at: str
    entries: list[SharedEntry]
