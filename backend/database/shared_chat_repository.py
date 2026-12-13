"""Shared links to research sessions (read-only snapshots).

Only the owner of a session can create, update or delete its link; anyone
with the token can read the snapshot.
"""

import secrets
from datetime import datetime, timezone

from sqlalchemy import delete, select

from database.models.research_session import ResearchSession
from database.models.shared_chat import SharedChat
from database.research_session_repository import _as_uuid, _json_safe, get_session
from database.session import SessionLocal


def _row(share):
    return {
        "token": share.token,
        "title": share.title,
        "created_at": share.created_at.isoformat() if share.created_at else None,
        "updated_at": share.updated_at.isoformat() if share.updated_at else None,
        "question_count": len(share.entries or []),
    }


def get_share(owner_id, session_id):
    session_uuid = _as_uuid(session_id)
    if session_uuid is None:
        return None
    with SessionLocal() as db:
        share = db.scalar(
            select(SharedChat).where(SharedChat.session_id == session_uuid, SharedChat.owner_id == owner_id)
        )
        return _row(share) if share else None


def share_session(owner_id, session_id):
    """Creates the link, or refreshes its snapshot (the token stays the same).
    Returns None if the session is not the caller's."""
    session = get_session(owner_id, session_id)
    if session is None:
        return None
    entries = [
        {
            "query": entry["query"],
            "result_snapshot": _json_safe(entry["result_snapshot"]),
            "created_at": entry["created_at"],
        }
        for entry in session["entries"]
    ]
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        share = db.scalar(
            select(SharedChat).where(SharedChat.session_id == _as_uuid(session_id)).with_for_update()
        )
        if share is None:
            share = SharedChat(
                token=secrets.token_urlsafe(24),
                session_id=_as_uuid(session_id),
                owner_id=owner_id,
                title=session["title"],
                entries=entries,
            )
            db.add(share)
        else:
            share.title = session["title"]
            share.entries = entries
            share.updated_at = now
        db.commit()
        db.refresh(share)
        return _row(share)


def unshare_session(owner_id, session_id):
    session_uuid = _as_uuid(session_id)
    if session_uuid is None:
        return False
    with SessionLocal() as db:
        result = db.execute(
            delete(SharedChat).where(SharedChat.session_id == session_uuid, SharedChat.owner_id == owner_id)
        )
        db.commit()
        return result.rowcount > 0


def get_shared_chat(token):
    """The public snapshot for a token, or None (unknown, deleted, or the chat was deleted)."""
    if not token or len(token) > 64:
        return None
    with SessionLocal() as db:
        # A deleted chat (soft-deleted in Recents) takes its link down too.
        share = db.scalar(
            select(SharedChat)
            .join(ResearchSession, ResearchSession.id == SharedChat.session_id)
            .where(SharedChat.token == token, ResearchSession.deleted_at.is_(None))
        )
        if share is None:
            return None
        return {
            "title": share.title,
            "shared_at": (share.updated_at or share.created_at).isoformat(),
            "entries": share.entries,
        }
