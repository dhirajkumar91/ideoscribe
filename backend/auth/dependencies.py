"""FastAPI dependencies for authentication (who are you?) and
authorization (may you do this?).

* ``get_optional_user`` - the signed-in account, or None for a guest (no
                          token). A token that is sent but invalid is a 401,
                          so the browser notices it was signed out.
* ``get_current_user``  - any signed-in, active account; otherwise 401.
* ``require_admin``     - an admin account; 401 if signed out, 403 if not admin.

The role is read from the database on every request, so promoting, demoting
or deactivating an account takes effect immediately.
"""

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from auth.repository import user_for_token
from database.models.user import ROLE_ADMIN

# auto_error=False so a missing header gives our own 401 with WWW-Authenticate.
_bearer = HTTPBearer(auto_error=False, description="Session token from /api/auth/login")


def _unauthorized(detail="Sign in to continue."):
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_bearer_token(credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)):
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise _unauthorized()
    return credentials.credentials


def get_current_user(token: str = Depends(get_bearer_token)):
    user = user_for_token(token)
    if user is None:
        raise _unauthorized("Your session has expired. Please sign in again.")
    return user


def require_admin(user: dict = Depends(get_current_user)):
    if user["role"] != ROLE_ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access is required.",
        )
    return user


def get_optional_user(credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)):
    if credentials is None or not credentials.credentials:
        return None
    return get_current_user(get_bearer_token(credentials))
