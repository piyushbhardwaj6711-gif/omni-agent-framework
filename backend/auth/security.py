"""Password hashing, JWT handling, refresh tokens, CSRF, and rate limiting.

Password hashing uses scrypt from the Python standard library (OWASP-approved
parameters: N=2^15, r=8, p=1, 32 MiB). Argon2id was the first choice, but this
host's Application Control policy blocks its native DLL, so a dependency-free
memory-hard KDF is used instead. The stored format includes parameters so hashes
can be upgraded transparently later.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Deque, Optional

import jwt

from config.settings import settings

# ---------------------------------------------------------------------------
# Cookies
# ---------------------------------------------------------------------------

REFRESH_COOKIE_NAME = "pondo_refresh"
CSRF_COOKIE_NAME = "pondo_csrf"
CSRF_HEADER_NAME = "X-CSRF-Token"
AUTH_COOKIE_PATH = "/api/auth"

# ---------------------------------------------------------------------------
# Passwords
# ---------------------------------------------------------------------------

_PASSWORD_MIN_LENGTH = 10
_PASSWORD_MAX_LENGTH = 128

# OWASP scrypt baseline.
_SCRYPT_N = 32768
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32
_SCRYPT_MAXMEM = 64 * 1024 * 1024
_SCRYPT_SALT_BYTES = 16


class PasswordPolicyError(ValueError):
    """Raised when a password does not meet the minimum policy."""


def validate_password_strength(password: str) -> None:
    if len(password) < _PASSWORD_MIN_LENGTH:
        raise PasswordPolicyError(
            f"Password must be at least {_PASSWORD_MIN_LENGTH} characters."
        )
    if len(password) > _PASSWORD_MAX_LENGTH:
        raise PasswordPolicyError(
            f"Password must be at most {_PASSWORD_MAX_LENGTH} characters."
        )
    has_letter = any(ch.isalpha() for ch in password)
    has_digit = any(ch.isdigit() for ch in password)
    if not (has_letter and has_digit):
        raise PasswordPolicyError(
            "Password must contain at least one letter and one number."
        )


def _scrypt(
    password: str,
    salt: bytes,
    *,
    n: int = _SCRYPT_N,
    r: int = _SCRYPT_R,
    p: int = _SCRYPT_P,
) -> bytes:
    return hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        dklen=_SCRYPT_DKLEN,
        maxmem=_SCRYPT_MAXMEM,
    )


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(_SCRYPT_SALT_BYTES)
    digest = _scrypt(password, salt)
    return "$".join(
        [
            "scrypt",
            str(_SCRYPT_N),
            str(_SCRYPT_R),
            str(_SCRYPT_P),
            base64.b64encode(salt).decode("ascii"),
            base64.b64encode(digest).decode("ascii"),
        ]
    )


def verify_password(password_hash: str, password: str) -> tuple[bool, bool]:
    """Return ``(valid, needs_rehash)`` without leaking hash internals."""
    try:
        algorithm, n_raw, r_raw, p_raw, salt_b64, digest_b64 = password_hash.split(
            "$", 5
        )
        if algorithm != "scrypt":
            return False, False
        n, r, p = int(n_raw), int(r_raw), int(p_raw)
        salt = base64.b64decode(salt_b64, validate=True)
        expected = base64.b64decode(digest_b64, validate=True)
        actual = _scrypt(password, salt, n=n, r=r, p=p)
    except (ValueError, TypeError):
        return False, False

    valid = hmac.compare_digest(actual, expected)
    needs_rehash = valid and (n, r, p) != (_SCRYPT_N, _SCRYPT_R, _SCRYPT_P)
    return valid, needs_rehash


# Computed lazily so importing the module does not pay the KDF cost.
_dummy_hash: Optional[str] = None


def burn_password_check(password: str) -> None:
    """Constant-ish work for unknown accounts to reduce timing enumeration."""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = hash_password(secrets.token_urlsafe(16))
    verify_password(_dummy_hash, password)


# ---------------------------------------------------------------------------
# JWT access tokens
# ---------------------------------------------------------------------------


class TokenError(Exception):
    """Invalid or expired token. ``code`` is safe to return to clients."""

    def __init__(self, code: str, message: str = "Invalid token.") -> None:
        super().__init__(message)
        self.code = code


def _jwt_secret() -> str:
    secret = (settings.jwt_secret or "").strip()
    if not secret:
        raise RuntimeError(
            "ESTATEIQ_JWT_SECRET is not configured. Authentication cannot run."
        )
    return secret


def create_access_token(
    *,
    user_id: str,
    workspace_id: str,
    role: str,
    session_id: Optional[str] = None,
) -> tuple[str, int]:
    """Return ``(token, expires_in_seconds)``."""
    now = datetime.now(timezone.utc)
    expires = now + timedelta(minutes=settings.access_token_minutes)
    payload = {
        "sub": user_id,
        "ws": workspace_id,
        "role": role,
        "typ": "access",
        "jti": uuid.uuid4().hex,
        "iat": now,
        "exp": expires,
        "iss": settings.jwt_issuer,
        "aud": settings.jwt_audience,
    }
    if session_id:
        payload["sid"] = session_id
    token = jwt.encode(payload, _jwt_secret(), algorithm="HS256")
    return token, settings.access_token_minutes * 60


def decode_access_token(token: str) -> dict:
    try:
        payload = jwt.decode(
            token,
            _jwt_secret(),
            algorithms=["HS256"],
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
            options={"require": ["sub", "ws", "role", "typ", "exp", "iat"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise TokenError("token_expired", "Session expired.") from exc
    except jwt.PyJWTError as exc:
        raise TokenError("invalid_token", "Invalid session token.") from exc

    if payload.get("typ") != "access":
        raise TokenError("invalid_token", "Invalid session token.")
    return payload


# ---------------------------------------------------------------------------
# Refresh tokens (opaque, stored hashed)
# ---------------------------------------------------------------------------


def new_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def csrf_matches(cookie_value: Optional[str], header_value: Optional[str]) -> bool:
    if not cookie_value or not header_value:
        return False
    return secrets.compare_digest(cookie_value, header_value)


# ---------------------------------------------------------------------------
# Cookie helpers
# ---------------------------------------------------------------------------


def auth_cookie_kwargs(max_age_seconds: int) -> dict:
    kwargs: dict = {
        "max_age": max_age_seconds,
        "path": AUTH_COOKIE_PATH,
        "secure": settings.cookie_secure,
        "samesite": "lax",
    }
    if settings.cookie_domain:
        kwargs["domain"] = settings.cookie_domain
    return kwargs


# ---------------------------------------------------------------------------
# In-process sliding-window rate limiter
# ---------------------------------------------------------------------------


class SlidingWindowLimiter:
    """Thread-safe limiter for auth endpoints.

    Single-process only. Replace with Redis when horizontally scaling.
    """

    def __init__(self) -> None:
        self._hits: dict[str, Deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, window_seconds: int) -> bool:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._hits.setdefault(key, deque())
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                return False
            bucket.append(now)
            if len(self._hits) > 10_000:  # opportunistic cleanup
                for stale in [k for k, v in self._hits.items() if not v or v[-1] < cutoff]:
                    self._hits.pop(stale, None)
            return True

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)


auth_rate_limiter = SlidingWindowLimiter()


def record_email_issued(purpose: str, email: str) -> None:
    """Start the server-side resend cooldown for an address/purpose pair.

    Called after a verification or invitation email is accepted by SMTP, so a
    user cannot request another message immediately even if the UI is bypassed.
    Unknown addresses are recorded by the resend endpoint too, which keeps the
    response indistinguishable from a known address.
    """
    if settings.resend_cooldown_seconds <= 0:
        return
    auth_rate_limiter.allow(
        f"resend:cooldown:{purpose}:{email}",
        1,
        settings.resend_cooldown_seconds,
    )
