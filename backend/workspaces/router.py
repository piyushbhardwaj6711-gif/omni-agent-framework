"""Workspace members and invitation endpoints (auth-required)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session as OrmSession

from auth import registration, service
from auth.dependencies import client_ip, require_permission
from auth.email import EmailDeliveryError, EmailNotConfigured
from auth.permissions import has_permission
from config.settings import settings
from core.kill_switch import activate_kill_switch, deactivate_kill_switch, get_kill_switch_status
from db.base import get_db
from domains.real_estate.mock_data import DEMO_TENANT_ID
from workspaces.schemas import (
    InvitationCreateRequest,
    InvitationCreateResponse,
    InvitationListResponse,
    InvitationOut,
    KillSwitchActivateRequest,
    KillSwitchActionResponse,
    KillSwitchStatusResponse,
    MemberListResponse,
    MemberOut,
)

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


def _invitation_out(invitation: registration.Invitation) -> InvitationOut:
    return InvitationOut(
        id=invitation.id,
        email=invitation.email,
        role=invitation.role,
        status=invitation.status,
        expires_at=invitation.expires_at,
        created_at=invitation.created_at,
    )


@router.get("/current/members", response_model=MemberListResponse)
def list_members(
    auth: service.AuthContext = Depends(require_permission("members:read")),
    db: OrmSession = Depends(get_db),
) -> MemberListResponse:
    records = registration.list_members(db, workspace_id=auth.workspace.id)
    return MemberListResponse(
        members=[
            MemberOut(
                user_id=record.user.id,
                name=record.user.name,
                email=record.user.email,
                role=record.membership.role,
                status=record.membership.status,
                email_verified=record.user.email_verified_at is not None,
                joined_at=record.membership.created_at,
            )
            for record in records
        ]
    )


@router.get("/current/invitations", response_model=InvitationListResponse)
def list_invitations(
    auth: service.AuthContext = Depends(require_permission("members:manage")),
    db: OrmSession = Depends(get_db),
) -> InvitationListResponse:
    invitations = registration.list_pending_invitations(
        db, workspace_id=auth.workspace.id
    )
    return InvitationListResponse(
        invitations=[_invitation_out(invitation) for invitation in invitations]
    )


@router.post(
    "/current/invitations",
    response_model=InvitationCreateResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_invitation(
    payload: InvitationCreateRequest,
    request: Request,
    auth: service.AuthContext = Depends(require_permission("members:manage")),
    db: OrmSession = Depends(get_db),
) -> InvitationCreateResponse:
    try:
        started = registration.create_invitation(
            db,
            workspace_id=auth.workspace.id,
            actor_user_id=auth.user.id,
            actor_role=auth.role,
            email=payload.email,
            role=payload.role,
            ip_address=client_ip(request),
        )
    except registration.InvalidInvitationRole as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except registration.MembershipExists as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except EmailNotConfigured as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "email_not_configured", "message": str(exc)},
        ) from exc
    except EmailDeliveryError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "email_delivery_failed", "message": str(exc)},
        ) from exc

    return InvitationCreateResponse(
        invitation=_invitation_out(started.invitation),
        expires_in=started.challenge.expires_in,
    )


def _resolve_kill_switch_actor(
    request: Request, required_perm: str
) -> tuple[str, Optional[str]]:
    if not settings.auth_required:
        # In demo mode, pin kill switch strictly to DEMO_TENANT_ID (ignore X-Tenant-ID takeover).
        identity = getattr(request.state, "request_identity", None)
        if identity is not None:
            return identity.workspace_id, identity.user_id
        return str(DEMO_TENANT_ID), None

    identity = getattr(request.state, "request_identity", None)
    if identity is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={"code": "missing_token", "message": "Sign in to continue."},
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not has_permission(identity.role, required_perm):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "permission_denied",
                "message": f"Your role ({identity.role}) cannot control the AI Kill Switch.",
                "required_permission": required_perm,
            },
        )
    return identity.workspace_id, identity.user_id


@router.get("/kill-switch", response_model=KillSwitchStatusResponse)
def read_kill_switch_status(
    request: Request,
    db: OrmSession = Depends(get_db),
) -> KillSwitchStatusResponse:
    workspace_id, _ = _resolve_kill_switch_actor(request, "workspace:read")
    return KillSwitchStatusResponse(**get_kill_switch_status(db, workspace_id))


@router.post("/kill-switch/activate", response_model=KillSwitchActionResponse)
def trigger_ai_kill_switch(
    request: Request,
    payload: KillSwitchActivateRequest = KillSwitchActivateRequest(),
    db: OrmSession = Depends(get_db),
) -> KillSwitchActionResponse:
    workspace_id, user_id = _resolve_kill_switch_actor(request, "kill_switch:use")
    try:
        res = activate_kill_switch(db, workspace_id, user_id=user_id, reason=payload.reason)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return KillSwitchActionResponse(**res)


@router.post("/kill-switch/deactivate", response_model=KillSwitchStatusResponse)
def release_ai_kill_switch(
    request: Request,
    db: OrmSession = Depends(get_db),
) -> KillSwitchStatusResponse:
    workspace_id, user_id = _resolve_kill_switch_actor(request, "kill_switch:use")
    return KillSwitchStatusResponse(
        **deactivate_kill_switch(db, workspace_id, user_id=user_id)
    )
