"""Security & behavioral tests for backend/scripts/seed_admin.py."""

from __future__ import annotations

import logging

import pytest

from auth.repository import EmailTakenError
from auth.security import hash_password, verify_password
from scripts import seed_admin as seed_mod


def _wire_fake_repo(monkeypatch: pytest.MonkeyPatch, initial_records: dict[str, dict] | None = None):
    store: dict[str, dict] = dict(initial_records or {})
    calls: list[str] = []

    def fake_get_user_for_login(email: str):
        calls.append(f"get:{email}")
        return dict(store[email]) if email in store else None

    def fake_create_user(email: str, full_name: str, password: str | None = None, role: str = "user", **_kw):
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
        calls.append(f"update_user:{user_id}")
        for rec in store.values():
            if rec["id"] == user_id:
                if role is not None:
                    rec["role"] = role
                if is_active is not None:
                    rec["is_active"] = is_active
                return {k: v for k, v in rec.items() if k != "password_hash"}
        return None

    def fake_update_profile(user_id: str, full_name: str):
        calls.append(f"update_profile:{user_id}")
        for rec in store.values():
            if rec["id"] == user_id:
                rec["full_name"] = full_name
                return {k: v for k, v in rec.items() if k != "password_hash"}
        return None

    def fake_set_password(user_id: str, password: str):
        calls.append(f"set_password:{user_id}")
        for rec in store.values():
            if rec["id"] == user_id:
                rec["password_hash"] = hash_password(password)
                return True
        return False

    monkeypatch.setattr(seed_mod, "get_user_for_login", fake_get_user_for_login)
    monkeypatch.setattr(seed_mod, "create_user", fake_create_user)
    monkeypatch.setattr(seed_mod, "update_user", fake_update_user)
    monkeypatch.setattr(seed_mod, "update_profile", fake_update_profile)
    monkeypatch.setattr(seed_mod, "set_password", fake_set_password)
    return store, calls


