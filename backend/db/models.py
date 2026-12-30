"""ORM models for authentication, workspaces, and audit logging.

Additive schema only — existing in-memory domain services are untouched.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Float,
    Integer,
    String,
    Text,
    Unicode,
    UnicodeText,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from db.base import Base, utcnow

# ---------------------------------------------------------------------------
# Identity
# ---------------------------------------------------------------------------


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(Unicode(160), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(512), nullable=False)
    email_verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    disabled_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )


    memberships: Mapped[list["Membership"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    sessions: Mapped[list["RefreshSession"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class Workspace(Base):
    __tablename__ = "workspaces"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(Unicode(160), nullable=False)
    slug: Mapped[str] = mapped_column(String(160), unique=True, nullable=False)
    industry: Mapped[str] = mapped_column(String(80), default="general", nullable=False)
    broker_alert_email: Mapped[Optional[str]] = mapped_column(String(254))
    broker_alert_phone: Mapped[Optional[str]] = mapped_column(String(32))
    bridge_down_since: Mapped[Optional[datetime]] = mapped_column(DateTime)
    bridge_alert_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    tenant_restricted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", nullable=False)
    ai_kill_switch: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    ai_kill_switch_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    ai_kill_switch_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    ai_kill_switch_reason: Mapped[str] = mapped_column(
        Unicode(300), default="", server_default="", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    memberships: Mapped[list["Membership"]] = relationship(
        back_populates="workspace", cascade="all, delete-orphan"
    )


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (
        UniqueConstraint("workspace_id", "user_id", name="uq_membership_workspace_user"),
        Index("ix_memberships_user", "user_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="active", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    workspace: Mapped[Workspace] = relationship(back_populates="memberships")
    user: Mapped[User] = relationship(back_populates="memberships")


# ---------------------------------------------------------------------------
# Email verification / invitations (Phase 6.5 — signup & team invites)
# ---------------------------------------------------------------------------


class Invitation(Base):
    """A workspace invitation tied to one email address. Codes live separately."""

    __tablename__ = "invitations"
    __table_args__ = (
        Index("ix_invitations_workspace_status", "workspace_id", "status"),
        Index("ix_invitations_email_status", "email", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    invited_by: Mapped[Optional[str]] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(16), default="pending", nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    accepted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class EmailVerification(Base):
    """Hashed, single-use 6-digit code for signup or invitation acceptance.

    Only an HMAC digest is stored. Codes are never written to logs, API
    responses, or analytics; delivery is the only way a user can read one.
    """

    __tablename__ = "email_verifications"
    __table_args__ = (
        Index("ix_email_verifications_lookup", "email", "purpose", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    purpose: Mapped[str] = mapped_column(String(32), nullable=False)
    user_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=True
    )
    invitation_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("invitations.id", ondelete="CASCADE"), nullable=True
    )
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    consumed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


# ---------------------------------------------------------------------------
# Sessions
# ---------------------------------------------------------------------------


class RefreshSession(Base):
    """Rotating refresh-token record. Only the SHA-256 hash is stored."""

    __tablename__ = "refresh_sessions"
    __table_args__ = (
        Index("ix_refresh_sessions_user_active", "user_id", "revoked_at"),
        Index("ix_refresh_sessions_family", "family_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("workspaces.id", ondelete="SET NULL"), nullable=True
    )
    family_id: Mapped[str] = mapped_column(String(64), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    last_used_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    replaced_by: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[Optional[str]] = mapped_column(String(300), nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)

    user: Mapped[User] = relationship(back_populates="sessions")


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------


class AuthAuditLog(Base):
    __tablename__ = "auth_audit_logs"
    __table_args__ = (
        Index("ix_auth_audit_user_created", "user_id", "created_at"),
        Index("ix_auth_audit_event_created", "event", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    workspace_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    event: Mapped[str] = mapped_column(String(64), nullable=False)
    detail: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    ip_address: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


# ---------------------------------------------------------------------------
# Agents (Phase 3 — Agent Builder)
# ---------------------------------------------------------------------------


class Agent(Base):
    """A workspace-scoped agent configuration with a draft/publish lifecycle."""

    __tablename__ = "agents"
    __table_args__ = (
        UniqueConstraint("workspace_id", "name", name="uq_agents_workspace_name"),
        Index("ix_agents_workspace_status", "workspace_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(Unicode(120), nullable=False)
    description: Mapped[str] = mapped_column(Unicode(600), default="", nullable=False)
    purpose: Mapped[str] = mapped_column(Unicode(300), default="", nullable=False)
    instructions: Mapped[str] = mapped_column(UnicodeText, default="", nullable=False)
    capabilities: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    channel: Mapped[str] = mapped_column(
        String(40), default="internal_chat", nullable=False
    )
    autonomy: Mapped[str] = mapped_column(
        String(40), default="suggest", nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), default="draft", nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    validation_issues: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, default=list, nullable=False
    )
    created_by: Mapped[Optional[str]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )

    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    versions: Mapped[list["AgentVersion"]] = relationship(
        back_populates="agent", cascade="all, delete-orphan"
    )


class AgentVersion(Base):
    """Immutable snapshot captured on every publish."""

    __tablename__ = "agent_versions"
    __table_args__ = (
        UniqueConstraint("agent_id", "version", name="uq_agent_versions_agent_version"),
        Index("ix_agent_versions_agent_created", "agent_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    agent_id: Mapped[str] = mapped_column(
        ForeignKey("agents.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_by: Mapped[Optional[str]] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    agent: Mapped[Agent] = relationship(back_populates="versions")


# ---------------------------------------------------------------------------
# WhatsApp Business Connector (Phase 2 & 3)
# ---------------------------------------------------------------------------


class WhatsAppConnection(Base):
    """Workspace-scoped Meta WhatsApp Cloud API connection credentials."""

    __tablename__ = "whatsapp_connections"
    __table_args__ = (
        Index("ix_wconn_workspace", "workspace_id"),
        Index("ix_wconn_phone_number_id", "phone_number_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    waba_id: Mapped[str] = mapped_column(String(64), nullable=False)
    phone_number_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    display_phone_number: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    verified_name: Mapped[Optional[str]] = mapped_column(Unicode(160), nullable=True)
    access_token_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    verify_token: Mapped[str] = mapped_column(String(128), nullable=False)
    app_secret_encrypted: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="connected", nullable=False)
    status_details: Mapped[Optional[str]] = mapped_column(Unicode(255), nullable=True)
    business_account_status: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    messaging_capability_status: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    automation_paused: Mapped[bool] = mapped_column(default=False, nullable=False)
    handoff_enabled: Mapped[bool] = mapped_column(default=True, nullable=False)
    agent_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("agents.id"), nullable=True
    )
    connected_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )

    last_webhook_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    messages: Mapped[list["WhatsAppMessage"]] = relationship(
        back_populates="connection", cascade="all, delete-orphan"
    )


class WhatsAppMessage(Base):
    """Inbound and outbound WhatsApp messages with delivery and conversation tracking."""

    __tablename__ = "whatsapp_messages"
    __table_args__ = (
        Index("ix_wmsg_workspace_created", "workspace_id", "created_at"),
        Index("ix_wmsg_conversation", "conversation_id"),
        Index("ix_wmsg_from_phone", "from_phone"),
    )

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id"), nullable=False
    )
    connection_id: Mapped[str] = mapped_column(
        ForeignKey("whatsapp_connections.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    direction: Mapped[str] = mapped_column(String(16), nullable=False)  # inbound | outbound
    from_phone: Mapped[str] = mapped_column(String(32), nullable=False)
    to_phone: Mapped[str] = mapped_column(String(32), nullable=False)
    message_type: Mapped[str] = mapped_column(String(32), default="text", nullable=False)
    body: Mapped[str] = mapped_column(UnicodeText, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), default="received", nullable=False
    )  # received | sent | delivered | read | failed
    error_code: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Unicode(255), nullable=True)
    extra_data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, nullable=False
    )

    connection: Mapped[WhatsAppConnection] = relationship(back_populates="messages")


# ---------------------------------------------------------------------------
# WhatsApp Conversations & Customers (Phase 5 — Inbox & Human Handoff)
# ---------------------------------------------------------------------------


class WhatsAppCustomer(Base):
    unknown_delivery_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    notice_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    first_inbound_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    """A WhatsApp contact that has messaged the business."""

    __tablename__ = "whatsapp_customers"
    __table_args__ = (
        UniqueConstraint("workspace_id", "phone", name="uq_wa_customer_workspace_phone"),
        Index("ix_wa_customer_workspace", "workspace_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    phone: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(Unicode(200), default="", nullable=False)
    wa_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    profile_name: Mapped[Optional[str]] = mapped_column(Unicode(200), nullable=True)
    email: Mapped[Optional[str]] = mapped_column(String(320), nullable=True)
    notes: Mapped[str] = mapped_column(UnicodeText, default="", nullable=False)
    tags: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    extra_data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )

    conversations: Mapped[list["WhatsAppConversation"]] = relationship(
        back_populates="customer", cascade="all, delete-orphan"
    )


class WhatsAppConversation(Base):
    """A threaded conversation between a WhatsApp customer and a PONDO agent."""

    __tablename__ = "whatsapp_conversations"
    __table_args__ = (
        Index("ix_wa_conv_workspace_status", "workspace_id", "status"),
        Index("ix_wa_conv_customer", "customer_id"),
        Index("ix_wa_conv_last_msg", "workspace_id", "last_message_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id"), nullable=False
    )
    connection_id: Mapped[str] = mapped_column(
        ForeignKey("whatsapp_connections.id"), nullable=False
    )
    customer_id: Mapped[str] = mapped_column(
        ForeignKey("whatsapp_customers.id", ondelete="CASCADE"), nullable=False
    )
    agent_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("agents.id"), nullable=True
    )

    operator_message_id: Mapped[Optional[str]] = mapped_column(String(128))

    # Conversation state
    status: Mapped[str] = mapped_column(
        String(32), default="active", nullable=False
    )  # active | human_handling | paused | closed
    handler_type: Mapped[str] = mapped_column(
        String(16), default="ai", nullable=False
    )  # ai | human | paused
    handled_by_user_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("users.id"), nullable=True
    )

    # Metadata
    subject: Mapped[str] = mapped_column(Unicode(255), default="", nullable=False)
    unread_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    message_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_message_preview: Mapped[str] = mapped_column(Unicode(255), default="", nullable=False)
    last_message_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )


    customer: Mapped[WhatsAppCustomer] = relationship(back_populates="conversations")


class AgentExecution(Base):
    """Audit record of an AI agent action triggered by a WhatsApp message."""

    __tablename__ = "agent_executions"
    __table_args__ = (
        Index("ix_agent_exec_workspace", "workspace_id", "created_at"),
        Index("ix_agent_exec_conversation", "conversation_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    conversation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    agent_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("agents.id"), nullable=True
    )
    trigger_message_id: Mapped[str] = mapped_column(String(128), nullable=False)

    # What was executed
    tool_name: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    intent: Mapped[str] = mapped_column(String(80), default="GENERAL", nullable=False)
    input_data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    output_data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    # Result
    success: Mapped[bool] = mapped_column(default=True, nullable=False)
    error_message: Mapped[Optional[str]] = mapped_column(Unicode(500), nullable=True)
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    response_text: Mapped[str] = mapped_column(UnicodeText, default="", nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class WhatsAppDeal(Base):
    """A commercial deal / lead assigned to an AI agent for WhatsApp negotiation."""

    __tablename__ = "whatsapp_deals"
    __table_args__ = (
        Index("ix_wdeal_workspace_status", "workspace_id", "status"),
        Index("ix_wdeal_conversation", "conversation_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    connection_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("whatsapp_connections.id"), nullable=True
    )
    customer_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("whatsapp_customers.id"), nullable=True
    )
    conversation_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    agent_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("agents.id"), nullable=True
    )

    title: Mapped[str] = mapped_column(Unicode(200), nullable=False)
    customer_name: Mapped[str] = mapped_column(Unicode(200), default="", nullable=False)
    customer_phone: Mapped[str] = mapped_column(String(32), nullable=False)
    currency: Mapped[str] = mapped_column(String(12), default="INR", nullable=False)
    asking_price: Mapped[int] = mapped_column(Integer, nullable=False)
    target_price: Mapped[int] = mapped_column(Integer, nullable=False)
    floor_price: Mapped[int] = mapped_column(Integer, nullable=False)
    current_offer: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    counter_offer: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), default="pending", nullable=False
    )  # pending | negotiating | agreed | escalated | closed_won | closed_lost
    terms: Mapped[str] = mapped_column(UnicodeText, default="", nullable=False)
    last_note: Mapped[str] = mapped_column(UnicodeText, default="", nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )


# ---------------------------------------------------------------------------
# Web Chat History & Scheduled Autonomous Tasks
# ---------------------------------------------------------------------------


class ChatSession(Base):
    """Persisted Web Chat conversation + operator context so previous chats load cleanly."""

    __tablename__ = "chat_sessions"
    __table_args__ = (
        Index("ix_chat_sess_workspace_updated", "workspace_id", "updated_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    lead_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    title: Mapped[str] = mapped_column(Unicode(200), default="New PONDO AI Chat", nullable=False)
    preview: Mapped[str] = mapped_column(Unicode(300), default="", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="ACTIVE", nullable=False)
    message_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    messages_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    context_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )


class WhatsAppScheduledTask(Base):
    """Scheduled or recurring WhatsApp task / self-reminder executed by PONDO AI."""

    __tablename__ = "whatsapp_scheduled_tasks"
    __table_args__ = (
        Index("ix_wsched_due", "status", "next_run_at"),
        Index("ix_wsched_workspace_status", "workspace_id", "status"),
        Index("ix_wsched_customer", "customer_id"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    connection_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("whatsapp_connections.id"), nullable=True
    )
    customer_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("whatsapp_customers.id"), nullable=True
    )
    conversation_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    deal_id: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    agent_id: Mapped[Optional[str]] = mapped_column(
        ForeignKey("agents.id"), nullable=True
    )

    sender_key: Mapped[Optional[str]] = mapped_column(String(120))
    task_type: Mapped[str] = mapped_column(
        String(32), default="FOLLOW_UP", nullable=False
    )  # NEGOTIATE_DEAL | CUSTOM_TASK | FOLLOW_UP | SELF_REMINDER
    created_by: Mapped[str] = mapped_column(
        String(32), default="owner", nullable=False
    )  # owner | ai_self_reminder
    title: Mapped[str] = mapped_column(Unicode(200), nullable=False)
    instructions: Mapped[str] = mapped_column(UnicodeText, default="", nullable=False)
    customer_phone: Mapped[str] = mapped_column(String(32), nullable=False)
    customer_name: Mapped[str] = mapped_column(Unicode(200), default="", nullable=False)

    # Scheduling & recurrence ("at 11 a.m.", "again, again, again")
    schedule_mode: Mapped[str] = mapped_column(
        String(24), default="once", nullable=False
    )  # once | daily | weekly | interval
    interval_minutes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata", nullable=False)
    run_at_time_str: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    next_run_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    run_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    max_runs: Mapped[Optional[int]] = mapped_column(Integer, default=1, nullable=True)
    stop_on_customer_reply: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    deal_payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)

    status: Mapped[str] = mapped_column(
        String(32), default="scheduled", nullable=False
    )  # scheduled | completed | paused | cancelled | failed
    last_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_message_id: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    last_result: Mapped[str] = mapped_column(UnicodeText, default="", nullable=False)
    last_error: Mapped[Optional[str]] = mapped_column(Unicode(500), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )



# Register WhatsApp queue and memory tables for create_all and Alembic.
from db import whatsapp as _whatsapp  # noqa: E402,F401


class SalesLead(Base):
    __tablename__ = "leads"
    __table_args__ = (Index("ix_lead_tier", "workspace_id","temperature","score"),
                      Index("ix_lead_phone","workspace_id","phone"))
    phone: Mapped[Optional[str]] = mapped_column(String(32))
    score: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    temperature: Mapped[str] = mapped_column(String(16), default="COLD", server_default="COLD")
    created_at: Mapped[Optional[datetime]] = mapped_column(DateTime, default=utcnow)
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), index=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSON)


class BusinessAnswer(Base):
    """One reviewed customer-facing passage per workspace and question."""
    __tablename__ = "business_answers"
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id"), primary_key=True)
    question: Mapped[str] = mapped_column(Unicode(240), primary_key=True)
    answer: Mapped[str] = mapped_column(UnicodeText)
    source: Mapped[str] = mapped_column(Unicode(240))
    approved_by: Mapped[str] = mapped_column(String(64))
    approved_at: Mapped[datetime] = mapped_column(DateTime)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    retrieval: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, nullable=True)


class WorkspaceRecord:
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class KnowledgeDoc(WorkspaceRecord, Base):
    __tablename__ = "knowledge_docs"
    filename: Mapped[str] = mapped_column(Unicode(240))
    status: Mapped[str] = mapped_column(String(24), default="draft_extracted")
    verified_by: Mapped[Optional[str]] = mapped_column(String(64))
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime)


class KnowledgeChunk(WorkspaceRecord, Base):
    __tablename__ = "knowledge_chunks"
    doc_id: Mapped[str] = mapped_column(ForeignKey("knowledge_docs.id", ondelete="CASCADE"), index=True)
    content: Mapped[str] = mapped_column(UnicodeText)
    embedding: Mapped[Optional[list]] = mapped_column(JSON)


class WorkspaceProperty(WorkspaceRecord, Base):
    __tablename__ = "workspace_properties"
    __table_args__ = (Index("ix_verified_inventory", "workspace_id","status","bhk","price_lakhs"),)
    doc_id: Mapped[str] = mapped_column(ForeignKey("knowledge_docs.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(24), default="draft_extracted")
    verified_by: Mapped[Optional[str]] = mapped_column(String(64))
    verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    project_name: Mapped[str] = mapped_column(Unicode(200))
    developer: Mapped[Optional[str]] = mapped_column(Unicode(200))
    city: Mapped[Optional[str]] = mapped_column(Unicode(120))
    locality: Mapped[Optional[str]] = mapped_column(Unicode(120))
    bhk: Mapped[Optional[int]] = mapped_column(Integer)
    config_label: Mapped[Optional[str]] = mapped_column(Unicode(120))
    carpet_area_sqft: Mapped[Optional[float]] = mapped_column(Float)
    price_lakhs: Mapped[Optional[float]] = mapped_column(Float)
    price_display: Mapped[Optional[str]] = mapped_column(Unicode(160))
    possession_date: Mapped[Optional[str]] = mapped_column(Unicode(120))
    rera_id: Mapped[Optional[str]] = mapped_column(Unicode(120))
    highlights: Mapped[Optional[str]] = mapped_column(UnicodeText)


class TurnLog(WorkspaceRecord, Base):
    __tablename__ = "ai_turn_logs"
    __table_args__ = (UniqueConstraint("workspace_id","message_id"),)
    conversation_id: Mapped[str] = mapped_column(String(64), index=True)
    message_id: Mapped[str] = mapped_column(String(128))
    intent: Mapped[str] = mapped_column(String(80))
    prompt_tokens: Mapped[Optional[int]] = mapped_column(Integer)
    candidate_tokens: Mapped[Optional[int]] = mapped_column(Integer)
    latency_ms: Mapped[int] = mapped_column(Integer)
    burst_count: Mapped[int] = mapped_column(Integer, default=1)
    model: Mapped[Optional[str]] = mapped_column(String(100))


class LeadOutcome(WorkspaceRecord, Base):
    __tablename__ = "lead_outcomes"
    lead_id: Mapped[str] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    outcome: Mapped[str] = mapped_column(String(32))


class WhatsAppSetup(Base):
    """Setup attempt is distinct from the last working connection."""
    __tablename__ = "whatsapp_setup"
    workspace_id: Mapped[str] = mapped_column(ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True)
    state: Mapped[str] = mapped_column(String(24), nullable=False)
    attempt_id: Mapped[Optional[str]] = mapped_column(String(64))
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime)


class WhatsAppSignupState(WorkspaceRecord, Base):
    """Only a digest of the browser state is stored."""
    __tablename__ = "whatsapp_signup_states"
    user_id: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, index=True)


class InboundTurn(WorkspaceRecord, Base):
    __tablename__ = "inbound_turns"
    __table_args__ = (UniqueConstraint("workspace_id","wa_message_id"),)
    wa_message_id: Mapped[str] = mapped_column(String(128))
    conversation_id: Mapped[str] = mapped_column(String(64), index=True)
    message_id: Mapped[str] = mapped_column(String(128))
    pending: Mapped[bool] = mapped_column(Boolean, default=True)
    lease_token: Mapped[Optional[str]] = mapped_column(String(32))
    lease_until: Mapped[Optional[datetime]] = mapped_column(DateTime)
    dispatch_state: Mapped[Optional[str]] = mapped_column(String(20))
