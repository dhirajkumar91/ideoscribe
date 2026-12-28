"""Persistence for research sessions (the sidebar's Recents list).

Every read and write is scoped to ``owner_id`` so one browser (later: one
user) can never see or change another's sessions.
"""

import math
import re
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import cast, func, select, update
from sqlalchemy.dialects.postgresql import JSONPATH

from database.models.research_session import ResearchSession, ResearchSessionEntry
from database.session import SessionLocal

MAX_TITLE_CHARS = 200
# Questions allowed in one research session (chat). Keep in step with
# MAX_QUESTIONS_PER_CHAT in frontend/src/pages/UserSearch.jsx.
MAX_ENTRIES_PER_SESSION = 10


class SessionFullError(Exception):
    """The session already holds MAX_ENTRIES_PER_SESSION questions."""


def _as_uuid(value):
    try:
        return UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


def _now():
    return datetime.now(timezone.utc)


def _json_safe(value):
    """PostgreSQL JSONB rejects NaN/Infinity; store those scores as null."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def _summary_row(session):
    return {
        "id": str(session.id),
        "title": session.title,
        "kind": session.kind,
        "pinned": session.pinned,
        "title_generated": session.title_generated,
        "created_at": session.created_at.isoformat() if session.created_at else None,
        "last_activity_at": session.last_activity_at.isoformat() if session.last_activity_at else None,
    }


_NUMBER_SUFFIX = re.compile(r"\s+\((\d+)\)$")


def _base_title(title):
    """The title without a trailing " (N)" added for uniqueness."""
    return _NUMBER_SUFFIX.sub("", " ".join(str(title or "").split()))


def _with_suffix(base, number):
    if number < 2:
        return base[:MAX_TITLE_CHARS]
    suffix = f" ({number})"
    return base[: MAX_TITLE_CHARS - len(suffix)].rstrip() + suffix


def _lock_owner_titles(db, owner_id):
    """Serialize title choice per owner until the transaction ends, so two
    parallel requests cannot both pick the same free title."""
    db.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"research_session_title:{owner_id}"))))


def _unique_title(db, owner_id, title, exclude_id=None):
    """Return ``title``, or ``title (2)``, ``(3)``... so that no two live
    sessions of this owner share a title (compared case-insensitively).
    Call after _lock_owner_titles in the same transaction."""
    wanted = " ".join(str(title or "").split())[:MAX_TITLE_CHARS] or "Untitled research"
    query = select(ResearchSession.title).where(
        ResearchSession.owner_id == owner_id,
        ResearchSession.deleted_at.is_(None),
    )
    if exclude_id is not None:
        query = query.where(ResearchSession.id != exclude_id)
    taken = {row.casefold() for row in db.execute(query).scalars()}
    if wanted.casefold() not in taken:
        return wanted

    # "Topic (2)" clashing becomes "Topic (3)", not "Topic (2) (2)".
    base = _base_title(wanted) or wanted
    number = 2
    while _with_suffix(base, number).casefold() in taken:
        number += 1
    return _with_suffix(base, number)


def create_search_session(owner_id, query, snapshot, title):
    """Create a session holding one search entry. Returns (session_id, entry_id)."""
    with SessionLocal() as db:
        _lock_owner_titles(db, owner_id)
        session = ResearchSession(
            owner_id=owner_id,
            title=_unique_title(db, owner_id, title),
            title_generated=False,
            kind="search",
            last_activity_at=_now(),
        )
        entry = ResearchSessionEntry(query=query, result_snapshot=_json_safe(snapshot))
        session.entries.append(entry)
        db.add(session)
        db.commit()
        return str(session.id), str(entry.id)


def find_session(owner_id, session_id):
    """True when the caller owns this (not deleted) session."""
    session_uuid = _as_uuid(session_id)
    if session_uuid is None:
        return False
    with SessionLocal() as db:
        return db.execute(
            select(ResearchSession.id).where(
                ResearchSession.id == session_uuid,
                ResearchSession.owner_id == owner_id,
                ResearchSession.deleted_at.is_(None),
            )
        ).first() is not None


def count_entries(owner_id, session_id):
    """Questions in the caller's session, or None when it does not exist."""
    if not find_session(owner_id, session_id):
        return None
    with SessionLocal() as db:
        return db.execute(
            select(func.count(ResearchSessionEntry.id)).where(
                ResearchSessionEntry.session_id == _as_uuid(session_id)
            )
        ).scalar_one()