def _set_dev_env(monkeypatch: pytest.MonkeyPatch, env_value: str = "development"):
    for key in ("APP_ENV", "ENVIRONMENT", "TOPICDOC_ENV", "NODE_ENV"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("APP_ENV", env_value)
    monkeypatch.delenv("ADMIN_EMAIL", raising=False)
    monkeypatch.delenv("ADMIN_NAME", raising=False)
    monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    monkeypatch.delenv("ADMIN_RECOVERY_PRODUCTION_OVERRIDE", raising=False)


# 1. Successful initial admin creation + no hardcoded default password attribute
def test_successful_initial_admin_creation_and_no_default_password(monkeypatch: pytest.MonkeyPatch):
    assert not hasattr(seed_mod, "DEFAULT_ADMIN_PASSWORD")
    assert not hasattr(seed_mod, "DEFAULT_ADMIN_EMAIL")
    _set_dev_env(monkeypatch, "development")
    store, _ = _wire_fake_repo(monkeypatch)

    result = seed_mod.bootstrap_initial_admin(
        email="lead@example.org",
        full_name="Lead Researcher",
        password="StrongPassword9",
        confirm=True,
    )
    assert result["action"] == "created"
    assert result["role"] == "admin"
    assert result["is_active"] is True
    assert store["lead@example.org"]["password_hash"].startswith("scrypt$")
    assert verify_password("StrongPassword9", store["lead@example.org"]["password_hash"])


# 2. Missing password rejected
def test_missing_password_rejected(monkeypatch: pytest.MonkeyPatch):
    _set_dev_env(monkeypatch, "development")
    store, calls = _wire_fake_repo(monkeypatch)

    with pytest.raises(seed_mod.BootstrapValidationError):
        seed_mod.bootstrap_initial_admin(
            email="lead@example.org",
            full_name="Lead Researcher",
            password="",
            confirm=True,
        )
    monkeypatch.setenv("ADMIN_PASSWORD", "")
    with pytest.raises(seed_mod.BootstrapValidationError):
        seed_mod.bootstrap_initial_admin(
            email="lead@example.org",
            full_name="Lead Researcher",
            confirm=True,
        )
    assert store == {}
    assert calls == []


# 3. Password mismatch rejected (interactive getpass)
def test_password_mismatch_rejected(monkeypatch: pytest.MonkeyPatch):
    _set_dev_env(monkeypatch, "development")
    store, calls = _wire_fake_repo(monkeypatch)

    monkeypatch.setattr(seed_mod.sys.stdin, "isatty", lambda: True)
    answers = iter(["FirstStrong1", "DifferentStrong2"])
    monkeypatch.setattr(seed_mod.getpass, "getpass", lambda _prompt="": next(answers))

    with pytest.raises(seed_mod.BootstrapValidationError, match="do not match"):
        seed_mod.bootstrap_initial_admin(
            email="lead@example.org",
            full_name="Lead Researcher",
            confirm=True,
        )
    assert store == {}
    assert calls == []


# 4. Existing ordinary user is never promoted, activated, renamed, or password-changed
def test_existing_ordinary_user_protected(monkeypatch: pytest.MonkeyPatch):
    _set_dev_env(monkeypatch, "development")
    orig_hash = hash_password("CollaboratorPass1")
    store, calls = _wire_fake_repo(
        monkeypatch,
        {
            "collab@example.org": {
                "id": "00000000-0000-0000-0000-000000000301",
                "email": "collab@example.org",
                "full_name": "Original Collaborator",
                "password_hash": orig_hash,
                "role": "user",
                "is_active": True,
            }
        },
    )

    with pytest.raises(seed_mod.AccountExistsError):
        seed_mod.bootstrap_initial_admin(
            email="collab@example.org",
            full_name="Overwritten Name",
            password="AttackerPassword9",
            confirm=True,
        )

    rec = store["collab@example.org"]
    assert rec["role"] == "user"
    assert rec["full_name"] == "Original Collaborator"
    assert rec["password_hash"] == orig_hash
    assert not any(c.startswith(("update_", "set_password")) for c in calls)


# 5. Existing administrator is protected
def test_existing_administrator_protected(monkeypatch: pytest.MonkeyPatch):
    _set_dev_env(monkeypatch, "development")
    orig_hash = hash_password("ExistingAdminPass1")
    store, calls = _wire_fake_repo(
        monkeypatch,
        {
            "admin@example.org": {
                "id": "00000000-0000-0000-0000-000000000302",
                "email": "admin@example.org",
                "full_name": "Existing Admin",
                "password_hash": orig_hash,
                "role": "admin",
                "is_active": True,
            }
        },
    )

    with pytest.raises(seed_mod.AccountExistsError):
        seed_mod.bootstrap_initial_admin(
            email="admin@example.org",
            full_name="Hijacked Admin",
            password="NewPassword9",
            confirm=True,
        )

    assert store["admin@example.org"]["password_hash"] == orig_hash
    assert store["admin@example.org"]["full_name"] == "Existing Admin"
    assert not any(c.startswith(("update_", "set_password")) for c in calls)


# 6. Attempted automatic privilege escalation on deactivated/ordinary user fails
def test_privilege_escalation_attempt_blocked_on_bootstrap_and_unconfirmed_recovery(monkeypatch: pytest.MonkeyPatch):
    _set_dev_env(monkeypatch, "development")
    orig_hash = hash_password("UserOriginal1")
    store, _ = _wire_fake_repo(
        monkeypatch,
        {
            "user@example.org": {
                "id": "00000000-0000-0000-0000-000000000303",
                "email": "user@example.org",
                "full_name": "Ordinary User",
                "password_hash": orig_hash,
                "role": "user",
                "is_active": False,
            }
        },
    )

    # Normal bootstrap cannot reactivate or escalate
    with pytest.raises(seed_mod.AccountExistsError):
        seed_mod.bootstrap_initial_admin(
            email="user@example.org",
            full_name="Escalated",
            password="EscalatedPass9",
            confirm=True,
        )
    assert store["user@example.org"]["role"] == "user"
    assert store["user@example.org"]["is_active"] is False

    # Separate recovery rejects non-admin promotion without explicit --authorize-promotion
    with pytest.raises(seed_mod.ConfirmationRequiredError):
        seed_mod.recover_admin_account(
            email="user@example.org",
            authorize_promotion=False,
            confirm=True,
        )
    assert store["user@example.org"]["role"] == "user"


# 7. Attempted password reset rejected during initial bootstrap CLI and function
def test_attempted_password_reset_blocked_during_bootstrap(monkeypatch: pytest.MonkeyPatch, capsys):
    _set_dev_env(monkeypatch, "development")
    orig_hash = hash_password("OriginalSecret1")
    store, _ = _wire_fake_repo(
        monkeypatch,
        {
            "admin@example.org": {
                "id": "00000000-0000-0000-0000-000000000304",
                "email": "admin@example.org",
                "full_name": "Admin",
                "password_hash": orig_hash,
                "role": "admin",
                "is_active": True,
            }
        },
    )
    monkeypatch.setenv("ADMIN_PASSWORD", "ReplacementSecret9")
    rc = seed_mod.main(["--email", "admin@example.org", "--name", "Admin", "--reset-password", "--yes"])
    assert rc == 2
    assert "require --recover" in capsys.readouterr().err
    assert store["admin@example.org"]["password_hash"] == orig_hash


# 8. Production environment rejection (even when DB_HOST=localhost)
def test_production_environment_rejected_even_with_localhost_db(monkeypatch: pytest.MonkeyPatch):
    _set_dev_env(monkeypatch, "production")
    monkeypatch.setenv("DB_HOST", "localhost")
    monkeypatch.setenv("DATABASE_URL", "postgresql://postgres:pw@localhost:5432/mydb")
    store, calls = _wire_fake_repo(monkeypatch)

    with pytest.raises(seed_mod.EnvironmentPolicyError, match="production"):
        seed_mod.bootstrap_initial_admin(
            email="admin@example.org",
            full_name="Prod Admin",
            password="ProdPassword9",
            confirm=True,
        )
    assert store == {}
    assert calls == []

    # Production recovery is also blocked without BOTH override flag and env override
    with pytest.raises(seed_mod.EnvironmentPolicyError):
        seed_mod.recover_admin_account(
            email="admin@example.org",
            reset_password=False,
            allow_production_override=True,
            confirm=True,
        )


# 9. Concurrent bootstrap race (EmailTakenError) aborts cleanly without mutating existing record
def test_concurrent_bootstrap_race_aborts_safely(monkeypatch: pytest.MonkeyPatch):
    _set_dev_env(monkeypatch, "staging")
    store, _ = _wire_fake_repo(monkeypatch)

    winner_hash = hash_password("WinnerSecret1")

    def race_create_user(email: str, full_name: str, password: str | None = None, role: str = "user", **_kw):
        store[email] = {
            "id": "00000000-0000-0000-0000-000000000999",
            "email": email,
            "full_name": "Winner Admin",
            "password_hash": winner_hash,
            "role": "admin",
            "is_active": True,
        }
        raise EmailTakenError

    monkeypatch.setattr(seed_mod, "create_user", race_create_user)

    with pytest.raises(seed_mod.AccountExistsError, match="concurrently"):
        seed_mod.bootstrap_initial_admin(
            email="race@example.org",
            full_name="Loser Admin",
            password="LoserPassword9",
            confirm=True,
        )

    assert store["race@example.org"]["full_name"] == "Winner Admin"
    assert store["race@example.org"]["password_hash"] == winner_hash


# 10. No secret exposure in logs or CLI output
def test_no_secret_exposure_in_logs_or_output(monkeypatch: pytest.MonkeyPatch, caplog, capsys):
    _set_dev_env(monkeypatch, "development")
    secret_pw = "UltraSecretAdminPass99!"
    monkeypatch.setenv("ADMIN_EMAIL", "audit@example.org")
    monkeypatch.setenv("ADMIN_NAME", "Audit Admin")
    monkeypatch.setenv("ADMIN_PASSWORD", secret_pw)
    store, _ = _wire_fake_repo(monkeypatch)

    with caplog.at_level(logging.INFO, logger="ideoscribe.scripts.seed_admin"):
        rc = seed_mod.main(["--yes"])

    assert rc == 0
    captured = capsys.readouterr()
    combined = f"{captured.out}\n{captured.err}\n{caplog.text}"
    stored_hash = store["audit@example.org"]["password_hash"]

    assert secret_pw not in combined
    assert stored_hash not in combined
    assert "scrypt$" not in combined
    assert "event=admin_bootstrap_created" in caplog.text
