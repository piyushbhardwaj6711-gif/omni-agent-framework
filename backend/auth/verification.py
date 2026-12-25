"""Six-digit email verification codes.

Codes are generated with ``secrets``, stored only as an HMAC-SHA256 digest,
single-use, short-lived, and limited by attempt count. The plaintext code only
exists long enough to hand to the email transport.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from config.settings import settings
from db.base import utcnow
from db.models import EmailVerification

PURPOSE_SIGNUP = "signup"
PURPOSE_INVITE = "invite"
PURPOSES = frozenset({PURPOSE_SIGNUP, PURPOSE_INVITE})

_CODE_DIGITS = 6


class VerificationError(Exception):
    """Expected failure that is safe to describe to the client."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _secret() -> str:
    secret = (settings.email_code_secret or settings.jwt_secret or "").strip()
    if not secret:
        raise RuntimeError(
            "ESTATEIQ_JWT_SECRET or ESTATEIQ_EMAIL_CODE_SECRET is required "
            "to issue verification codes."
        )
    return secret


def generate_code() -> str:
    return f"{secrets.randbelow(10**_CODE_DIGITS):0{_CODE_DIGITS}d}"


def hash_code(code: str) -> str:
    return hmac.new(
        _secret().encode("utf-8"), code.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def issue_code(
    db: OrmSession,
    *,
    email: str,
    purpose: str,
    user_id: Optional[str] = None,
    invitation_id: Optional[str] = None,
    ttl_minutes: Optional[int] = None,
) -> tuple[str, datetime]:
    """Invalidate prior codes and issue a new one. Returns (plaintext, expiry)."""
    if purpose not in PURPOSES:
        raise ValueError(f"Unknown verification purpose: {purpose}")

    now = utcnow()
    prev_query = select(EmailVerification).where(
        EmailVerification.email == email,
        EmailVerification.purpose == purpose,
        EmailVerification.consumed_at.is_(None),
    )
    if purpose == PURPOSE_INVITE and invitation_id is not None:
        prev_query = prev_query.where(EmailVerification.invitation_id == invitation_id)
    previous = list(db.scalars(prev_query))
    for record in previous:
        record.consumed_at = now

    code = generate_code()
    expires_at = now + timedelta(
        minutes=ttl_minutes or settings.email_code_ttl_minutes
    )
    db.add(
        EmailVerification(
            id=uuid.uuid4().hex,
            email=email,
            purpose=purpose,
            user_id=user_id,
            invitation_id=invitation_id,
            code_hash=hash_code(code),
            expires_at=expires_at,
            attempts=0,
        )
    )
    db.flush()
    return code, expires_at


def _latest_code(
    db: OrmSession,
    *,
    email: str,
    purpose: str,
    invitation_id: Optional[str] = None,
) -> Optional[EmailVerification]:
    query = (
        select(EmailVerification)
        .where(
            EmailVerification.email == email,
            EmailVerification.purpose == purpose,
            EmailVerification.consumed_at.is_(None),
        )
        .order_by(EmailVerification.created_at.desc())
        .limit(1)
    )
    if invitation_id is not None:
        query = query.where(EmailVerification.invitation_id == invitation_id)
    return db.scalar(query)


def verify_code(
    db: OrmSession,
    *,
    email: str,
    purpose: str,
    code: str,
    invitation_id: Optional[str] = None,
) -> EmailVerification:
    """Check a code without consuming it. Failed attempts are persisted.

    The caller consumes the returned row after all related account changes have
    succeeded, so a crash cannot silently burn a valid code before a user is
    actually activated.
    """
    record = _latest_code(
        db, email=email, purpose=purpose, invitation_id=invitation_id
    )
    if record is None:
        # Burn comparable work even when no row exists.
        hmac.compare_digest(hash_code(code), "0" * 64)
        raise VerificationError(
            "invalid_code",
            "That code is not valid. Check the six digits and try again.",
        )

    if record.expires_at <= utcnow():
        record.consumed_at = utcnow()
        db.commit()
        raise VerificationError(
            "code_expired", "That code has expired. Request a new one."
        )

    if record.attempts >= settings.email_code_max_attempts:
        record.consumed_at = utcnow()
        db.commit()
        raise VerificationError(
            "too_many_attempts",
            "Too many incorrect attempts. Request a new code.",
        )

    expected = record.code_hash
    supplied = hash_code(code)
    if not hmac.compare_digest(supplied, expected):
        record.attempts += 1
        if record.attempts >= settings.email_code_max_attempts:
            record.consumed_at = utcnow()
            db.commit()
            raise VerificationError(
                "too_many_attempts",
                "Too many incorrect attempts. Request a new code.",
            )
        db.commit()
        raise VerificationError(
            "invalid_code",
            "That code is not valid. Check the six digits and try again.",
        )

    return record


def consume(record: EmailVerification) -> None:
    record.consumed_at = utcnow()