def append_search_entry(owner_id, session_id, query, snapshot):
    """Add a follow-up question to an existing session.

    Returns (entry_id, entry_count), or None when the session does not exist
    (or belongs to someone else). Raises SessionFullError at the limit. The
    session row is locked so two parallel requests cannot pass the limit.
    """
    session_uuid = _as_uuid(session_id)
    if session_uuid is None:
        return None
    with SessionLocal() as db:
        session = db.execute(
            select(ResearchSession)
            .where(
                ResearchSession.id == session_uuid,
                ResearchSession.owner_id == owner_id,
                ResearchSession.deleted_at.is_(None),
            )
            .with_for_update()
        ).scalar_one_or_none()
        if session is None:
            return None
        count = db.execute(
            select(func.count(ResearchSessionEntry.id)).where(
                ResearchSessionEntry.session_id == session_uuid
            )
        ).scalar_one()
        if count >= MAX_ENTRIES_PER_SESSION:
            raise SessionFullError()
        entry = ResearchSessionEntry(
            session_id=session_uuid,
            query=query,
            result_snapshot=_json_safe(snapshot),
        )
        db.add(entry)
        session.last_activity_at = _now()
        db.commit()
        return str(entry.id), count + 1


def recent_turns(owner_id, session_id, limit=6):
    """The latest questions of a session, oldest first, for understanding follow-ups.

    Each item: {"id", "message", "searched_for", "filters", "titles", "numbers", "answer"}. Only these
    small parts of the saved results are read, not the passages. Returns []
    for a missing session or one owned by someone else.
    """
    session_uuid = _as_uuid(session_id)
    if session_uuid is None:
        return []
    snapshot = ResearchSessionEntry.result_snapshot
    with SessionLocal() as db:
        rows = db.execute(
            select(
                ResearchSessionEntry.id,
                ResearchSessionEntry.query,
                snapshot["answer"]["text"].astext,
                snapshot["query"].astext,
                snapshot["interpretation"],
                func.jsonb_path_query_array(snapshot, cast("$.results[0 to 9].title", JSONPATH)),
                func.jsonb_path_query_array(snapshot, cast("$.results[0 to 9].card_number", JSONPATH)),
            )
            .join(ResearchSession, ResearchSession.id == ResearchSessionEntry.session_id)
            .where(
                ResearchSessionEntry.session_id == session_uuid,
                ResearchSession.owner_id == owner_id,
                ResearchSession.deleted_at.is_(None),
            )
            .order_by(ResearchSessionEntry.created_at.desc())
            .limit(limit)
        ).all()
    turns = []
    for entry_id, message, answer, searched_query, interpretation, titles, numbers in reversed(rows):
        interpretation = interpretation if isinstance(interpretation, dict) else {}
        turns.append({
            "id": str(entry_id),
            "message": message,
            "answer": answer or None,
            # Entries saved before conversations were understood searched the message itself.
            "searched_for": interpretation.get("query") or searched_query or message,
            "filters": interpretation.get("filters") or {},
            "titles": [t if isinstance(t, str) else "" for t in (titles or [])],
            # Card numbers when the turn re-showed earlier papers ("compare #1 and #3"); else 1, 2, ...
            "numbers": [n for n in (numbers or []) if isinstance(n, int)],
        })
    return turns


