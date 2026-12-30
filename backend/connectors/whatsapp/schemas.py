"""Pydantic schemas for WhatsApp connector, Embedded Signup, and Inbox endpoints."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field, field_validator

_SIMPLE_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
BridgeStatusLiteral = Literal[
    "initializing",
    "qr_ready",
    "pairing_ready",
    "connecting",
    "connected",
    "reconnecting",
    "disconnected",
    "expired",
    "error",
]


class WhatsAppConnectRequest(BaseModel):
    waba_id: str = Field(..., min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$", description="WhatsApp Business Account ID")
    phone_number_id: str = Field(..., min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$", description="Meta Phone Number ID")
    access_token: str = Field(..., min_length=1, max_length=2048, description="Permanent System User Access Token")
    verify_token: Optional[str] = Field(
        None,
        min_length=24,
        max_length=128,
        description="Custom Webhook Verify Token (auto-generated if omitted; min 24 chars)",
    )
    app_secret: Optional[str] = Field(
        None, max_length=256, description="Meta App Secret for X-Hub-Signature-256 verification"
    )
    agent_id: Optional[str] = Field(
        None, max_length=64, description="PONDO AI Agent ID to bind for conversation routing"
    )


class WhatsAppEmbeddedSignupStartRequest(BaseModel):
    country_code: str = Field(..., description="Dial code e.g. +91")
    phone_number: str = Field(..., description="Business phone number digits")
    agent_id: Optional[str] = Field(None, description="Optional AI agent ID to bind")


class WhatsAppEmbeddedSignupStartResponse(BaseModel):
    valid: bool
    normalized_phone: str
    embedded_signup_available: bool
    meta_app_id: Optional[str] = None
    embedded_signup_config_id: Optional[str] = None
    state_nonce: str
    message: str


class WhatsAppEmbeddedSignupCompleteRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=2048, description="OAuth authorization code from Meta Embedded Signup")
    waba_id: str = Field(..., min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$", description="Selected WhatsApp Business Account ID")
    phone_number_id: Optional[str] = Field(
        None, min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$", description="Selected Meta Phone Number ID (auto-discovered if omitted)"
    )
    agent_id: Optional[str] = Field(None, max_length=64, description="PONDO AI Agent ID to bind")
    state_nonce: str = Field(..., min_length=16, max_length=128, description="Single-use state nonce issued by embedded-signup/start")


class WhatsAppSettingsUpdateRequest(BaseModel):
    agent_id: Optional[str] = None
    automation_paused: Optional[bool] = None
    handoff_enabled: Optional[bool] = None


class WhatsAppStatusResponse(BaseModel):
    emergency_stop: bool = False
    tenant_restricted: bool = False
    setup_state: Literal["not_started","in_progress","incomplete","connected","failed","expired_auth","disconnected"] = "not_started"
    integration_mode: Literal["synthetic","personal_demo","meta"] = "meta"
    live_connected: bool = False
    connected: bool
    status: str
    waba_id: Optional[str] = None
    phone_number_id: Optional[str] = None
    display_phone_number: Optional[str] = None
    verified_name: Optional[str] = None
    verify_token: Optional[str] = None
    webhook_url: str
    agent_id: Optional[str] = None
    agent_name: Optional[str] = None
    business_account_status: Optional[str] = None
    messaging_capability_status: Optional[str] = None
    automation_paused: bool = False
    handoff_enabled: bool = True
    connected_at: Optional[datetime] = None
    last_webhook_at: Optional[datetime] = None
    status_details: Optional[str] = None
    embedded_signup_available: bool = False
    env_credentials_available: bool = False
    bridge_available: bool = False
    transport: str = "meta_cloud"  # meta_cloud | wa_web_bridge
    meta_app_id: Optional[str] = None
    embedded_signup_config_id: Optional[str] = None
    stats: Optional[dict[str, Any]] = None


class WhatsAppBridgeStartRequest(BaseModel):
    phone_number: str = Field("", max_length=32, description="Personal WhatsApp phone with country code, e.g. +9198xxxxxxxx")
    mode: Literal["pairing", "qr"] = Field("pairing", description="pairing (8-digit code) or qr")
    agent_id: Optional[str] = Field(None, max_length=64)
    reset: bool = True


class WhatsAppBridgeStatusResponse(BaseModel):
    workspace_id: str
    status: str  # disconnected | initializing | pairing_ready | qr_ready | connecting | connected | reconnecting | error
    transport: str = "wa_web_bridge"
    pairing_code: Optional[str] = None
    qr_data_url: Optional[str] = None
    display_phone_number: Optional[str] = None
    name: Optional[str] = None
    last_error: Optional[str] = None
    connected: bool = False


class WhatsAppBridgeInboundRequest(BaseModel):
    fromMe: bool = False
    mediaType: Optional[Literal["audio","image"]] = None
    inline: Optional[dict[str,str]] = None
    workspaceId: str = Field(..., min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    messageId: str = Field(..., min_length=1, max_length=128)
    fromPhone: str = Field(..., min_length=1, max_length=64)
    remoteJid: Optional[str] = Field(None, max_length=128)
    quotedId: Optional[str] = Field(None, max_length=128)
    contactName: str = Field("", max_length=200)
    text: str = Field(..., max_length=8192)
    timestamp: Optional[str] = Field(None, max_length=32)


class WhatsAppBridgeStatusSyncRequest(BaseModel):
    workspaceId: str = Field(..., min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    status: BridgeStatusLiteral
    displayPhoneNumber: Optional[str] = Field(None, max_length=32)
    jid: Optional[str] = Field(None, max_length=128)
    name: Optional[str] = Field(None, max_length=160)


class WhatsAppTestMessageRequest(BaseModel):
    to_phone: str = Field(..., min_length=8, max_length=32, description="Recipient phone number with country code")
    message: str = Field(
        "Namaste! This is a test message from PONDO WhatsApp AI Connector.",
        min_length=1,
        max_length=4096,
        description="Text content to send",
    )


class WhatsAppTestMessageResponse(BaseModel):
    success: bool
    message_id: str
    to_phone: str


class SendOperatorMessageRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4096)


class SendTemplateMessageRequest(BaseModel):
    template_name: str = Field(..., min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_]+$")
    language_code: str = Field("en_US", min_length=2, max_length=16, pattern=r"^[a-zA-Z_]+$")


class CustomerUpdateRequest(BaseModel):
    name: Optional[str] = Field(None, max_length=200)
    email: Optional[str] = Field(None, max_length=320)
    notes: Optional[str] = Field(None, max_length=5000)
    tags: Optional[list[str]] = None

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if not _SIMPLE_EMAIL_RE.fullmatch(cleaned):
            raise ValueError("Enter a valid email address.")
        return cleaned


class ContactReOptInRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=300)


class ConversationAgentAssignRequest(BaseModel):
    agent_id: Optional[str] = None


class WhatsAppConnectEnvRequest(BaseModel):
    agent_id: Optional[str] = None


class WhatsAppDealCreateRequest(BaseModel):
    title: str = Field(..., min_length=2, max_length=200)
    customer_name: str = Field("", max_length=200)
    customer_phone: str = Field(..., min_length=8, max_length=32)
    currency: str = Field("INR", max_length=12)
    asking_price: int = Field(..., gt=0)
    target_price: Optional[int] = Field(None, gt=0)
    floor_price: int = Field(..., gt=0)
    terms: str = Field("", max_length=2000)
    agent_id: Optional[str] = None


class WhatsAppDealBulkCreateRequest(BaseModel):
    deals: list[WhatsAppDealCreateRequest] = Field(..., min_length=1, max_length=50)


class WhatsAppDealUpdateRequest(BaseModel):
    title: Optional[str] = Field(None, min_length=2, max_length=200)
    customer_name: Optional[str] = Field(None, max_length=200)
    asking_price: Optional[int] = Field(None, gt=0)
    target_price: Optional[int] = Field(None, gt=0)
    floor_price: Optional[int] = Field(None, gt=0)
    terms: Optional[str] = Field(None, max_length=2000)
    status: Optional[str] = Field(None, max_length=32)
    agent_id: Optional[str] = None


class WhatsAppDealStartRequest(BaseModel):
    use_template: bool = False
    template_name: str = Field("hello_world", max_length=128)
    language_code: str = Field("en_US", max_length=16)
    custom_opening: Optional[str] = Field(None, max_length=1500)


class WhatsAppScheduledTaskCreateRequest(BaseModel):
    customer_phone: str = Field(..., min_length=8, max_length=32)
    customer_name: str = Field("", max_length=200)
    title: str = Field(..., min_length=2, max_length=200)
    instructions: str = Field("", max_length=2000)
    task_type: str = Field("FOLLOW_UP", max_length=32)
    schedule_text: Optional[str] = Field(None, max_length=200)
    next_run_at_iso: Optional[str] = Field(None, max_length=64)
    schedule_mode: str = Field("once", max_length=24)
    interval_minutes: Optional[int] = Field(None, ge=5, le=43200)
    max_runs: Optional[int] = Field(None, ge=1, le=50)
    stop_on_customer_reply: bool = True
    agent_id: Optional[str] = None
    deal_id: Optional[str] = None
    deal_payload: Optional[dict[str, Any]] = None


class BridgeReceipt(BaseModel):
    workspaceId: str = Field(..., min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    messageId: str = Field(min_length=1, max_length=128)
    status: Literal["sent", "delivered", "read", "failed"]
    error: Optional[str] = Field(None, max_length=500)
