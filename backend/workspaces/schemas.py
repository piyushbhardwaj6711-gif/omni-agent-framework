"""Schemas for workspace membership and invitations."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, EmailStr, Field


class MemberOut(BaseModel):
    user_id: str
    name: str
    email: str
    role: str
    status: str
    email_verified: bool
    joined_at: datetime


class MemberListResponse(BaseModel):
    members: list[MemberOut]


class InvitationCreateRequest(BaseModel):
    email: EmailStr
    role: Literal["admin", "manager", "employee", "viewer"]


class InvitationOut(BaseModel):
    id: str
    email: str
    role: str
    status: str
    expires_at: datetime
    created_at: datetime


class InvitationListResponse(BaseModel):
    invitations: list[InvitationOut]


class InvitationCreateResponse(BaseModel):
    status: str = "verification_required"
    invitation: InvitationOut
    expires_in: int


class KillSwitchActivateRequest(BaseModel):
    reason: str = Field("Emergency AI Kill Switch activated by user", max_length=300)


class KillSwitchStatusResponse(BaseModel):
    workspace_id: str
    active: bool
    activated_at: Optional[str] = None
    activated_by: Optional[str] = None
    reason: str = ""
    active_agents: int = 0
    paused_agents: int = 0
    scheduled_tasks: int = 0
    active_deals: int = 0


class KillSwitchActionResponse(KillSwitchStatusResponse):
    agents_killed: int = 0
    tasks_killed: int = 0
    conversations_paused: int = 0
    deals_paused: int = 0
    drafts_cleared: int = 0