def get_entry(owner_id, entry_id):
    """One saved question with its results: {"id", "session_id", "query", "snapshot"}, or None."""
    entry_uuid = _as_uuid(entry_id)
    if entry_uuid is None:
        return None
    with SessionLocal() as db:
        entry = db.execute(
            select(ResearchSessionEntry)
            .join(ResearchSession, ResearchSession.id == ResearchSessionEntry.session_id)
            .where(
                ResearchSessionEntry.id == entry_uuid,
                ResearchSession.owner_id == owner_id,
                ResearchSession.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        if entry is None:
            return None
        return {
            "id": str(entry.id),
            "session_id": str(entry.session_id),
            "query": entry.query,
            "snapshot": entry.result_snapshot or {},
        }


def attach_answer(owner_id, entry_id, answer):
    """Save the written answer into an entry's saved results. True when saved."""
    entry_uuid = _as_uuid(entry_id)
    if entry_uuid is None:
        return False
    with SessionLocal() as db:
        entry = db.execute(
            select(ResearchSessionEntry)
            .join(ResearchSession, ResearchSession.id == ResearchSessionEntry.session_id)
            .where(
                ResearchSessionEntry.id == entry_uuid,
                ResearchSession.owner_id == owner_id,
                ResearchSession.deleted_at.is_(None),
            )
            .with_for_update(of=ResearchSessionEntry)
        ).scalar_one_or_none()
        if entry is None:
            return False
        # Summaries are merged into the same row in parallel; the lock keeps both.
        entry.result_snapshot = {**(entry.result_snapshot or {}), "answer": _json_safe(answer)}
        db.commit()
        return True


def set_generated_title(session_id, title):
    """Store a model-written title unless the user has renamed it meanwhile."""
    session_uuid = _as_uuid(session_id)
    if session_uuid is None or not title:
        return
    with SessionLocal() as db:
        owner_id = db.execute(
            select(ResearchSession.owner_id).where(
                ResearchSession.id == session_uuid,
                ResearchSession.title_generated.is_(False),
                ResearchSession.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        if owner_id is None:
            return
        _lock_owner_titles(db, owner_id)
        db.execute(
            update(ResearchSession)
            .where(
                ResearchSession.id == session_uuid,
                ResearchSession.title_generated.is_(False),
            )
            .values(
                title=_unique_title(db, owner_id, title, exclude_id=session_uuid),
                title_generated=True,
            )
        )
        db.commit()


def attach_document_summary(owner_id, entry_id, document_id, summary):
    """Merge one per-document summary into an entry's saved results.

    The row is locked for the read-modify-write because the frontend fetches
    several summaries in parallel for the same entry.
    Returns True when the entry was found and updated.
    """
    entry_uuid = _as_uuid(entry_id)
    if entry_uuid is None:
        return False

    with SessionLocal() as db:
        entry = db.execute(
            select(ResearchSessionEntry)
            .join(ResearchSession, ResearchSession.id == ResearchSessionEntry.session_id)
            .where(
                ResearchSessionEntry.id == entry_uuid,
                ResearchSession.owner_id == owner_id,
                ResearchSession.deleted_at.is_(None),
            )
            .with_for_update(of=ResearchSessionEntry)
        ).scalar_one_or_none()
        if entry is None:
            return False

        snapshot = dict(entry.result_snapshot or {})
        results = list(snapshot.get("results") or [])
        changed = False
        for index, paper in enumerate(results):
            if isinstance(paper, dict) and str(paper.get("document_id")) == str(document_id):
                results[index] = {**paper, "summary": _json_safe(summary)}
                changed = True
        if changed:
            snapshot["results"] = results
            entry.result_snapshot = snapshot  # reassign so SQLAlchemy writes the JSONB
            db.commit()
        return changed


def _like_pattern(text):
    """A case-insensitive LIKE pattern matching `text` literally anywhere."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def list_sessions(owner_id, limit=30, offset=0, query=None):
    """Pinned sessions first, then most recent activity. Returns (items, has_more).

    With `query`, only sessions whose title or any question asked in them
    contains it (case-insensitive), most recent first. Each item then carries
    `matched_query`: the newest matching question, when the title itself
    doesn't match, so the UI can show why the chat was found.
    """
    query = (query or "").strip()
    with SessionLocal() as db:
        statement = select(ResearchSession).where(
            ResearchSession.owner_id == owner_id, ResearchSession.deleted_at.is_(None)
        )
        if not query:
            rows = db.execute(
                statement
                .order_by(ResearchSession.pinned.desc(), ResearchSession.last_activity_at.desc())
                .offset(offset)
                .limit(limit + 1)
            ).scalars().all()
            return [_summary_row(row) for row in rows[:limit]], len(rows) > limit

        pattern = _like_pattern(query)
        entry_match = (
            select(ResearchSessionEntry.id)
            .where(
                ResearchSessionEntry.session_id == ResearchSession.id,
                ResearchSessionEntry.query.ilike(pattern, escape="\\"),
            )
            .exists()
        )
        rows = db.execute(
            statement
            .where(ResearchSession.title.ilike(pattern, escape="\\") | entry_match)
            .order_by(ResearchSession.last_activity_at.desc())
            .offset(offset)
            .limit(limit + 1)
        ).scalars().all()

        needle = query.lower()
        unmatched_titles = [row.id for row in rows[:limit] if needle not in (row.title or "").lower()]
        matched_queries = {}
        if unmatched_titles:
            entries = db.execute(
                select(ResearchSessionEntry.session_id, ResearchSessionEntry.query)
                .where(
                    ResearchSessionEntry.session_id.in_(unmatched_titles),
                    ResearchSessionEntry.query.ilike(pattern, escape="\\"),
                )
                .order_by(ResearchSessionEntry.created_at.desc())
            ).all()
            for session_id, text in entries:
                matched_queries.setdefault(session_id, text)

        items = [
            {**_summary_row(row), "matched_query": matched_queries.get(row.id)}
            for row in rows[:limit]
        ]
    return items, len(rows) > limit


def get_session(owner_id, session_id):
    """One session with its entries and saved results, or None."""
    session_uuid = _as_uuid(session_id)
    if session_uuid is None:
        return None
    with SessionLocal() as db:
        session = db.execute(
            select(ResearchSession).where(
                ResearchSession.id == session_uuid,
                ResearchSession.owner_id == owner_id,
                ResearchSession.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        if session is None:
            return None
        return {
            **_summary_row(session),
            "entries": [
                {
                    "id": str(entry.id),
                    "query": entry.query,
                    "result_snapshot": entry.result_snapshot,
                    "created_at": entry.created_at.isoformat() if entry.created_at else None,
                }
                for entry in session.entries
            ],
        }


def update_session(owner_id, session_id, title=None, pinned=None):
    """Rename and/or pin. A rename marks the title as user-chosen. Returns row or None."""
    session_uuid = _as_uuid(session_id)
    if session_uuid is None:
        return None
    with SessionLocal() as db:
        session = db.execute(
            select(ResearchSession).where(
                ResearchSession.id == session_uuid,
                ResearchSession.owner_id == owner_id,
                ResearchSession.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        if session is None:
            return None
        if title is not None:
            _lock_owner_titles(db, owner_id)
            session.title = _unique_title(db, owner_id, title, exclude_id=session_uuid)
            # Stops a late model-generated title from overwriting the rename.
            session.title_generated = True
        if pinned is not None:
            session.pinned = pinned
        db.commit()
        db.refresh(session)
        return _summary_row(session)


def delete_session(owner_id, session_id):
    """Soft delete. Returns True when a session was deleted."""
    session_uuid = _as_uuid(session_id)
    if session_uuid is None:
        return False
    with SessionLocal() as db:
        result = db.execute(
            update(ResearchSession)
            .where(
                ResearchSession.id == session_uuid,
                ResearchSession.owner_id == owner_id,
                ResearchSession.deleted_at.is_(None),
            )
            .values(deleted_at=func.now())
        )
        db.commit()
        return result.rowcount > 0
