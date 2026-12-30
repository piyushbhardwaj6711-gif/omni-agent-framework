"""Authentication service — setup, login, refresh rotation, sessions, audit."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Optional

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as OrmSession

from auth.permissions import permission_list, permissions_for
from auth.security import (
    TokenError,
    burn_password_check,
    create_access_token,
    hash_password,
    hash_refresh_token,
    new_csrf_token,
    new_refresh_token,
    validate_password_strength,
    verify_password,
)
from config.settings import settings
from db.base import utcnow
from db.models import AuthAuditLog, Membership, RefreshSession, User, Workspace
from domains.real_estate.mock_data import DEMO_TENANT_ID


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class AuthServiceError(Exception):
    """Base class for expected auth failures."""


class SetupUnavailable(AuthServiceError):
    pass


class InvalidCredentials(AuthServiceError):
    pass


class MembershipUnavailable(AuthServiceError):
    pass


class EmailNotVerified(AuthServiceError):
    pass


# ---------------------------------------------------------------------------
# Result containers
# ---------------------------------------------------------------------------


@dataclass
class AuthContext:
    user: User
    workspace: Workspace
    membership: Membership
    role: str
    permissions: frozenset[str]


@dataclass
class AuthResult:
    user: User
    workspace: Workspace
    memberships: list[Membership]
    role: str
    access_token: str
    expires_in: int
    refresh_token: str
    csrf_token: str

    @property
    def permissions(self) -> list[str]:
        return permission_list(self.role)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def normalize_email(email: str) -> str:
    return email.strip().lower()


def user_count(db: OrmSession) -> int:
    return int(db.scalar(select(func.count()).select_from(User)) or 0)


def get_user_by_email(db: OrmSession, email: str) -> Optional[User]:
    return db.scalar(select(User).where(User.email == normalize_email(email)))


def active_memberships(db: OrmSession, user_id: str) -> list[Membership]:
    return list(
        db.scalars(
            select(Membership)
            .where(Membership.user_id == user_id, Membership.status == "active")
            .order_by(Membership.created_at.asc())
        )
    )


def workspace_for(db: OrmSession, workspace_id: str) -> Optional[Workspace]:
    return db.get(Workspace, workspace_id)


def record_audit(
    db: OrmSession,
    *,
    event: str,
    user_id: Optional[str] = None,
    workspace_id: Optional[str] = None,
    ip_address: Optional[str] = None,
    detail: Optional[dict] = None,
) -> None:
    db.add(
        AuthAuditLog(
            id=uuid.uuid4().hex,
            user_id=user_id,
            workspace_id=workspace_id,
            event=event,
            detail=detail or {},
            ip_address=ip_address,
        )
    )


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    return slug or "workspace"


# ---------------------------------------------------------------------------
# First-run setup
# ---------------------------------------------------------------------------


def create_first_owner(
    db: OrmSession,
    *,
    name: str,
    email: str,
    password: str,
    workspace_name: Optional[str],
    workspace_slug: Optional[str],
    ip_address: Optional[str],
    user_agent: Optional[str] = None,
) -> AuthResult:
    """Create the first user as owner of the demo workspace.

    Only possible while the user table is empty; afterwards setup returns 409.
    """
    validate_password_strength(password)

    if user_count(db) > 0:
        raise SetupUnavailable("Setup already completed.")
    existing_owner = db.scalar(
        select(Membership).where(
            Membership.workspace_id == str(DEMO_TENANT_ID),
            Membership.role == "owner",
        )
    )
    if existing_owner is not None:
        raise SetupUnavailable("Setup already completed.")

    email = normalize_email(email)
    existing = get_user_by_email(db, email)
    if existing is not None:
        raise SetupUnavailable("Setup already completed.")

    workspace = workspace_for(db, str(DEMO_TENANT_ID))
    if workspace is None:
        display_name = (workspace_name or "PONDO Workspace").strip() or "PONDO Workspace"
        slug_base = (workspace_slug or _slugify(display_name)).strip() or "workspace"
        slug = slug_base
        suffix = 2
        while db.scalar(select(Workspace).where(Workspace.slug == slug)) is not None:
            slug = f"{slug_base}-{suffix}"
            suffix += 1
        workspace = Workspace(
            id=str(DEMO_TENANT_ID),
            name=display_name,
            slug=slug,
            industry="real_estate",
        )
        db.add(workspace)
        db.flush()
    elif workspace_name and workspace_name.strip():
        workspace.name = workspace_name.strip()

    user = User(
        id=f"user-{uuid.uuid4().hex[:12]}",
        email=email,
        name=name.strip(),
        password_hash=hash_password(password),
        email_verified_at=utcnow(),  # first-run owner is trusted; email delivery not configured
    )
    db.add(user)
    db.flush()

    membership = Membership(
        id=uuid.uuid4().hex,
        workspace_id=workspace.id,
        user_id=user.id,
        role="owner",
        status="active",
    )
    db.add(membership)
    db.flush()

    record_audit(
        db,
        event="workspace_setup",
        user_id=user.id,
        workspace_id=workspace.id,
        ip_address=ip_address,
        detail={"email": email},
    )

    result = _issue_new_session(
        db,
        user=user,
        workspace=workspace,
        membership=membership,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise SetupUnavailable("Setup already completed.") from exc
    return result


# ---------------------------------------------------------------------------
# Login
# ---------------------------------------------------------------------------


def _select_membership(
    memberships: list[Membership], requested_workspace_id: Optional[str]
) -> Optional[Membership]:
    if not memberships:
        return None
    if requested_workspace_id:
        for membership in memberships:
            if membership.workspace_id == requested_workspace_id:
                return membership
        return None
    # Deterministic default: earliest membership (insertion order).
    return memberships[0]


def _memberships_with_workspaces(
    db: OrmSession, memberships: list[Membership]
) -> list[tuple[Membership, Workspace]]:
    result: list[tuple[Membership, Workspace]] = []
    for membership in memberships:
        workspace = db.get(Workspace, membership.workspace_id)
        if workspace is not None:
            result.append((membership, workspace))
    return result


def _issue_new_session(
    db: OrmSession,
    *,
    user: User,
    workspace: Workspace,
    membership: Membership,
    ip_address: Optional[str],
    user_agent: Optional[str],
) -> AuthResult:
    raw_refresh = new_refresh_token()
    session = RefreshSession(
        id=uuid.uuid4().hex,
        user_id=user.id,
        workspace_id=workspace.id,
        family_id=uuid.uuid4().hex,
        token_hash=hash_refresh_token(raw_refresh),
        expires_at=utcnow() + timedelta(days=settings.refresh_token_days),
        user_agent=(user_agent or "")[:300] or None,
        ip_address=ip_address,
    )
    db.add(session)
    db.flush()

    access_token, expires_in = create_access_token(
        user_id=user.id,
        workspace_id=workspace.id,
        role=membership.role,
        session_id=session.id,
    )
    memberships = active_memberships(db, user.id)
    return AuthResult(
        user=user,
        workspace=workspace,
        memberships=memberships,
        role=membership.role,
        access_token=access_token,
        expires_in=expires_in,
        refresh_token=raw_refresh,
        csrf_token=new_csrf_token(),
    )


def issue_new_session(
    db: OrmSession,
    *,
    user: User,
    workspace: Workspace,
    membership: Membership,
    ip_address: Optional[str],
    user_agent: Optional[str],
) -> AuthResult:
    """Public wrapper used by signup/invitation acceptance."""
    return _issue_new_session(
        db,
        user=user,
        workspace=workspace,
        membership=membership,
        ip_address=ip_address,
        user_agent=user_agent,
    )


def login(
    db: OrmSession,
    *,
    email: str,
    password: str,
    workspace_id: Optional[str],
    ip_address: Optional[str],
    user_agent: Optional[str],
) -> AuthResult:
    user = get_user_by_email(db, email)
    if user is None:
        burn_password_check(password)
        record_audit(
            db,
            event="login_failed",
            ip_address=ip_address,
            detail={"reason": "unknown_email"},
        )
        db.commit()
        raise InvalidCredentials("Invalid email or password.")

    valid, needs_rehash = verify_password(user.password_hash, password)
    if not valid:
        record_audit(
            db,
            event="login_failed",
            user_id=user.id,
            ip_address=ip_address,
            detail={"reason": "bad_password"},
        )
        db.commit()
        raise InvalidCredentials("Invalid email or password.")

    if user.disabled_at is not None:
        record_audit(
            db,
            event="login_blocked",
            user_id=user.id,
            ip_address=ip_address,
            detail={"reason": "disabled"},
        )
        db.commit()
        raise InvalidCredentials("Invalid email or password.")

    if user.email_verified_at is None:
        record_audit(
            db,
            event="login_blocked",
            user_id=user.id,
            ip_address=ip_address,
            detail={"reason": "email_unverified"},
        )
        db.commit()
        raise EmailNotVerified(
            "Verify your email before signing in. Request a new code if needed."
        )

    memberships = active_memberships(db, user.id)
    membership = _select_membership(memberships, workspace_id)
    if membership is None:
        record_audit(
            db,
            event="login_blocked",
            user_id=user.id,
            ip_address=ip_address,
            detail={"reason": "no_membership"},
        )
        db.commit()
        raise MembershipUnavailable("No active workspace for this account.")

    workspace = workspace_for(db, membership.workspace_id)
    if workspace is None:
        raise MembershipUnavailable("Workspace unavailable.")

    if needs_rehash:
        user.password_hash = hash_password(password)

    result = _issue_new_session(
        db,
        user=user,
        workspace=workspace,
        membership=membership,
        ip_address=ip_address,
        user_agent=user_agent,
    )
    record_audit(
        db,
        event="login_success",
        user_id=user.id,
        workspace_id=workspace.id,
        ip_address=ip_address,
        detail={"role": membership.role},
    )
    db.commit()
    return result


# ---------------------------------------------------------------------------
# Refresh rotation
# ---------------------------------------------------------------------------


def _revoke_family(db: OrmSession, family_id: str) -> int:
    now = utcnow()
    sessions = list(
        db.scalars(
            select(RefreshSession).where(
                RefreshSession.family_id == family_id,
                RefreshSession.revoked_at.is_(None),
            )
        )
    )
    for session in sessions:
        session.revoked_at = now
    return len(sessions)


def rotate_refresh(
    db: OrmSession,
    *,
    raw_token: str,
    ip_address: Optional[str],
    user_agent: Optional[str],
) -> AuthResult:
    token_hash = hash_refresh_token(raw_token)
    session = db.scalar(
        select(RefreshSession).where(RefreshSession.token_hash == token_hash)
    )
    if session is None:
        raise TokenError("invalid_refresh", "Session not recognised.")

    if session.revoked_at is not None:
        # Rotated or logged-out token replayed — assume theft, kill the family.
        revoked = _revoke_family(db, session.family_id)
        record_audit(
            db,
            event="refresh_reuse",
            user_id=session.user_id,
            workspace_id=session.workspace_id,
            ip_address=ip_address,
            detail={"revoked_sessions": revoked},
        )
        db.commit()
        raise TokenError("refresh_reuse", "Session is no longer valid.")

    if session.expires_at <= utcnow():
        session.revoked_at = utcnow()
        record_audit(
            db,
            event="refresh_expired",
            user_id=session.user_id,
            workspace_id=session.workspace_id,
            ip_address=ip_address,
        )
        db.commit()
        raise TokenError("refresh_expired", "Session expired. Please sign in again.")

    user = db.get(User, session.user_id)
    if user is None or user.disabled_at is not None:
        session.revoked_at = utcnow()
        db.commit()
        raise TokenError("invalid_refresh", "Session is no longer valid.")

    membership = db.scalar(
        select(Membership).where(
            Membership.user_id == user.id,
            Membership.workspace_id == session.workspace_id,
            Membership.status == "active",
        )
    )
    workspace = (
        db.get(Workspace, session.workspace_id) if session.workspace_id else None
    )
    if membership is None or workspace is None:
        session.revoked_at = utcnow()
        record_audit(
            db,
            event="refresh_blocked",
            user_id=user.id,
            workspace_id=session.workspace_id,
            ip_address=ip_address,
            detail={"reason": "membership_inactive"},
        )
        db.commit()
        raise TokenError("invalid_refresh", "Workspace access is no longer available.")

    raw_new = new_refresh_token()
    now = utcnow()
    replacement = RefreshSession(
        id=uuid.uuid4().hex,
        user_id=user.id,
        workspace_id=workspace.id,
        family_id=session.family_id,
        token_hash=hash_refresh_token(raw_new),
        expires_at=now + timedelta(days=settings.refresh_token_days),
        user_agent=(user_agent or "")[:300] or session.user_agent,
        ip_address=ip_address,
    )
    # Atomic conditional claim prevents concurrent refresh replays from minting
    # parallel token families.
    claim = db.execute(
        update(RefreshSession)
        .where(RefreshSession.id == session.id, RefreshSession.revoked_at.is_(None))
        .values(revoked_at=now, replaced_by=replacement.id, last_used_at=now)
    )
    if claim.rowcount != 1:
        revoked = _revoke_family(db, session.family_id)
        record_audit(
            db,
            event="refresh_reuse",
            user_id=session.user_id,
            workspace_id=session.workspace_id,
            ip_address=ip_address,
            detail={"revoked_sessions": revoked, "race": True},
        )
        db.commit()
        raise TokenError("refresh_reuse", "Session is no longer valid.")

    db.add(replacement)
    db.flush()
    session.revoked_at = now
    session.replaced_by = replacement.id
    session.last_used_at = now

    access_token, expires_in = create_access_token(
        user_id=user.id,
        workspace_id=workspace.id,
        role=membership.role,
        session_id=replacement.id,
    )
    record_audit(
        db,
        event="refresh_rotated",
        user_id=user.id,
        workspace_id=workspace.id,
        ip_address=ip_address,
        detail={"session_id": replacement.id},
    )
    db.commit()

    return AuthResult(
        user=user,
        workspace=workspace,
        memberships=active_memberships(db, user.id),
        role=membership.role,
        access_token=access_token,
        expires_in=expires_in,
        refresh_token=raw_new,
        csrf_token=new_csrf_token(),
    )


# ---------------------------------------------------------------------------
# Logout / session management
# ---------------------------------------------------------------------------


def revoke_by_refresh_token(
    db: OrmSession, *, raw_token: str, ip_address: Optional[str]
) -> Optional[str]:
    """Revoke the session owning *raw_token*; return the user id if found."""
    token_hash = hash_refresh_token(raw_token)
    session = db.scalar(
        select(RefreshSession).where(RefreshSession.token_hash == token_hash)
    )
    if session is None:
        return None
    if session.revoked_at is None:
        session.revoked_at = utcnow()
        record_audit(
            db,
            event="logout",
            user_id=session.user_id,
            workspace_id=session.workspace_id,
            ip_address=ip_address,
        )
        db.commit()
    return session.user_id


def list_sessions(
    db: OrmSession, *, user_id: str, current_token: Optional[str]
) -> tuple[list[RefreshSession], Optional[str]]:
    """Return active sessions plus the hash of the caller's current token."""
    current_hash = hash_refresh_token(current_token) if current_token else None
    sessions = list(
        db.scalars(
            select(RefreshSession)
            .where(
                RefreshSession.user_id == user_id,
                RefreshSession.revoked_at.is_(None),
                RefreshSession.expires_at > utcnow(),
            )
            .order_by(RefreshSession.issued_at.desc())
        )
    )
    return sessions, current_hash


