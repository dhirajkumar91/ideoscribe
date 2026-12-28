"""Security & behavioral tests for backend/scripts/create_admin.py."""

from __future__ import annotations

import inspect

import pytest

from auth.repository import EmailTakenError, create_user as repo_create_user
from auth.security import hash_password, verify_password
from database.models.user import ROLE_ADMIN, ROLE_USER
from scripts import create_admin as admin_mod


def _wire_fake_repo(monkeypatch: pytest.MonkeyPatch, initial_records: dict[str, dict] | None = None):
    store: dict[str, dict] = {k: dict(v) for k, v in (initial_records or {}).items()}
    calls: list[str] = []

    def fake_get_user_for_login(email: str):
        calls.append(f"get:{email}")
        return dict(store[email]) if email in store else None

    def fake_create_user(email: str, full_name: str, password: str | None = None, role: str = ROLE_USER, **_kw):
        calls.append(f"create:{email}:{role}")
        if email in store:
            raise EmailTakenError
        rec = {
            "id": "00000000-0000-0000-0000-000000000201",
            "email": email,
            "full_name": full_name,
            "password_hash": hash_password(password),
            "role": role,
            "is_active": True,
        }
        store[email] = rec
        return {k: v for k, v in rec.items() if k != "password_hash"}

    def fake_update_user(user_id: str, role: str | None = None, is_active: bool | None = None):
        calls.append(f"update_user:{user_id}:{role}:{is_active}")
        for rec in store.values():
            if rec["id"] == user_id:
                if role is not None:
                    rec["role"] = role
                if is_active is not None:
                    rec["is_active"] = is_active
                return {k: v for k, v in rec.items() if k != "password_hash"}
        return None

    def fake_set_password(user_id: str, password: str):
        calls.append(f"set_password:{user_id}")
        for rec in store.values():
            if rec["id"] == user_id:
                rec["password_hash"] = hash_password(password)
                return True
        return False

    monkeypatch.setattr(admin_mod, "get_user_for_login", fake_get_user_for_login)
    monkeypatch.setattr(admin_mod, "create_user", fake_create_user)
    monkeypatch.setattr(admin_mod, "update_user", fake_update_user)
    monkeypatch.setattr(admin_mod, "set_password", fake_set_password)
    return store, calls


def _clear_admin_env(monkeypatch: pytest.MonkeyPatch):
    for key in ("ADMIN_EMAIL", "ADMIN_NAME", "ADMIN_PASSWORD"):
        monkeypatch.delenv(key, raising=False)


def test_no_hardcoded_default_credentials():
    assert not hasattr(admin_mod, "DEFAULT_ADMIN_PASSWORD")
    assert not hasattr(admin_mod, "DEFAULT_ADMIN_EMAIL")
    source = inspect.getsource(admin_mod)
    assert "DEFAULT_ADMIN_PASSWORD" not in source
    assert "DEFAULT_ADMIN_EMAIL" not in source


def test_first_admin_creation_with_env_password(monkeypatch: pytest.MonkeyPatch, capsys):
    _clear_admin_env(monkeypatch)
    store, calls = _wire_fake_repo(monkeypatch)
    monkeypatch.setenv("ADMIN_PASSWORD", "StrongPassword9")
    monkeypatch.setattr(admin_mod.sys, "argv", ["create_admin.py", "--email", "Lead@Example.org", "--name", "Lead Admin"])

    admin_mod.main()

    assert "lead@example.org" in store
    rec = store["lead@example.org"]
    assert rec["role"] == ROLE_ADMIN
    assert rec["is_active"] is True
    assert rec["full_name"] == "Lead Admin"
    assert verify_password("StrongPassword9", rec["password_hash"])
    assert "StrongPassword9" not in capsys.readouterr().out
    assert calls == ["get:lead@example.org", f"create:lead@example.org:{ROLE_ADMIN}"]


def test_first_admin_creation_interactive_password_and_mismatch_rejected(monkeypatch: pytest.MonkeyPatch):
    _clear_admin_env(monkeypatch)
    store, calls = _wire_fake_repo(monkeypatch)
    monkeypatch.setattr(admin_mod.sys, "argv", ["create_admin.py", "--email", "lead@example.org", "--name", "Lead"])

    answers = iter(["FirstStrong1", "DifferentStrong2"])
    monkeypatch.setattr(admin_mod.getpass, "getpass", lambda _prompt="": next(answers))
    with pytest.raises(SystemExit, match="Passwords do not match"):
        admin_mod.main()
    assert store == {}
    assert calls == ["get:lead@example.org"]

    answers = iter(["MatchingPass9", "MatchingPass9"])
    monkeypatch.setattr(admin_mod.getpass, "getpass", lambda _prompt="": next(answers))
    admin_mod.main()
    assert verify_password("MatchingPass9", store["lead@example.org"]["password_hash"])


