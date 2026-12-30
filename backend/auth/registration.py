"""Public signup, email verification, and workspace invitations.

This module is additive to the original auth service. It never issues a session
before an email code is verified, and it never returns the code to the client.
"""

from __future__ import annotations

import functools
import re
import threading
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Optional

from sqlalchemy import select, update
from sqlalchemy.orm import Session as OrmSession

from auth import email as email_delivery
from auth import service as auth_service
from auth.permissions import ROLE_ADMIN, ROLE_OWNER
from auth.security import (
    PasswordPolicyError,
    record_email_issued,
    validate_password_strength,
)
from auth.verification import (
    PURPOSE_INVITE,
    PURPOSE_SIGNUP,
    VerificationError,
    consume,
    issue_code,
    verify_code,
)
from config.settings import settings
from db.base import utcnow
from db.models import EmailVerification, Invitation, Membership, User, Workspace


class RegistrationError(Exception):
    """Base class for expected registration failures."""

    code = "registration_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class EmailInUse(RegistrationError):
    code = "email_in_use"


class AlreadyVerified(RegistrationError):
    code = "already_verified"


class MembershipExists(RegistrationError):
    code = "membership_exists"


class InvitationNotFound(RegistrationError):
    code = "invitation_not_found"


class InvalidInvitationRole(RegistrationError):
    code = "invalid_role"


class ResendTooSoon(RegistrationError):
    code = "resend_too_soon"


# Verification mutates several rows and must behave as one unit. This lock
# serialises the in-process path (important for SQLite, which can raise a stale
# snapshot error when two writers race). The atomic claims below also protect
# against concurrent requests handled by different worker processes.
_VERIFICATION_LOCK = threading.Lock()


