"""Pydantic schemas for WhatsApp connector endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Optional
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
    last_webhook_at: Optional[datetime] = None
    status_details: Optional[str] = None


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
