"""Accounts: password hashing, session tokens and input checks. Pure functions, no I/O.

Standard library only (RULES.md: no new runtime dependency):
- passwords: scrypt with a random 16-byte salt per user, stored as
  "scrypt$<n>$<r>$<p>$<salt b64>$<hash b64>", so the cost can be raised later
  without breaking existing hashes;
- sessions: a random 256-bit token in an HttpOnly cookie. The database keeps only its
  SHA-256, so a copy of the database cannot be used to sign in (ADR-007).
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets

ROLES = ("engineer", "reviewer")
SESSION_COOKIE = "rg_session"
SESSION_DAYS = 7

SCRYPT_N = 2 ** 15          # tests lower this to keep the suite fast; stored per hash
SCRYPT_R = 8
SCRYPT_P = 1
_MAXMEM = 128 * 1024 * 1024

USERNAME = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")
MIN_PASSWORD, MAX_PASSWORD = 8, 128


def username_problem(username: str) -> str | None:
    if not USERNAME.match(username or ""):
        return "A username has 3 to 32 characters: letters, digits, dot, dash or underscore."
    return None


def password_problem(password: str) -> str | None:
    if not MIN_PASSWORD <= len(password or "") <= MAX_PASSWORD:
        return f"A password has {MIN_PASSWORD} to {MAX_PASSWORD} characters."
    return None


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=_MAXMEM, dklen=32)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = _scrypt(password, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    return f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        actual = _scrypt(password, base64.b64decode(salt), int(n), int(r), int(p))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, base64.b64decode(digest))


_DUMMY: str | None = None


def burn_time(password: str) -> None:
    """Verify against a throw-away hash so an unknown username takes as long as a wrong password."""
    global _DUMMY
    if _DUMMY is None:
        _DUMMY = hash_password(secrets.token_hex(8))
    verify_password(password, _DUMMY)


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
