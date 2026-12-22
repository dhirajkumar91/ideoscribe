"""Recents: the caller's saved research sessions."""

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from api.client_identity import required_client_id
from api.schemas.activity import (
    ActivityDetail,
    ActivityItem,
    ActivityList,
    ActivityUpdate,
    ShareStatus,
)
from database.research_session_repository import (
    delete_session,
    find_session,
    get_session,
    list_sessions,
    update_session,
)
from database.shared_chat_repository import get_share, share_session, unshare_session
from summarization.research_brief import tidy_legacy_text

router = APIRouter()

_SUMMARY_TEXT_FIELDS = (
    "key_findings_methods_quantitative_highlights",
    "research_gaps_limitations",
    "actionable_research_directions",
)


def _tidy_saved_summaries(session):
    """Chats saved before summaries were cleaned can hold database ids and
    packed "1. a 2. b" lists; clean them on the way out (stored data is
    left as it is)."""
    for entry in session.get("entries") or []:
        snapshot = entry.get("result_snapshot")
        if not isinstance(snapshot, dict):
            continue
        for paper in snapshot.get("results") or []:
            summary = paper.get("summary") if isinstance(paper, dict) else None
            if not isinstance(summary, dict) or summary.get("brief"):
                continue
            if isinstance(summary.get("executive_synthesis"), str):
                summary["executive_synthesis"] = tidy_legacy_text(summary["executive_synthesis"])
            for key in _SUMMARY_TEXT_FIELDS:
                if isinstance(summary.get(key), str):
                    summary[key] = tidy_legacy_text(summary[key], as_points=True)
    return session


@router.get("/", response_model=ActivityList)
def list_activity(
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    q: str | None = Query(default=None, max_length=200, description="Search titles and questions."),
    client_id: str = Depends(required_client_id),
):
    items, has_more = list_sessions(client_id, limit=limit, offset=offset, query=q)
    return {"items": items, "has_more": has_more}


@router.get("/{session_id}", response_model=ActivityDetail)
def get_activity(session_id: str, client_id: str = Depends(required_client_id)):
    session = get_session(client_id, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    return _tidy_saved_summaries(session)


@router.patch("/{session_id}", response_model=ActivityItem)
def update_activity(
    session_id: str,
    changes: ActivityUpdate,
    client_id: str = Depends(required_client_id),
):
    if changes.title is None and changes.pinned is None:
        raise HTTPException(status_code=400, detail="Nothing to update.")
    session = update_session(client_id, session_id, title=changes.title, pinned=changes.pinned)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    return session


@router.delete("/{session_id}", status_code=204)
def delete_activity(session_id: str, client_id: str = Depends(required_client_id)):
    if not delete_session(client_id, session_id):
        raise HTTPException(status_code=404, detail="Session not found.")
    return Response(status_code=204)


# ---- Sharing: a public, read-only link to a snapshot of the chat ------------

@router.get("/{session_id}/share", response_model=ShareStatus)
def get_share_status(session_id: str, client_id: str = Depends(required_client_id)):
    if not find_session(client_id, session_id):
        raise HTTPException(status_code=404, detail="Session not found.")
    link = get_share(client_id, session_id)
    return {"shared": link is not None, "link": link}


@router.post("/{session_id}/share", response_model=ShareStatus)
def create_or_update_share(session_id: str, client_id: str = Depends(required_client_id)):
    """Creates the link, or updates its snapshot to include newer questions."""
    link = share_session(client_id, session_id)
    if link is None:
        raise HTTPException(status_code=404, detail="Session not found.")
    return {"shared": True, "link": link}


@router.delete("/{session_id}/share", status_code=204)
def delete_share(session_id: str, client_id: str = Depends(required_client_id)):
    unshare_session(client_id, session_id)
    return Response(status_code=204)
