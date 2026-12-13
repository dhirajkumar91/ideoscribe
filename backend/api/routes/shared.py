"""Public, read-only shared chats (no sign-in needed)."""

from fastapi import APIRouter, HTTPException

from api.routes.activity import _tidy_saved_summaries
from api.schemas.activity import SharedChatOut
from database.shared_chat_repository import get_shared_chat

router = APIRouter()


@router.get("/{token}", response_model=SharedChatOut)
def read_shared_chat(token: str):
    chat = get_shared_chat(token)
    if chat is None:
        raise HTTPException(status_code=404, detail="This shared chat doesn't exist or has been removed.")
    return _tidy_saved_summaries(chat)
