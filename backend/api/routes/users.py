"""User management. Every route here is admin-only (enforced in main.py)."""

from fastapi import APIRouter, Depends, HTTPException, Query, status

from api.schemas.auth import UserList, UserOut, UserUpdate
from auth.dependencies import require_admin
from auth.repository import LastAdminError, list_users, update_user

router = APIRouter()


@router.get("/", response_model=UserList)
def list_accounts(
    search: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
):
    items, total = list_users(search=search, limit=limit, offset=offset)
    return {"items": items, "total": total}


@router.patch("/{user_id}", response_model=UserOut)
def update_account(user_id: str, changes: UserUpdate, admin: dict = Depends(require_admin)):
    if changes.role is None and changes.is_active is None:
        raise HTTPException(status_code=422, detail="Nothing to change.")

    # An admin cannot lock themselves out by accident.
    if user_id == admin["id"] and (changes.role == "user" or changes.is_active is False):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot remove your own admin access or deactivate your own account.",
        )

    try:
        user = update_user(user_id, role=changes.role, is_active=changes.is_active)
    except LastAdminError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one active administrator must remain.",
        )
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found.")
    return user
