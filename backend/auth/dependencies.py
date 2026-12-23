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

import os
from dotenv import load_dotenv
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from auth.repository import user_for_token
from database.models.user import ROLE_ADMIN
from usage_tracking import set_current_user

# Ensure backend/.env settings (including DEV_AUTH_BYPASS=true and APP_ENV=development)
# are loaded before evaluating auth bypass dependencies.
load_dotenv(override=False)

# auto_error=False so a missing header gives our own 401 with WWW-Authenticate.
_bearer = HTTPBearer(auto_error=False, description="Session token from /api/auth/login")


# Synthetic local development user returned when authentication is bypassed for fast development.
DEV_USER = {
    "id": "00000000-0000-0000-0000-000000000001",
    "email": "dev@local.ideoscribe",
    "full_name": "Dev User",
    "role": ROLE_ADMIN,
    "is_active": True,
    "created_at": None,
    "last_login_at": None,
}


def is_dev_auth_bypass_enabled() -> bool:
    """Allow local development auth bypass via DEV_AUTH_BYPASS or TOPICDOC_DEV_AUTH_BYPASS outside production."""
    flag = (
        os.getenv("TOPICDOC_DEV_AUTH_BYPASS")
        or os.getenv("DEV_AUTH_BYPASS")
        or ""
    ).strip().lower()
    if flag not in {"1", "true", "yes"}:
        return False
    env_names = [
        os.getenv(k, "").strip().lower()
        for k in ("APP_ENV", "ENVIRONMENT", "NODE_ENV", "TOPICDOC_ENV")
        if os.getenv(k, "").strip()
    ]
    if any(val in {"prod", "production", "staging"} for val in env_names):
        raise RuntimeError("Development authentication bypass cannot be enabled in production/staging.")
    return "development" in env_names or "dev" in env_names or "local" in env_names


def _unauthorized(detail="Sign in to continue."):
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_bearer_token(credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)):
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        # Bypass missing bearer header when dev auth bypass is enabled for fast development.
        if is_dev_auth_bypass_enabled():
            return "dev-token"
        raise _unauthorized()
    return credentials.credentials


def get_current_user(token: str = Depends(get_bearer_token)):
    user = _user_for_request(token)
    set_current_user(user)  # AI use in this request counts towards their daily limit
    return user


def _user_for_request(token):
    # Turning off token enforcement when dev auth bypass is enabled for fast local development.
    if is_dev_auth_bypass_enabled():
        if token == "dev-token":
            return DEV_USER
        user = user_for_token(token)
        return user if user is not None else DEV_USER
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
        if is_dev_auth_bypass_enabled():
            set_current_user(DEV_USER)
            return DEV_USER
        return None
    return get_current_user(get_bearer_token(credentials))
