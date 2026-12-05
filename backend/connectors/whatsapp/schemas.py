"""Pydantic schemas for WhatsApp connector, Embedded Signup, and Inbox endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional
from pydantic import BaseModel, Field


class WhatsAppConnectRequest(BaseModel):
    waba_id: str = Field(..., description="WhatsApp Business Account ID")
    phone_number_id: str = Field(..., description="Meta Phone Number ID")
    access_token: str = Field(..., description="Permanent System User Access Token")
    verify_token: Optional[str] = Field(
        None, description="Custom Webhook Verify Token (auto-generated if omitted)"
    )
    app_secret: Optional[str] = Field(
        None, description="Meta App Secret for X-Hub-Signature-256 verification"
    )
    agent_id: Optional[str] = Field(
        None, description="PONDO AI Agent ID to bind for conversation routing"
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
    code: str = Field(..., description="OAuth authorization code from Meta Embedded Signup")
    waba_id: str = Field(..., description="Selected WhatsApp Business Account ID")
    phone_number_id: Optional[str] = Field(
        None, description="Selected Meta Phone Number ID (auto-discovered if omitted)"
    )
    agent_id: Optional[str] = Field(None, description="PONDO AI Agent ID to bind")


class WhatsAppSettingsUpdateRequest(BaseModel):
    agent_id: Optional[str] = None
    automation_paused: Optional[bool] = None
    handoff_enabled: Optional[bool] = None


class WhatsAppStatusResponse(BaseModel):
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
    meta_app_id: Optional[str] = None
    embedded_signup_config_id: Optional[str] = None
    stats: Optional[dict[str, Any]] = None


class WhatsAppTestMessageRequest(BaseModel):
    to_phone: str = Field(..., description="Recipient phone number with country code")
    message: str = Field(
        "Namaste! This is a test message from PONDO WhatsApp AI Connector.",
        description="Text content to send",
    )


class WhatsAppTestMessageResponse(BaseModel):
    success: bool
    message_id: str
    to_phone: str


class SendOperatorMessageRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4096)


class SendTemplateMessageRequest(BaseModel):
    template_name: str = Field(..., min_length=1, max_length=128)
    language_code: str = Field("en_US", min_length=2, max_length=16)


class CustomerUpdateRequest(BaseModel):
    name: Optional[str] = Field(None, max_length=200)
    email: Optional[str] = Field(None, max_length=320)
    notes: Optional[str] = Field(None, max_length=5000)
    tags: Optional[list[str]] = None


class ConversationAgentAssignRequest(BaseModel):
    agent_id: Optional[str] = None
