"""One-time codes sent by email (OTP) and short-lived one-time tokens.

* 6-digit codes, valid for 10 minutes, 5 wrong tries each.
* Asking again replaces the previous code; at most one send per minute and
  5 per hour for the same email and purpose.
* Only a salted SHA-256 of each code is stored.
"""

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update

from database.models.email_code import EmailCode
from database.session import SessionLocal

CODE_TTL = timedelta(minutes=10)
TOKEN_TTL = timedelta(minutes=15)
MAX_ATTEMPTS = 5
RESEND_COOLDOWN = timedelta(seconds=60)
MAX_SENDS_PER_HOUR = 5


class CodeError(Exception):
    """The code cannot be used; the message is written for the user."""


class CooldownError(Exception):
    def __init__(self, retry_after):
        super().__init__(retry_after)
        self.retry_after = retry_after


def _now():
    return datetime.now(timezone.utc)


def _hash(code, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.sha256(f"{salt}:{code}".encode("utf-8")).hexdigest()
    return f"{salt}${digest}"


def _matches(code, stored):
    try:
        salt, _ = stored.split("$", 1)
    except ValueError:
        return False
    return hmac.compare_digest(_hash(code, salt), stored)


def new_code():
    return f"{secrets.randbelow(10**6):06d}"


def _issue(email, purpose, secret, ttl, payload, rate_limited):
    now = _now()
    with SessionLocal() as db:
        if rate_limited:
            recent = db.scalars(
                select(EmailCode.created_at)
                .where(
                    EmailCode.email == email,
                    EmailCode.purpose == purpose,
                    EmailCode.created_at > now - timedelta(hours=1),
                )
                .order_by(EmailCode.created_at.desc())
            ).all()
            if recent and now - recent[0] < RESEND_COOLDOWN:
                raise CooldownError(int((RESEND_COOLDOWN - (now - recent[0])).total_seconds()) + 1)
            if len(recent) >= MAX_SENDS_PER_HOUR:
                raise CooldownError(int((recent[-1] + timedelta(hours=1) - now).total_seconds()) + 1)

        # Only the newest code for an email and purpose works.
        db.execute(
            update(EmailCode)
            .where(EmailCode.email == email, EmailCode.purpose == purpose, EmailCode.consumed_at.is_(None))
            .values(consumed_at=now)
        )
        db.add(
            EmailCode(
                email=email,
                purpose=purpose,
                code_hash=_hash(secret),
                payload=payload,
                expires_at=now + ttl,
            )
        )
        db.commit()


def issue_code(email, purpose, payload=None):
    """Creates a code and returns it (to be emailed). Raises CooldownError."""
    code = new_code()
    _issue(email, purpose, code, CODE_TTL, payload, rate_limited=True)
    return code


def issue_token(email, purpose, payload=None):
    """A one-time token for a follow-up step (not emailed, not rate limited)."""
    token = secrets.token_urlsafe(32)
    _issue(email, purpose, token, TOKEN_TTL, payload, rate_limited=False)
    return token


def verify(email, purpose, secret):
    """Uses up a valid code and returns its payload (or {}). Raises CodeError."""
    secret = (secret or "").strip()
    now = _now()
    with SessionLocal() as db:
        row = db.scalar(
            select(EmailCode)
            .where(EmailCode.email == email, EmailCode.purpose == purpose, EmailCode.consumed_at.is_(None))
            .order_by(EmailCode.created_at.desc())
            .limit(1)
            .with_for_update()
        )
        if row is None or row.expires_at <= now:
            raise CodeError("This code has expired. Request a new one.")
        if row.attempts >= MAX_ATTEMPTS:
            raise CodeError("Too many incorrect attempts. Request a new code.")
        if not secret or not _matches(secret, row.code_hash):
            row.attempts += 1
            left = MAX_ATTEMPTS - row.attempts
            db.commit()
            if left <= 0:
                raise CodeError("Too many incorrect attempts. Request a new code.")
            raise CodeError(f"That code is incorrect. {left} attempt{'s' if left != 1 else ''} left.")
        row.consumed_at = now
        payload = row.payload or {}
        db.commit()
        return payload


def purge_expired():
    """Housekeeping: drop codes older than a day."""
    with SessionLocal() as db:
        db.execute(
            EmailCode.__table__.delete().where(EmailCode.created_at < func.now() - timedelta(days=1))
        )
        db.commit()
