"""Persistence for accounts and their login sessions.

Functions return plain dicts (never the password hash), so callers never
hold an ORM object past the end of its database session.
"""

import os
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import delete, func, or_, select
from sqlalchemy.exc import IntegrityError

from auth.security import hash_password, hash_session_token, new_session_token, normalize_email
from database.models.user import ROLE_ADMIN, ROLE_USER, ROLES, AuthSession, User
from database.session import SessionLocal

SESSION_DAYS = max(1, int(os.getenv("AUTH_SESSION_DAYS", "7")))


class EmailTakenError(Exception):
    """An account with this email already exists."""


class LastAdminError(Exception):
    """The change would leave no active administrator."""


def _now():
    return datetime.now(timezone.utc)


def _as_uuid(value):
    try:
        return UUID(str(value))
    except (ValueError, TypeError, AttributeError):
        return None


def public_user(user):
    return {
        "id": str(user.id),
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "is_active": user.is_active,
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
    }


def create_user(email, full_name, password=None, role=ROLE_USER, password_hash=None):
    """password_hash: an already-hashed password (sign-up confirmed by email
    stores the hash while waiting for the code)."""
    if role not in ROLES:
        raise ValueError(f"Unknown role: {role}")
    if password_hash is None:
        password_hash = hash_password(password)
    user = User(
        email=normalize_email(email),
        full_name=full_name.strip(),
        password_hash=password_hash,
        role=role,
        is_active=True,
    )
    with SessionLocal() as db:
        db.add(user)
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise EmailTakenError from exc
        db.refresh(user)
        return public_user(user)


def get_user_for_login(email):
    """The account with its password hash, for credential checks only."""
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == normalize_email(email)))
        if user is None:
            return None
        return {**public_user(user), "password_hash": user.password_hash}


def set_password(user_id, password):
    with SessionLocal() as db:
        user = db.get(User, _as_uuid(user_id))
        if user is None:
            return False
        user.password_hash = hash_password(password)
        db.commit()
        return True


def start_session(user_id):
    """Creates a login session and returns the raw bearer token (shown once)."""
    token = new_session_token()
    now = _now()
    with SessionLocal() as db:
        # Opportunistic clean-up so expired rows do not pile up.
        db.execute(delete(AuthSession).where(AuthSession.expires_at <= now))
        db.add(
            AuthSession(
                user_id=_as_uuid(user_id),
                token_hash=hash_session_token(token),
                expires_at=now + timedelta(days=SESSION_DAYS),
            )
        )
        user = db.get(User, _as_uuid(user_id))
        if user is not None:
            user.last_login_at = now
        db.commit()
    return token


def user_for_token(token):
    """The active account behind an unexpired token, or None."""
    if not token:
        return None
    with SessionLocal() as db:
        user = db.scalar(
            select(User)
            .join(AuthSession, AuthSession.user_id == User.id)
            .where(
                AuthSession.token_hash == hash_session_token(token),
                AuthSession.expires_at > _now(),
                User.is_active.is_(True),
            )
        )
        return public_user(user) if user else None


def end_session(token):
    with SessionLocal() as db:
        db.execute(delete(AuthSession).where(AuthSession.token_hash == hash_session_token(token)))
        db.commit()


def end_other_sessions(user_id, keep_token):
    """Signs the account out everywhere except the browser using keep_token."""
    with SessionLocal() as db:
        db.execute(
            delete(AuthSession).where(
                AuthSession.user_id == _as_uuid(user_id),
                AuthSession.token_hash != hash_session_token(keep_token),
            )
        )
        db.commit()


def get_password_hash(user_id):
    with SessionLocal() as db:
        user = db.get(User, _as_uuid(user_id))
        return user.password_hash if user else None


def update_profile(user_id, full_name):
    with SessionLocal() as db:
        user = db.get(User, _as_uuid(user_id))
        if user is None:
            return None
        user.full_name = full_name.strip()
        db.commit()
        db.refresh(user)
        return public_user(user)


def end_all_sessions(user_id):
    with SessionLocal() as db:
        db.execute(delete(AuthSession).where(AuthSession.user_id == _as_uuid(user_id)))
        db.commit()


def list_users(search=None, limit=50, offset=0):
    with SessionLocal() as db:
        query = select(User)
        count_query = select(func.count()).select_from(User)
        if search:
            pattern = f"%{search.strip().lower()}%"
            condition = or_(User.email.ilike(pattern), User.full_name.ilike(pattern))
            query = query.where(condition)
            count_query = count_query.where(condition)
        users = db.scalars(
            query.order_by(User.role, User.created_at.desc()).limit(limit).offset(offset)
        ).all()
        total = db.scalar(count_query) or 0
        return [public_user(user) for user in users], total


def update_user(user_id, role=None, is_active=None):
    """Changes role and/or active state. Returns the updated user, None if it
    does not exist; raises LastAdminError rather than remove the last admin.
    Deactivating signs the account out everywhere."""
    with SessionLocal() as db:
        user = db.get(User, _as_uuid(user_id), with_for_update=True)
        if user is None:
            return None

        new_role = role if role is not None else user.role
        new_active = is_active if is_active is not None else user.is_active
        if new_role not in ROLES:
            raise ValueError(f"Unknown role: {new_role}")

        loses_admin = user.role == ROLE_ADMIN and user.is_active and (new_role != ROLE_ADMIN or not new_active)
        if loses_admin:
            other_admins = db.scalar(
                select(func.count())
                .select_from(User)
                .where(User.role == ROLE_ADMIN, User.is_active.is_(True), User.id != user.id)
            )
            if not other_admins:
                raise LastAdminError

        user.role = new_role
        user.is_active = new_active
        if not new_active:
            db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
        db.commit()
        db.refresh(user)
        return public_user(user)
