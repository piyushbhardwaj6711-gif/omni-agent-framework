"""Workspace members and invitation endpoints (auth-required)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session as OrmSession

from auth import registration, service
from auth.dependencies import client_ip, require_permission
from auth.email import EmailDeliveryError, EmailNotConfigured
from db.base import get_db
from workspaces.schemas import (
    InvitationCreateRequest,
    InvitationCreateResponse,
    InvitationListResponse,
    InvitationOut,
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