def _serialized_verification(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        with _VERIFICATION_LOCK:
            return func(*args, **kwargs)

    return wrapper


@dataclass
class VerificationChallenge:
    email: str
    purpose: str
    expires_in: int


@dataclass
class InvitationStart:
    invitation: Invitation
    challenge: VerificationChallenge


@dataclass
class MemberRecord:
    membership: Membership
    user: User


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return slug or "workspace"


def _unique_slug(db: OrmSession, base: str) -> str:
    slug_base = _slugify(base)
    slug = slug_base
    suffix = 2
    while db.scalar(select(Workspace.id).where(Workspace.slug == slug)) is not None:
        slug = f"{slug_base}-{suffix}"
        suffix += 1
    return slug


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def _guard_email_configured() -> None:
    email_delivery.ensure_configured()


def _send_code(
    *,
    email: str,
    code: str,
    purpose: str,
    workspace_name: Optional[str],
) -> None:
    email_delivery.send_verification_code(
        to_email=email,
        code=code,
        purpose=purpose,
        workspace_name=workspace_name,
    )
    record_email_issued(purpose, email)


def start_signup(
    db: OrmSession,
    *,
    name: str,
    email: str,
    password: str,
    workspace_name: Optional[str],
    ip_address: Optional[str],
) -> VerificationChallenge:
    """Create a pending workspace + owner and email a verification code."""
    _guard_email_configured()
    validate_password_strength(password)
    email = auth_service.normalize_email(email)

    existing = auth_service.get_user_by_email(db, email)
    if existing is not None and existing.email_verified_at is not None:
        raise EmailInUse("An account with this email already exists. Sign in instead.")

    if existing is not None:
        # Enforce cooldown on repeated /signup for unverified addresses so callers
        # cannot bypass /resend-verification throttling.
        from auth.security import auth_rate_limiter
        seconds = settings.resend_cooldown_seconds
        if seconds > 0 and not auth_rate_limiter.allow(
            f"resend:cooldown:{PURPOSE_SIGNUP}:{email}", 1, seconds
        ):
            raise ResendTooSoon(
                f"Please wait {seconds} seconds before requesting another code."
            )
        # C4 fix: overwrite pre-planted unverified signup credentials and pending
        # workspace name so an attacker cannot pre-hijack a victim's email before
        # verification (matching accept_invitation behavior).
        display_name = (workspace_name or "PONDO Workspace").strip() or "PONDO Workspace"
        existing.name = name.strip()[:160]
        existing.password_hash = auth_service.hash_password(password)
        pending_membership = db.scalar(
            select(Membership)
            .where(Membership.user_id == existing.id, Membership.status == "pending")
            .order_by(Membership.created_at.asc())
            .limit(1)
        )
        pending_ws_name: Optional[str] = None
        if pending_membership is not None:
            pending_ws = db.get(Workspace, pending_membership.workspace_id)
            if pending_ws is not None:
                pending_ws.name = display_name[:160]
                pending_ws_name = pending_ws.name
        code, _expires = issue_code(
            db,
            email=email,
            purpose=PURPOSE_SIGNUP,
            user_id=existing.id,
        )
        db.commit()
        _send_code(email=email, code=code, purpose=PURPOSE_SIGNUP, workspace_name=pending_ws_name)
        return VerificationChallenge(
            email=email,
            purpose=PURPOSE_SIGNUP,
            expires_in=settings.email_code_ttl_minutes * 60,
        )

    display_name = (workspace_name or "PONDO Workspace").strip() or "PONDO Workspace"
    workspace = Workspace(
        id=_new_id("ws"),
        name=display_name[:160],
        slug=_unique_slug(db, display_name)[:160],
        industry="general",
    )
    db.add(workspace)
    db.flush()

    user = User(
        id=_new_id("user"),
        email=email,
        name=name.strip()[:160],
        password_hash=auth_service.hash_password(password),
        email_verified_at=None,
    )
    db.add(user)
    db.flush()

    membership = Membership(
        id=uuid.uuid4().hex,
        workspace_id=workspace.id,
        user_id=user.id,
        role=ROLE_OWNER,
        status="pending",
    )
    db.add(membership)
    db.flush()

    code, _expires = issue_code(
        db,
        email=email,
        purpose=PURPOSE_SIGNUP,
        user_id=user.id,
    )
    auth_service.record_audit(
        db,
        event="signup_started",
        user_id=user.id,
        workspace_id=workspace.id,
        ip_address=ip_address,
        detail={"email": email},
    )
    db.commit()

    _send_code(
        email=email,
        code=code,
        purpose=PURPOSE_SIGNUP,
        workspace_name=workspace.name,
    )
    return VerificationChallenge(
        email=email,
        purpose=PURPOSE_SIGNUP,
        expires_in=settings.email_code_ttl_minutes * 60,
    )


def resend_code(
    db: OrmSession,
    *,
    email: str,
    purpose: str,
    ip_address: Optional[str],
) -> VerificationChallenge:
    """Send a fresh code when an eligible pending signup/invite exists.

    The response is intentionally the same whether or not the address exists,
    to avoid turning this endpoint into an account-enumeration oracle.
    """
    _guard_email_configured()
    email = auth_service.normalize_email(email)
    expires_in = settings.email_code_ttl_minutes * 60

    if purpose == PURPOSE_SIGNUP:
        user = auth_service.get_user_by_email(db, email)
        if user is not None and user.email_verified_at is None:
            code, _ = issue_code(
                db, email=email, purpose=PURPOSE_SIGNUP, user_id=user.id
            )
            db.commit()
            _send_code(
                email=email, code=code, purpose=PURPOSE_SIGNUP, workspace_name=None
            )
            auth_service.record_audit(
                db,
                event="signup_code_resent",
                user_id=user.id,
                ip_address=ip_address,
            )
            db.commit()
    elif purpose == PURPOSE_INVITE:
        invitation = _latest_pending_invitation(db, email)
        if invitation is not None:
            workspace = db.get(Workspace, invitation.workspace_id)
            code, _ = issue_code(
                db,
                email=email,
                purpose=PURPOSE_INVITE,
                invitation_id=invitation.id,
            )
            db.commit()
            _send_code(
                email=email,
                code=code,
                purpose=PURPOSE_INVITE,
                workspace_name=workspace.name if workspace else None,
            )
            auth_service.record_audit(
                db,
                event="invitation_code_resent",
                workspace_id=invitation.workspace_id,
                ip_address=ip_address,
            )
            db.commit()

    return VerificationChallenge(email=email, purpose=purpose, expires_in=expires_in)


@_serialized_verification
def verify_signup(
    db: OrmSession,
    *,
    email: str,
    code: str,
    ip_address: Optional[str],
    user_agent: Optional[str],
) -> auth_service.AuthResult:
    email = auth_service.normalize_email(email)
    user = auth_service.get_user_by_email(db, email)
    if user is None:
        raise VerificationError(
            "invalid_code",
            "That code is not valid. Check the six digits and try again.",
        )
    if user.email_verified_at is not None:
        raise AlreadyVerified("This email is already verified. Sign in instead.")

    record = verify_code(
        db, email=email, purpose=PURPOSE_SIGNUP, code=code
    )

    membership = db.scalar(
        select(Membership)
        .where(
            Membership.user_id == user.id,
            Membership.status.in_(("pending", "active")),
        )
        .order_by(Membership.created_at.asc())
        .limit(1)
    )
    if membership is None:
        raise VerificationError(
            "invalid_code",
            "That code is not valid. Check the six digits and try again.",
        )
    workspace = db.get(Workspace, membership.workspace_id)
    if workspace is None:
        raise VerificationError(
            "invalid_code",
            "That workspace is no longer available. Contact support.",
        )

    now = utcnow()
    claim = db.execute(
        update(User)
        .where(User.id == user.id, User.email_verified_at.is_(None))
        .values(email_verified_at=now)
    )
    if claim.rowcount != 1:
        # Another request verified the same account first. Rolling back leaves
        # the winning request's session and code consumption untouched.
        db.rollback()
        raise AlreadyVerified("This email is already verified. Sign in instead.")
    user.email_verified_at = now
    membership.status = "active"
    consume(record)
    auth_service.record_audit(
        db,
        event="email_verified",
        user_id=user.id,
        workspace_id=workspace.id,
        ip_address=ip_address,
        detail={"flow": PURPOSE_SIGNUP},
    )
    result = auth_service.issue_new_session(
        db,
        user=user,
        workspace=workspace,
        membership=membership,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    return result


def _allowed_invite_roles(actor_role: str) -> frozenset[str]:
    if actor_role == ROLE_OWNER:
        return frozenset({"admin", "manager", "employee", "viewer"})
    if actor_role == ROLE_ADMIN:
        return frozenset({"manager", "employee", "viewer"})
    return frozenset()


def _latest_pending_invitation(
    db: OrmSession, email: str
) -> Optional[Invitation]:
    return db.scalar(
        select(Invitation)
        .where(
            Invitation.email == email,
            Invitation.status == "pending",
        )
        .order_by(Invitation.created_at.desc())
        .limit(1)
    )


def create_invitation(
    db: OrmSession,
    *,
    workspace_id: str,
    actor_user_id: str,
    actor_role: str,
    email: str,
    role: str,
    ip_address: Optional[str],
) -> InvitationStart:
    _guard_email_configured()
    email = auth_service.normalize_email(email)
    role = role.strip().lower()
    if role not in _allowed_invite_roles(actor_role):
        raise InvalidInvitationRole(
            "Your role cannot invite that role. Owners can invite admins; "
            "admins can invite managers, employees, and viewers."
        )

    existing_user = auth_service.get_user_by_email(db, email)
    if existing_user is not None:
        existing_membership = db.scalar(
            select(Membership).where(
                Membership.workspace_id == workspace_id,
                Membership.user_id == existing_user.id,
                Membership.status == "active",
            )
        )
        if existing_membership is not None:
            raise MembershipExists("This person is already in the workspace.")

    invitation = db.scalar(
        select(Invitation).where(
            Invitation.workspace_id == workspace_id,
            Invitation.email == email,
            Invitation.status == "pending",
        )
    )
    now = utcnow()
    if invitation is None:
        invitation = Invitation(
            id=uuid.uuid4().hex,
            workspace_id=workspace_id,
            email=email,
            role=role,
            invited_by=actor_user_id,
            status="pending",
            expires_at=now + timedelta(days=settings.invitation_ttl_days),
        )
        db.add(invitation)
        db.flush()
    else:
        invitation.role = role
        invitation.invited_by = actor_user_id
        invitation.expires_at = now + timedelta(days=settings.invitation_ttl_days)

    code, _expires = issue_code(
        db,
        email=email,
        purpose=PURPOSE_INVITE,
        user_id=existing_user.id if existing_user else None,
        invitation_id=invitation.id,
    )
    workspace = db.get(Workspace, workspace_id)
    auth_service.record_audit(
        db,
        event="invitation_created",
        user_id=actor_user_id,
        workspace_id=workspace_id,
        ip_address=ip_address,
        detail={"email": email, "role": role},
    )
    db.commit()

    _send_code(
        email=email,
        code=code,
        purpose=PURPOSE_INVITE,
        workspace_name=workspace.name if workspace else None,
    )
    return InvitationStart(
        invitation=invitation,
        challenge=VerificationChallenge(
            email=email,
            purpose=PURPOSE_INVITE,
            expires_in=settings.email_code_ttl_minutes * 60,
        ),
    )


@_serialized_verification
def accept_invitation(
    db: OrmSession,
    *,
    email: str,
    code: str,
    name: Optional[str],
    password: Optional[str],
    ip_address: Optional[str],
    user_agent: Optional[str],
) -> auth_service.AuthResult:
    email = auth_service.normalize_email(email)
    invitation = _latest_pending_invitation(db, email)
    if invitation is None:
        raise InvitationNotFound(
            "No pending invitation was found for this email. Ask the workspace "
            "owner to invite you again."
        )
    if invitation.expires_at <= utcnow():
        invitation.status = "expired"
        db.commit()
        raise InvitationNotFound(
            "This invitation has expired. Ask the workspace owner to send a new one."
        )

    workspace = db.get(Workspace, invitation.workspace_id)
    if workspace is None:
        raise InvitationNotFound("That workspace is no longer available.")

    user = auth_service.get_user_by_email(db, email)
    if user is not None and user.disabled_at is not None:
        raise InvitationNotFound("This account is disabled.")
    if user is None or user.email_verified_at is None:
        # Validate profile for new OR previously unverified accounts so an
        # attacker's pre-planted unverified signup password can never survive
        # when the real mailbox owner accepts an invitation.
        if not name or not name.strip():
            raise PasswordPolicyError("Enter your name to join the workspace.")
        if not password:
            raise PasswordPolicyError("Create a password to join the workspace.")
        validate_password_strength(password)

    record = verify_code(
        db,
        email=email,
        purpose=PURPOSE_INVITE,
        code=code,
        invitation_id=invitation.id,
    )

    now = utcnow()
    claim = db.execute(
        update(Invitation)
        .where(Invitation.id == invitation.id, Invitation.status == "pending")
        .values(status="accepted", accepted_at=now)
    )
    if claim.rowcount != 1:
        # Another request used this invitation first.
        db.rollback()
        raise InvitationNotFound(
            "This invitation has already been used. Ask the workspace owner "
            "for a new one."
        )
    invitation.status = "accepted"
    invitation.accepted_at = now

    if user is None:
        user = User(
            id=_new_id("user"),
            email=email,
            name=name.strip()[:160],
            password_hash=auth_service.hash_password(password),
            email_verified_at=now,
        )
        db.add(user)
        db.flush()
    elif user.email_verified_at is None:
        # The emailed code proves control of the address. Overwrite any
        # pre-planted unverified password/name and suspend unverified signup
        # memberships so a pre-hijacker cannot sign in later.
        user.name = name.strip()[:160]
        user.password_hash = auth_service.hash_password(password)
        user.email_verified_at = now
        db.execute(
            update(Membership)
            .where(
                Membership.user_id == user.id,
                Membership.workspace_id != workspace.id,
                Membership.status == "pending",
            )
            .values(status="revoked")
        )

    membership = db.scalar(
        select(Membership).where(
            Membership.workspace_id == workspace.id,
            Membership.user_id == user.id,
        )
    )
    if membership is not None and membership.status == "active":
        raise MembershipExists("You are already a member of this workspace.")
    if membership is None:
        membership = Membership(
            id=uuid.uuid4().hex,
            workspace_id=workspace.id,
            user_id=user.id,
            role=invitation.role,
            status="active",
        )
        db.add(membership)
        db.flush()
    else:
        membership.role = invitation.role
        membership.status = "active"

    consume(record)
    auth_service.record_audit(
        db,
        event="invitation_accepted",
        user_id=user.id,
        workspace_id=workspace.id,
        ip_address=ip_address,
        detail={"role": invitation.role},
    )
    result = auth_service.issue_new_session(
        db,
        user=user,
        workspace=workspace,
        membership=membership,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    db.commit()
    return result


def list_members(db: OrmSession, *, workspace_id: str) -> list[MemberRecord]:
    rows = db.execute(
        select(Membership, User)
        .join(User, User.id == Membership.user_id)
        .where(Membership.workspace_id == workspace_id)
        .order_by(Membership.created_at.asc())
    ).all()
    return [MemberRecord(membership=row[0], user=row[1]) for row in rows]


def list_pending_invitations(
    db: OrmSession, *, workspace_id: str
) -> list[Invitation]:
    return list(
        db.scalars(
            select(Invitation)
            .where(
                Invitation.workspace_id == workspace_id,
                Invitation.status == "pending",
            )
            .order_by(Invitation.created_at.desc())
        )
    )