def revoke_session(
    db: OrmSession, *, user_id: str, session_id: str, ip_address: Optional[str]
) -> bool:
    session = db.scalar(
        select(RefreshSession).where(
            RefreshSession.id == session_id,
            RefreshSession.user_id == user_id,
        )
    )
    if session is None:
        return False
    if session.revoked_at is None:
        session.revoked_at = utcnow()
        record_audit(
            db,
            event="session_revoked",
            user_id=user_id,
            workspace_id=session.workspace_id,
            ip_address=ip_address,
            detail={"session_id": session_id},
        )
        db.commit()
    return True


def revoke_all_sessions(
    db: OrmSession,
    *,
    user_id: str,
    except_token: Optional[str],
    ip_address: Optional[str],
) -> int:
    except_hash = hash_refresh_token(except_token) if except_token else None
    now = utcnow()
    sessions = list(
        db.scalars(
            select(RefreshSession).where(
                RefreshSession.user_id == user_id,
                RefreshSession.revoked_at.is_(None),
            )
        )
    )
    revoked = 0
    for session in sessions:
        if except_hash and session.token_hash == except_hash:
            continue
        session.revoked_at = now
        revoked += 1
    if revoked:
        record_audit(
            db,
            event="sessions_revoked_all",
            user_id=user_id,
            ip_address=ip_address,
            detail={"revoked": revoked},
        )
        db.commit()
    return revoked


