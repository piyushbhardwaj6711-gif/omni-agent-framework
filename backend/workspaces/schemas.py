"""Schemas for workspace membership and invitations."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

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
