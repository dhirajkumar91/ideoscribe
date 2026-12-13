"""Password hashing, session tokens and input rules.

Standard library only: scrypt for passwords (memory-hard, salted per user)
and random URL-safe bearer tokens of which only a SHA-256 hash is stored.
"""

import base64
import hashlib
import hmac
import re
import secrets

# scrypt cost: N=2^14, r=8, p=1 uses 16 MiB and ~50 ms per hash.
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 64
_SCRYPT_MAXMEM = 64 * 1024 * 1024
_SALT_BYTES = 16
_ALGORITHM = "scrypt"

PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128
EMAIL_MAX_LENGTH = 254
NAME_MAX_LENGTH = 120

# Deliberately simple: one "@", a dot in the domain, no spaces.
_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _b64(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _scrypt(password, salt, n, r, p, dklen):
    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        dklen=dklen,
        maxmem=_SCRYPT_MAXMEM,
    )


def hash_password(password):
    """Returns ``scrypt$N$r$p$salt$hash``; the parameters travel with the hash
    so the cost can be raised later without breaking existing accounts."""
    salt = secrets.token_bytes(_SALT_BYTES)
    digest = _scrypt(password, salt, _SCRYPT_N, _SCRYPT_R, _SCRYPT_P, _SCRYPT_DKLEN)
    return f"{_ALGORITHM}${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${_b64(salt)}${_b64(digest)}"


def verify_password(password, stored_hash):
    """Constant-time check; any malformed stored hash simply fails."""
    try:
        algorithm, n, r, p, salt, expected = stored_hash.split("$")
        if algorithm != _ALGORITHM:
            return False
        expected_bytes = _unb64(expected)
        digest = _scrypt(password, _unb64(salt), int(n), int(r), int(p), len(expected_bytes))
    except (ValueError, TypeError, AttributeError):
        return False
    return hmac.compare_digest(digest, expected_bytes)


# Verified against when the email is unknown, so a failed login takes the
# same time whether or not the account exists.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def burn_password_check(password):
    verify_password(password, _DUMMY_HASH)


def new_session_token():
    return secrets.token_urlsafe(32)


def hash_session_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def normalize_email(email):
    return (email or "").strip().lower()


def email_error(email):
    """None when acceptable, otherwise a message for the user."""
    if not email:
        return "Email is required."
    if len(email) > EMAIL_MAX_LENGTH or not _EMAIL_PATTERN.fullmatch(email):
        return "Enter a valid email address."
    return None


def password_error(password):
    """None when acceptable, otherwise a message for the user."""
    password = password or ""
    if len(password) < PASSWORD_MIN_LENGTH:
        return f"Password must be at least {PASSWORD_MIN_LENGTH} characters."
    if len(password) > PASSWORD_MAX_LENGTH:
        return f"Password must be at most {PASSWORD_MAX_LENGTH} characters."
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "Password must contain at least one letter and one number."
    return None