def test_weak_password_and_invalid_email_rejected(monkeypatch: pytest.MonkeyPatch):
    _clear_admin_env(monkeypatch)
    store, calls = _wire_fake_repo(monkeypatch)

    monkeypatch.setattr(admin_mod.sys, "argv", ["create_admin.py", "--email", "not-an-email"])
    with pytest.raises(SystemExit, match="ADMIN_EMAIL"):
        admin_mod.main()
    assert calls == []

    monkeypatch.setenv("ADMIN_PASSWORD", "123")
    monkeypatch.setattr(admin_mod.sys, "argv", ["create_admin.py", "--email", "lead@example.org"])
    with pytest.raises(SystemExit):
        admin_mod.main()
    assert store == {}


def test_password_cli_flag_not_accepted_for_shell_history_safety(monkeypatch: pytest.MonkeyPatch):
    _clear_admin_env(monkeypatch)
    _wire_fake_repo(monkeypatch)
    monkeypatch.setattr(
        admin_mod.sys,
        "argv",
        ["create_admin.py", "--email", "lead@example.org", "--password", "LeakInHistory9"],
    )
    with pytest.raises(SystemExit) as excinfo:
        admin_mod.main()
    assert excinfo.value.code == 2


def test_existing_account_promotes_without_resetting_password_by_default(monkeypatch: pytest.MonkeyPatch, capsys):
    _clear_admin_env(monkeypatch)
    orig_hash = hash_password("OriginalPass9")
    store, calls = _wire_fake_repo(
        monkeypatch,
        {
            "member@example.org": {
                "id": "00000000-0000-0000-0000-000000000301",
                "email": "member@example.org",
                "full_name": "Original Member",
                "password_hash": orig_hash,
                "role": ROLE_USER,
                "is_active": False,
            }
        },
    )
    monkeypatch.setenv("ADMIN_PASSWORD", "ShouldNotBeUsed9")
    monkeypatch.setattr(admin_mod.sys, "argv", ["create_admin.py", "--email", "member@example.org"])

    admin_mod.main()

    rec = store["member@example.org"]
    assert rec["role"] == ROLE_ADMIN
    assert rec["is_active"] is True
    assert rec["full_name"] == "Original Member"
    assert rec["password_hash"] == orig_hash
    assert not any(c.startswith("set_password:") for c in calls)
    out = capsys.readouterr().out
    assert "already existed" in out
    assert "Password replaced" not in out


def test_existing_account_reset_password_requires_explicit_flag(monkeypatch: pytest.MonkeyPatch, capsys):
    _clear_admin_env(monkeypatch)
    orig_hash = hash_password("OriginalPass9")
    store, calls = _wire_fake_repo(
        monkeypatch,
        {
            "admin@example.org": {
                "id": "00000000-0000-0000-0000-000000000302",
                "email": "admin@example.org",
                "full_name": "Existing Admin",
                "password_hash": orig_hash,
                "role": ROLE_ADMIN,
                "is_active": True,
            }
        },
    )
    monkeypatch.setenv("ADMIN_PASSWORD", "ReplacementPass9")
    monkeypatch.setattr(
        admin_mod.sys,
        "argv",
        ["create_admin.py", "--email", "admin@example.org", "--reset-password"],
    )

    admin_mod.main()

    rec = store["admin@example.org"]
    assert verify_password("ReplacementPass9", rec["password_hash"])
    assert any(c.startswith("set_password:") for c in calls)
    assert "Password replaced" in capsys.readouterr().out
    assert "ReplacementPass9" not in capsys.readouterr().out


def test_concurrent_email_taken_race_exits_cleanly(monkeypatch: pytest.MonkeyPatch):
    _clear_admin_env(monkeypatch)
    monkeypatch.setenv("ADMIN_PASSWORD", "StrongPassword9")
    monkeypatch.setattr(admin_mod.sys, "argv", ["create_admin.py", "--email", "race@example.org"])
    monkeypatch.setattr(admin_mod, "get_user_for_login", lambda _email: None)

    def raise_taken(*_args, **_kwargs):
        raise EmailTakenError

    monkeypatch.setattr(admin_mod, "create_user", raise_taken)
    with pytest.raises(SystemExit, match="registered at the same moment"):
        admin_mod.main()


def test_default_repository_user_role_prevents_unintended_privilege_escalation():
    sig = inspect.signature(repo_create_user)
    assert sig.parameters["role"].default == ROLE_USER
