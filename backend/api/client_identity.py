"""Who is making the request, as an owner id for saved data (Recents).

The owner is the signed-in user's id. Guests (no token) get None from
``optional_client_id``: their searches run but are not saved to Recents.
"""

from fastapi import Depends

from auth.dependencies import get_current_user, get_optional_user


def required_client_id(user: dict = Depends(get_current_user)):
    return user["id"]


def optional_client_id(user: dict | None = Depends(get_optional_user)):
    return user["id"] if user else None
