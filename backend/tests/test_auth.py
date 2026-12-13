"""Authentication and authorization, without a database.

``user_for_token`` (the only DB lookup in the auth dependencies) is patched,
so these tests check the rules: who may call what.
"""

import pytest
from fastapi.testclient import TestClient

import auth.dependencies as deps
from auth.rate_limit import FailedAttemptLimiter
from auth.security import (
    email_error,
    hash_password,
    hash_session_token,
    password_error,
    verify_password,
)
from main import app

ADMIN = {"id": "00000000-0000-0000-0000-00000000000a", "email": "a@x.io", "full_name": "A",
         "role": "admin", "is_active": True, "created_at": None, "last_login_at": None}
USER = {**ADMIN, "id": "00000000-0000-0000-0000-00000000000b", "email": "u@x.io", "role": "user"}
TOKENS = {"admin-token": ADMIN, "user-token": USER}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(deps, "user_for_token", lambda token: TOKENS.get(token))
    return TestClient(app)


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


# ---- passwords and tokens -------------------------------------------------

def test_password_hash_round_trip_and_salting():
    first, second = hash_password("Secret123"), hash_password("Secret123")
    assert first != second  # random salt per hash
    assert first.startswith("scrypt$")
    assert verify_password("Secret123", first)
    assert not verify_password("secret123", first)


def test_verify_password_rejects_malformed_hash():
    assert not verify_password("anything", "not-a-hash")
    assert not verify_password("anything", "bcrypt$1$2$3$x$y")


def test_session_token_is_stored_hashed():
    assert hash_session_token("abc") == hash_session_token("abc")
    assert hash_session_token("abc") != "abc" and len(hash_session_token("abc")) == 64


@pytest.mark.parametrize("password, ok", [
    ("Admin@1234", True), ("abcdefg1", True),
    ("short1", False), ("allletters", False), ("12345678", False), ("a1" * 70, False),
])
def test_password_rules(password, ok):
    assert (password_error(password) is None) is ok


@pytest.mark.parametrize("email, ok", [
    ("ideoscribe.team@gmail.com", True), ("no-at-sign.com", False), ("a@b", False), ("a b@c.io", False), ("", False),
])
def test_email_rules(email, ok):
    assert (email_error(email) is None) is ok


def test_rate_limiter_locks_out_after_max_failures():
    limiter = FailedAttemptLimiter(max_failures=3, window_seconds=60)
    for _ in range(3):
        assert limiter.retry_after("ip:1") == 0
        limiter.record_failure("ip:1")
    assert limiter.retry_after("ip:1") > 0
    assert limiter.retry_after("ip:2") == 0
    limiter.reset("ip:1")
    assert limiter.retry_after("ip:1") == 0


# ---- authorization --------------------------------------------------------

SIGNED_IN_ROUTES = [("get", "/api/activity/"), ("post", "/api/v1/quick-tools/paper-analysis")]
ADMIN_ROUTES = [
    ("get", "/api/documents/"),
    ("get", "/api/processing/status"),
    ("get", "/api/research-gap/config"),
    ("get", "/api/users/"),
    ("post", "/api/discovery/"),
    ("post", "/api/downloads/"),
]


@pytest.mark.parametrize("method, path", SIGNED_IN_ROUTES + ADMIN_ROUTES + [("get", "/api/auth/me")])
def test_signed_out_requests_get_401(client, method, path):
    response = getattr(client, method)(path)
    assert response.status_code == 401
    assert response.headers.get("www-authenticate") == "Bearer"


@pytest.mark.parametrize("method, path", ADMIN_ROUTES)
def test_normal_user_is_forbidden_from_admin_routes(client, method, path):
    response = getattr(client, method)(path, headers=_auth("user-token"))
    assert response.status_code == 403


def test_unknown_or_expired_token_gets_401(client):
    assert client.get("/api/auth/me", headers=_auth("stale")).status_code == 401


def test_me_returns_the_signed_in_user(client):
    response = client.get("/api/auth/me", headers=_auth("user-token"))
    assert response.status_code == 200
    assert response.json()["role"] == "user"


def test_public_routes_stay_open(client):
    assert client.get("/health").status_code == 200


def test_register_rejects_a_role_field(client):
    response = client.post("/api/auth/register", json={
        "full_name": "Eve", "email": "eve@x.io", "password": "Password1", "role": "admin",
    })
    assert response.status_code == 422


def test_admin_cannot_demote_or_deactivate_self(client):
    for change in ({"role": "user"}, {"is_active": False}):
        response = client.patch(f"/api/users/{ADMIN['id']}", json=change, headers=_auth("admin-token"))
        assert response.status_code == 400


def test_normal_user_cannot_change_roles(client):
    response = client.patch(f"/api/users/{USER['id']}", json={"role": "admin"}, headers=_auth("user-token"))
    assert response.status_code == 403


def test_settings_routes_require_sign_in(client):
    assert client.patch("/api/auth/me", json={"full_name": "X"}).status_code == 401
    assert client.post("/api/auth/change-password", json={"current_password": "a", "new_password": "b"}).status_code == 401
    assert client.post("/api/auth/logout-others").status_code == 401


def test_profile_update_cannot_change_role(client):
    response = client.patch("/api/auth/me", json={"full_name": "X", "role": "admin"}, headers=_auth("user-token"))
    assert response.status_code == 422


# ---- guests ---------------------------------------------------------------

def test_guests_can_reach_search_page_routes(client):
    assert client.get("/api/speech/status").status_code == 200


def test_invalid_token_on_guest_route_is_401_not_guest(client):
    # A stale token must not silently turn the user into a guest.
    assert client.get("/api/speech/status").status_code == 200
    from api.client_identity import optional_client_id
    from fastapi import HTTPException
    from fastapi.security import HTTPAuthorizationCredentials
    with pytest.raises(HTTPException) as excinfo:
        deps.get_optional_user(HTTPAuthorizationCredentials(scheme="Bearer", credentials="stale"))
    assert excinfo.value.status_code == 401
    assert optional_client_id(None) is None
    assert optional_client_id(USER) == USER["id"]


def test_guest_quota_limits_guests_only(client):
    from fastapi import HTTPException
    from starlette.requests import Request
    from auth.guest_quota import guest_quota

    quota = guest_quota("test", 2, 60, "limit")
    request = Request({"type": "http", "client": ("10.0.0.9", 1), "headers": []})
    quota(request, None)
    quota(request, None)
    with pytest.raises(HTTPException) as excinfo:
        quota(request, None)
    assert excinfo.value.status_code == 429
    quota(request, USER)  # signed-in users are never limited


# ---- one-time codes ---------------------------------------------------------

def test_codes_are_six_digits_and_stored_salted():
    from auth.email_codes import _hash, _matches, new_code
    code = new_code()
    assert len(code) == 6 and code.isdigit()
    stored = _hash(code)
    assert code not in stored and _matches(code, stored)
    assert _hash(code) != stored  # fresh salt each time
    assert not _matches("000000" if code != "000000" else "111111", stored)


def test_code_routes_are_public_and_validate_email(client):
    for path in ("/api/auth/email-code", "/api/auth/password-reset"):
        assert client.post(path, json={"email": "not-an-email"}).status_code == 422


def test_shared_chat_route_is_public(client, monkeypatch):
    import api.routes.shared as shared
    monkeypatch.setattr(shared, "get_shared_chat", lambda token: None)
    assert client.get("/api/shared/unknown-token").status_code == 404


def test_share_management_requires_sign_in(client):
    assert client.post("/api/activity/00000000-0000-0000-0000-000000000001/share").status_code == 401