def change_password(
    db: OrmSession,
    *,
    user: User,
    current_password: str,
    new_password: str,
    current_token: Optional[str],
    ip_address: Optional[str],
) -> int:
    valid, _ = verify_password(user.password_hash, current_password)
    if not valid:
        record_audit(
            db,
            event="password_change_failed",
            user_id=user.id,
            ip_address=ip_address,
        )
        db.commit()
        raise InvalidCredentials("Current password is incorrect.")

    validate_password_strength(new_password)
    user.password_hash = hash_password(new_password)
    user.updated_at = utcnow()
    record_audit(
        db,
        event="password_changed",
        user_id=user.id,
        ip_address=ip_address,
    )
    db.commit()
    return revoke_all_sessions(
        db, user_id=user.id, except_token=current_token, ip_address=ip_address
    )


# ---------------------------------------------------------------------------
# Request-time resolution
# ---------------------------------------------------------------------------


def resolve_access_context(db: OrmSession, payload: dict) -> Optional[AuthContext]:
    """Validate token claims against live user + membership state."""
    user = db.get(User, str(payload.get("sub", "")))
    if user is None or user.disabled_at is not None:
        return None

    sid = payload.get("sid")
    if sid:
        session = db.get(RefreshSession, str(sid))
        if (
            session is None
            or session.user_id != user.id
            or session.revoked_at is not None
            or session.expires_at <= utcnow()
        ):
            return None

    workspace_id = str(payload.get("ws", ""))
    membership = db.scalar(
        select(Membership).where(
            Membership.user_id == user.id,
            Membership.workspace_id == workspace_id,
            Membership.status == "active",
        )
    )
    if membership is None:
        return None

    workspace = db.get(Workspace, workspace_id)
    if workspace is None:
        return None

    role = membership.role
    return AuthContext(
        user=user,
        workspace=workspace,
        membership=membership,
        role=role,
        permissions=permissions_for(role),
    )
