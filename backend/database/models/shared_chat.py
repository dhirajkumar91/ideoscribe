import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from database.base import Base


class SharedChat(Base):
    """A public, read-only link to a snapshot of one research session.

    The snapshot is taken when the link is created or updated (like ChatGPT's
    shared links): questions asked later are not visible until the owner
    updates the link. Deleting the link, or the chat, makes it stop working.
    """

    __tablename__ = "shared_chats"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Random, unguessable, part of the public URL.
    token: Mapped[str] = mapped_column(String(64), nullable=False)
    session_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("research_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_id: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    # [{"query", "result_snapshot", "created_at"}, ...] as they were when shared
    entries: Mapped[list] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (
        UniqueConstraint("token", name="uq_shared_chats_token"),
        # One link per chat; updating the link refreshes its snapshot.
        UniqueConstraint("session_id", name="uq_shared_chats_session_id"),
    )
