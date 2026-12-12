import uuid
from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from database.base import Base

# What a code (or one-time token) is for.
PURPOSE_SIGNUP = "signup"                    # confirm the email before the account is created
PURPOSE_LOGIN = "login"                      # "Continue with email": sign in with a code
PURPOSE_RESET = "reset"                      # forgotten password
PURPOSE_SIGNUP_COMPLETE = "signup_complete"  # after a login code for a new email: finish sign-up


class EmailCode(Base):
    """A one-time code sent by email. Only a salted hash of the code is kept;
    ``payload`` carries what the confirmed step needs (for sign-up: the name
    and the already-hashed password, so the account is only created once the
    email is confirmed)."""

    __tablename__ = "email_codes"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    purpose: Mapped[str] = mapped_column(String(32), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(160), nullable=False)
    payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        Index("ix_email_codes_email_purpose_created", "email", "purpose", "created_at"),
    )
