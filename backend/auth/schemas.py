"""Request/response schemas for the authentication API."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, EmailStr, Field


class SetupRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)
    workspace_name: Optional[str] = Field(default=None, max_length=160)
    workspace_slug: Optional[str] = Field(default=None, max_length=160)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)
    workspace_id: Optional[str] = Field(default=None, max_length=64)


class SignupRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    password: str = Field(min_length=1, max_length=200)
    workspace_name: Optional[str] = Field(default=None, max_length=160)


class SignupResponse(BaseModel):
    status: str = "verification_required"
    email: str
    purpose: str = "signup"
    expires_in: int


class VerifyEmailRequest(BaseModel):
    email: EmailStr
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")


class ResendVerificationRequest(BaseModel):
    email: EmailStr
    purpose: Literal["signup", "invite"] = "signup"


class AcceptInvitationRequest(BaseModel):
    email: EmailStr
    code: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")
    name: Optional[str] = Field(default=None, max_length=120)
    password: Optional[str] = Field(default=None, max_length=200)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=1, max_length=200)


class UserOut(BaseModel):
    id: str
    name: str
    email: str
    email_verified: bool
    created_at: datetime


class WorkspaceOut(BaseModel):
    id: str
    name: str
    slug: str
    industry: str


class MembershipOut(BaseModel):
    workspace_id: str
    workspace_name: str
    role: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    csrf_token: str
    user: UserOut
    workspace: WorkspaceOut
    memberships: list[MembershipOut]
    role: str
    permissions: list[str]


class MeResponse(BaseModel):
    user: UserOut
    workspace: WorkspaceOut
    memberships: list[MembershipOut]
    role: str
    permissions: list[str]


class SessionInfo(BaseModel):
    id: str
    user_agent: Optional[str] = None
    ip_address: Optional[str] = None
    created_at: datetime
    last_used_at: Optional[datetime] = None
    expires_at: datetime
    current: bool = False


class SessionListResponse(BaseModel):
    sessions: list[SessionInfo]


class StatusResponse(BaseModel):
    auth_required: bool
    database_ready: bool
    setup_required: bool
    users_exist: bool


class SimpleResponse(BaseModel):
    success: bool
    message: str = ""


class ChangePasswordResponse(BaseModel):
    success: bool
    revoked_sessions: int
