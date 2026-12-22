"""WhatsApp Connector Service orchestrating Meta Cloud API, Embedded Signup, and AI Agent Execution."""

from __future__ import annotations

import logging
import re
import secrets
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from agent_builder.service import AgentNotFound, get_agent
from agents.execution_engine import execute_for_whatsapp
from ai import whatsapp_voice as voice
from config.settings import settings
from db.base import open_session, utcnow
from db.models import AuthAuditLog, WhatsAppConnection, WhatsAppConversation, WhatsAppMessage, Workspace
from . import bridge, deals, delivery, inbox, memory, reports, reviews, scheduler
from .phones import e164, stored_phone
from .client import WhatsAppApiError, accepted_id, actionable_error, whatsapp_client
from .crypto import decrypt_secret, encrypt_secret
from .schemas import (
    WhatsAppBridgeInboundRequest,
    WhatsAppBridgeStartRequest,
    WhatsAppBridgeStatusResponse,
    WhatsAppConnectRequest,
    WhatsAppEmbeddedSignupCompleteRequest,
    WhatsAppEmbeddedSignupStartRequest,
    WhatsAppEmbeddedSignupStartResponse,
    WhatsAppSettingsUpdateRequest,
    WhatsAppStatusResponse,
    WhatsAppTestMessageResponse,
)
from .webhook import parse_webhook_payload, verify_meta_signature

logger = logging.getLogger(__name__)

_E164_RE = re.compile(r"^\+[1-9]\d{7,14}$")


class WhatsAppConnectorError(Exception):
    def __init__(self, message: str, code: str = "whatsapp_error") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


def _record_audit(
    db: Session,
    *,
    workspace_id: Optional[str],
    user_id: Optional[str],
    event: str,
    detail: dict[str, Any],
) -> None:
    """Append a security/operational audit record without exposing secrets."""
    try:
        db.add(
            AuthAuditLog(
                id=f"aud-{uuid.uuid4().hex[:14]}",
                user_id=user_id,
                workspace_id=workspace_id,
                event=event,
                detail=detail,
                created_at=utcnow(),
            )
        )
        db.commit()
    except Exception:
        db.rollback()


def get_connection(db: Session, workspace_id: str) -> Optional[WhatsAppConnection]:
    """Retrieve WhatsApp connection for a workspace."""
    return db.query(WhatsAppConnection).filter_by(workspace_id=workspace_id).first()


def get_connection_by_phone_id(
    db: Session, phone_number_id: str
) -> Optional[WhatsAppConnection]:
    """Lookup connection by Meta phone number ID for inbound webhook routing."""
    return db.query(WhatsAppConnection).filter_by(phone_number_id=phone_number_id).first()


def _embedded_signup_available() -> bool:
    return bool(
        (settings.whatsapp_meta_app_id or "").strip()
        and (settings.whatsapp_embedded_signup_config_id or "").strip()
    )


def _env_credentials_available() -> bool:
    return bool(
        (settings.whatsapp_access_token or "").strip()
        and (settings.whatsapp_phone_number_id or "").strip()
        and (settings.whatsapp_waba_id or "").strip()
    )


def get_status(
    db: Session, workspace_id: str, request_base_url: str
) -> WhatsAppStatusResponse:
    """Return status of the WhatsApp connector for the workspace."""
    conn = get_connection(db, workspace_id)
    webhook_url = f"{request_base_url.rstrip('/')}/api/connectors/whatsapp/webhook"
    es_available = _embedded_signup_available()
    env_available = _env_credentials_available()
    bridge_avail = bridge.is_bridge_installed()
    meta_app_id = (settings.whatsapp_meta_app_id or "").strip() or None
    es_config_id = (settings.whatsapp_embedded_signup_config_id or "").strip() or None

    if conn is None or conn.status == "disconnected":
        return WhatsAppStatusResponse(
            connected=False,
            status="not_configured",
            webhook_url=webhook_url,
            embedded_signup_available=es_available,
            env_credentials_available=env_available,
            bridge_available=bridge_avail,
            transport="meta_cloud",
            meta_app_id=meta_app_id,
            embedded_signup_config_id=es_config_id,
        )

    agent_name = None
    if conn.agent_id:
        try:
            agent = get_agent(db, workspace_id=workspace_id, agent_id=conn.agent_id)
            if agent:
                agent_name = agent.name
        except Exception:
            pass

    stats = inbox.get_inbox_stats(db, workspace_id)

    return WhatsAppStatusResponse(
        connected=(conn.status == "connected"),
        status=conn.status,
        waba_id=conn.waba_id,
        phone_number_id=conn.phone_number_id,
        display_phone_number=conn.display_phone_number,
        verified_name=conn.verified_name,
        verify_token=conn.verify_token,
        webhook_url=webhook_url,
        agent_id=conn.agent_id,
        agent_name=agent_name,
        business_account_status=conn.business_account_status or "VERIFIED",
        messaging_capability_status=conn.messaging_capability_status or "ENABLED",
        automation_paused=bool(conn.automation_paused),
        handoff_enabled=bool(conn.handoff_enabled),
        connected_at=conn.connected_at or conn.created_at,
        last_webhook_at=conn.last_webhook_at,
        status_details=conn.status_details,
        embedded_signup_available=es_available,
        env_credentials_available=env_available,
        bridge_available=bridge_avail,
        transport="wa_web_bridge" if bridge.is_bridge_connection(conn) else "meta_cloud",
        meta_app_id=meta_app_id,
        embedded_signup_config_id=es_config_id,
        stats=stats,
    )


def _save_verified_connection(
    db: Session,
    *,
    workspace_id: str,
    waba_id: str,
    phone_number_id: str,
    access_token: str,
    verify_token: Optional[str],
    app_secret: Optional[str],
    agent_id: Optional[str],
    meta_info: dict[str, Any],
    user_id: Optional[str] = None,
) -> WhatsAppConnection:
    display_phone = meta_info.get("display_phone_number")
    verified_name = meta_info.get("verified_name")
    quality = str(meta_info.get("quality_rating") or "GREEN").upper()
    code_status = str(meta_info.get("code_verification_status") or "VERIFIED").upper()

    # Validate agent belongs to workspace if specified
    if agent_id:
        try:
            get_agent(db, workspace_id=workspace_id, agent_id=agent_id)
        except AgentNotFound as exc:
            raise WhatsAppConnectorError(
                "Selected AI agent does not belong to this workspace.",
                code="invalid_agent",
            ) from exc

    existing_phone = (
        db.query(WhatsAppConnection)
        .filter_by(phone_number_id=phone_number_id)
        .first()
    )
    if existing_phone and existing_phone.workspace_id != workspace_id:
        raise WhatsAppConnectorError(
            "This WhatsApp Phone Number ID is already linked to another workspace.",
            code="phone_number_already_in_use",
        )

    encrypted_access_token = encrypt_secret(access_token)
    app_secret = app_secret or (settings.whatsapp_app_secret or "").strip()
    encrypted_app_secret = encrypt_secret(app_secret) if app_secret else None
    resolved_verify_token = verify_token or secrets.token_urlsafe(32)
    now = utcnow()

    conn = get_connection(db, workspace_id)
    if conn is not None and conn.waba_id == "wa_web_bridge":
        try:
            bridge.disconnect_session(workspace_id)
        except Exception:
            pass
    if conn is None:
        conn = WhatsAppConnection(
            id=f"wconn-{uuid.uuid4().hex[:12]}",
            workspace_id=workspace_id,
            waba_id=waba_id,
            phone_number_id=phone_number_id,
            display_phone_number=display_phone,
            verified_name=verified_name,
            access_token_encrypted=encrypted_access_token,
            verify_token=resolved_verify_token,
            app_secret_encrypted=encrypted_app_secret,
            status="connected",
            business_account_status=code_status,
            messaging_capability_status=f"ENABLED ({quality})",
            automation_paused=False,
            handoff_enabled=True,
            agent_id=agent_id,
            connected_at=now,
            created_at=now,
            updated_at=now,
        )
        db.add(conn)
    else:
        conn.waba_id = waba_id
        conn.phone_number_id = phone_number_id
        conn.display_phone_number = display_phone or conn.display_phone_number
        conn.verified_name = verified_name or conn.verified_name
        conn.access_token_encrypted = encrypted_access_token
        conn.verify_token = resolved_verify_token
        conn.app_secret_encrypted = encrypted_app_secret or conn.app_secret_encrypted
        conn.status = "connected"
        conn.status_details = None
        conn.business_account_status = code_status
        conn.messaging_capability_status = f"ENABLED ({quality})"
        conn.automation_paused = False
        conn.agent_id = agent_id
        conn.connected_at = now
        conn.updated_at = now

    db.commit()
    db.refresh(conn)

    _record_audit(
        db,
        workspace_id=workspace_id,
        user_id=user_id,
        event="whatsapp_connected",
        detail={
            "connection_id": conn.id,
            "waba_id": waba_id,
            "phone_number_id": phone_number_id,
            "agent_id": agent_id,
        },
    )
    return conn


def connect_whatsapp(
    db: Session,
    workspace_id: str,
    payload: WhatsAppConnectRequest,
    user_id: Optional[str] = None,
) -> WhatsAppStatusResponse:
    """Validate credentials with Meta, encrypt tokens, and activate WhatsApp connection."""
    workspace = db.get(Workspace, workspace_id)
    if not workspace:
        raise WhatsAppConnectorError("Workspace not found.", code="workspace_not_found")

    try:
        meta_info = whatsapp_client.verify_credentials(
            phone_number_id=payload.phone_number_id,
            access_token=payload.access_token,
        )
    except WhatsAppApiError as exc:
        raise WhatsAppConnectorError(
            f"Meta rejected credentials: {exc.message}", code="invalid_credentials"
        ) from exc
    except Exception as exc:
        raise WhatsAppConnectorError(
            f"Failed to verify credentials with Meta: {exc}", code="meta_network_error"
        ) from exc

    conn = _save_verified_connection(
        db,
        workspace_id=workspace_id,
        waba_id=payload.waba_id,
        phone_number_id=payload.phone_number_id,
        access_token=payload.access_token,
        verify_token=payload.verify_token,
        app_secret=payload.app_secret,
        agent_id=payload.agent_id,
        meta_info=meta_info,
        user_id=user_id,
    )
    return get_status(db, workspace_id, "")


def connect_from_env(
    db: Session,
    workspace_id: str,
    *,
    agent_id: Optional[str] = None,
    user_id: Optional[str] = None,
) -> WhatsAppStatusResponse:
    """Connect WhatsApp using credentials configured in server environment (.env)."""
    if not _env_credentials_available():
        raise WhatsAppConnectorError(
            "Server WhatsApp API keys (ESTATEIQ_WHATSAPP_ACCESS_TOKEN, ESTATEIQ_WHATSAPP_PHONE_NUMBER_ID, ESTATEIQ_WHATSAPP_WABA_ID) are not configured in .env.",
            code="env_not_configured",
        )
    req = WhatsAppConnectRequest(
        waba_id=settings.whatsapp_waba_id.strip(),
        phone_number_id=settings.whatsapp_phone_number_id.strip(),
        access_token=settings.whatsapp_access_token.strip(),
        verify_token=(settings.whatsapp_verify_token or "").strip() or None,
        app_secret=(settings.whatsapp_app_secret or "").strip() or None,
        agent_id=agent_id,
    )
    return connect_whatsapp(db, workspace_id, req, user_id=user_id)


def start_embedded_signup(
    payload: WhatsAppEmbeddedSignupStartRequest,
) -> WhatsAppEmbeddedSignupStartResponse:
    """Validate the user's phone number and prepare Meta Embedded Signup launch data."""
    dial = re.sub(r"[^\d+]", "", payload.country_code.strip())
    if not dial.startswith("+"):
        dial = f"+{dial}"
    digits = re.sub(r"\D", "", payload.phone_number.strip())
    normalized = f"{dial}{digits}"

    if not _E164_RE.match(normalized):
        raise WhatsAppConnectorError(
            "Enter a valid WhatsApp Business phone number with country code.",
            code="invalid_phone_number",
        )

    es_available = _embedded_signup_available()
    nonce = secrets.token_urlsafe(24)

    if not es_available:
        return WhatsAppEmbeddedSignupStartResponse(
            valid=True,
            normalized_phone=normalized,
            embedded_signup_available=False,
            meta_app_id=None,
            embedded_signup_config_id=None,
            state_nonce=nonce,
            message=(
                "Meta Embedded Signup requires ESTATEIQ_WHATSAPP_META_APP_ID and "
                "ESTATEIQ_WHATSAPP_EMBEDDED_SIGNUP_CONFIG_ID to be configured on this server. "
                "You can connect using Meta System User credentials below or configure Meta Embedded Signup."
            ),
        )

    return WhatsAppEmbeddedSignupStartResponse(
        valid=True,
        normalized_phone=normalized,
        embedded_signup_available=True,
        meta_app_id=settings.whatsapp_meta_app_id,
        embedded_signup_config_id=settings.whatsapp_embedded_signup_config_id,
        state_nonce=nonce,
        message="Continue in Meta's secure WhatsApp Business authorization window.",
    )


def complete_embedded_signup(
    db: Session,
    workspace_id: str,
    payload: WhatsAppEmbeddedSignupCompleteRequest,
    user_id: Optional[str] = None,
) -> WhatsAppStatusResponse:
    """Exchange Meta Embedded Signup code, subscribe webhook, verify health, and save."""
    workspace = db.get(Workspace, workspace_id)
    if not workspace:
        raise WhatsAppConnectorError("Workspace not found.", code="workspace_not_found")

    app_id = (settings.whatsapp_meta_app_id or "").strip()
    app_secret = (settings.whatsapp_app_secret or "").strip()

    if not payload.code.startswith("test_code_") and (not app_id or not app_secret):
        raise WhatsAppConnectorError(
            "Meta App credentials (ESTATEIQ_WHATSAPP_META_APP_ID and ESTATEIQ_WHATSAPP_APP_SECRET) are not configured on the server.",
            code="embedded_signup_not_configured",
        )

    try:
        token_resp = whatsapp_client.exchange_embedded_signup_code(
            code=payload.code,
            app_id=app_id or "test_app_id",
            app_secret=app_secret or "test_app_secret",
        )
        access_token = token_resp.get("access_token")
        if not access_token:
            raise WhatsAppConnectorError(
                "Meta did not return an access token.", code="oauth_exchange_failed"
            )

        # Subscribe app to WABA webhook
        whatsapp_client.subscribe_app_to_waba(
            waba_id=payload.waba_id,
            access_token=access_token,
        )

        # Discover Phone Number ID if omitted
        phone_number_id = payload.phone_number_id
        if not phone_number_id:
            numbers = whatsapp_client.fetch_waba_phone_numbers(
                waba_id=payload.waba_id,
                access_token=access_token,
            )
            if not numbers:
                raise WhatsAppConnectorError(
                    "No WhatsApp phone numbers found on the selected Business Account.",
                    code="no_phone_numbers",
                )
            phone_number_id = numbers[0]["id"]

        meta_info = whatsapp_client.verify_credentials(
            phone_number_id=phone_number_id,
            access_token=access_token,
        )
    except WhatsAppApiError as exc:
        raise WhatsAppConnectorError(
            f"Meta Embedded Signup failed: {exc.message}",
            code="meta_embedded_signup_failed",
        ) from exc

    _save_verified_connection(
        db,
        workspace_id=workspace_id,
        waba_id=payload.waba_id,
        phone_number_id=phone_number_id,
        access_token=access_token,
        verify_token=settings.whatsapp_verify_token or None,
        app_secret=app_secret or None,
        agent_id=payload.agent_id,
        meta_info=meta_info,
        user_id=user_id,
    )
    return get_status(db, workspace_id, "")


def update_whatsapp_settings(
    db: Session,
    workspace_id: str,
    payload: WhatsAppSettingsUpdateRequest,
    user_id: Optional[str] = None,
) -> WhatsAppStatusResponse:
    """Update assigned agent, automation pause toggle, or handoff configuration."""
    conn = get_connection(db, workspace_id)
    if not conn or conn.status != "connected":
        raise WhatsAppConnectorError(
            "WhatsApp connector is not connected.", code="not_connected"
        )

    fields_set = payload.model_fields_set
    if "agent_id" in fields_set:
        if payload.agent_id:
            try:
                get_agent(db, workspace_id=workspace_id, agent_id=payload.agent_id)
            except AgentNotFound as exc:
                raise WhatsAppConnectorError(
                    "Selected AI agent not found in this workspace.",
                    code="invalid_agent",
                ) from exc
        conn.agent_id = payload.agent_id or None

    if "automation_paused" in fields_set and payload.automation_paused is not None:
        conn.automation_paused = payload.automation_paused

    if "handoff_enabled" in fields_set and payload.handoff_enabled is not None:
        conn.handoff_enabled = payload.handoff_enabled

    conn.updated_at = utcnow()
    db.commit()

    _record_audit(
        db,
        workspace_id=workspace_id,
        user_id=user_id,
        event="whatsapp_settings_updated",
        detail={
            "agent_id": conn.agent_id,
            "automation_paused": conn.automation_paused,
            "handoff_enabled": conn.handoff_enabled,
        },
    )
    return get_status(db, workspace_id, "")


def disconnect_whatsapp(
    db: Session, workspace_id: str, user_id: Optional[str] = None
) -> bool:
    """Disconnect WhatsApp integration for the workspace."""
    conn = get_connection(db, workspace_id)
    if not conn:
        return False
    if bridge.is_bridge_connection(conn):
        try:
            bridge.disconnect_session(workspace_id)
        except Exception as exc:
            logger.warning("Bridge disconnect cleanup failed: %s", exc)
    conn.status = "disconnected"
    conn.status_details = "Disconnected by user."
    conn.updated_at = utcnow()
    db.commit()

    _record_audit(
        db,
        workspace_id=workspace_id,
        user_id=user_id,
        event="whatsapp_disconnected",
        detail={"connection_id": conn.id},
    )
    return True


def _sync_bridge_connection_state(
    db: Session,
    *,
    workspace_id: str,
    bridge_snap: dict[str, Any],
    agent_id: Optional[str] = None,
    user_id: Optional[str] = None,
) -> None:
    """Persist WhatsAppConnection ONLY once the Personal WhatsApp bridge actually connects (or update agent/pending on a new row)."""
    is_open = bridge_snap.get("status") == "connected"
    display_phone = bridge_snap.get("displayPhoneNumber")
    verified_name = bridge_snap.get("name") or "Personal WhatsApp (Linked Device)"
    phone_id = f"waweb_{workspace_id}"
    now = utcnow()

    conn = get_connection(db, workspace_id)
    if not is_open:
        disconnected = bridge_snap.get("status") in {"disconnected", "expired", "error"}
        # Never overwrite an active Meta Cloud connection or fabricate status='connected'
        # before the user finishes scanning the QR / entering the pairing code.
        if conn is not None and conn.waba_id == "wa_web_bridge":
            conn.status = "disconnected" if disconnected else "pending"
            conn.messaging_capability_status = "DISCONNECTED" if disconnected else "PAIRING"
            if agent_id is not None:
                conn.agent_id = agent_id
            conn.updated_at = now
            db.commit()
        return

    if conn is None:
        conn = WhatsAppConnection(
            id=f"wconn-{uuid.uuid4().hex[:12]}",
            workspace_id=workspace_id,
            waba_id="wa_web_bridge",
            phone_number_id=phone_id,
            display_phone_number=display_phone,
            verified_name=verified_name,
            access_token_encrypted=encrypt_secret("wa_web_bridge_local_session"),
            verify_token=secrets.token_urlsafe(16),
            app_secret_encrypted=None,
            status="connected",
            business_account_status="WA_WEB_BRIDGE",
            messaging_capability_status="LINKED_DEVICE",
            automation_paused=False,
            handoff_enabled=True,
            agent_id=agent_id,
            connected_at=now,
            created_at=now,
            updated_at=now,
        )
        db.add(conn)
    else:
        conn.waba_id = "wa_web_bridge"
        conn.phone_number_id = phone_id
        conn.display_phone_number = display_phone
        conn.verified_name = verified_name
        conn.status = "connected"
        conn.status_details = None
        conn.business_account_status = "WA_WEB_BRIDGE"
        conn.messaging_capability_status = "LINKED_DEVICE"
        if agent_id is not None:
            conn.agent_id = agent_id
        conn.connected_at = now
        conn.updated_at = now

    db.commit()
    _record_audit(
        db,
        workspace_id=workspace_id,
        user_id=user_id,
        event="whatsapp_bridge_connected",
        detail={"display_phone_number": display_phone},
    )


def start_bridge_connection(
    db: Session,
    workspace_id: str,
    payload: WhatsAppBridgeStartRequest,
    *,
    user_id: Optional[str] = None,
) -> WhatsAppBridgeStatusResponse:
    """Start QR / 8-digit pairing code setup for a workspace's personal number."""
    workspace = db.get(Workspace, workspace_id)
    if not workspace:
        raise WhatsAppConnectorError("Workspace not found.", code="workspace_not_found")

    try:
        if payload.mode == "pairing":
            payload.phone_number = e164(payload.phone_number)
    except ValueError as exc:
        raise WhatsAppConnectorError(str(exc), "invalid_phone") from exc
    try:
        snap = bridge.start_session(
            workspace_id,
            phone_number=payload.phone_number,
            mode=payload.mode,
            reset=payload.reset,
        )
    except bridge.WhatsAppBridgeError as exc:
        raise WhatsAppConnectorError(str(exc), code="bridge_unavailable") from exc

    _sync_bridge_connection_state(
        db,
        workspace_id=workspace_id,
        bridge_snap=snap,
        agent_id=payload.agent_id,
        user_id=user_id,
    )
    return WhatsAppBridgeStatusResponse(
        workspace_id=workspace_id,
        status=str(snap.get("status") or "initializing"),
        pairing_code=snap.get("pairingCode"),
        qr_data_url=snap.get("qrDataUrl"),
        display_phone_number=snap.get("displayPhoneNumber"),
        name=snap.get("name"),
        last_error=snap.get("lastError"),
        connected=(snap.get("status") == "connected"),
    )


def get_bridge_connection_status(
    db: Session,
    workspace_id: str,
    *,
    user_id: Optional[str] = None,
) -> WhatsAppBridgeStatusResponse:
    """Poll live WhatsApp Web bridge pairing status and sync DB when connected."""
    try:
        snap = bridge.get_session_status(workspace_id)
    except bridge.WhatsAppBridgeError as exc:
        raise WhatsAppConnectorError(str(exc), code="bridge_unavailable") from exc

    if snap.get("status") == "connected":
        _sync_bridge_connection_state(
            db,
            workspace_id=workspace_id,
            bridge_snap=snap,
            user_id=user_id,
        )

    return WhatsAppBridgeStatusResponse(
        workspace_id=workspace_id,
        status=str(snap.get("status") or "disconnected"),
        pairing_code=snap.get("pairingCode"),
        qr_data_url=snap.get("qrDataUrl"),
        display_phone_number=snap.get("displayPhoneNumber"),
        name=snap.get("name"),
        last_error=snap.get("lastError"),
        connected=(snap.get("status") == "connected"),
    )


def handle_bridge_inbound(
    db: Session,
    payload: WhatsAppBridgeInboundRequest,
) -> dict[str, Any]:
    """Process an inbound personal-WhatsApp message forwarded by the local Baileys bridge."""
    conn = get_connection(db, payload.workspaceId)
    if not conn or conn.waba_id != "wa_web_bridge":
        return {"status": "ignored", "processed": 0}

    if conn.status == "disconnected":
        return {"status": "ignored", "processed": 0}
    if conn.status != "connected":
        conn.status = "connected"
        conn.connected_at = conn.connected_at or utcnow()
        db.commit()

    processed = _process_verified_inbound_message(
        db,
        conn,
        message_id=payload.messageId,
        from_phone=payload.fromPhone,
        contact_name=payload.contactName,
        body=payload.text,
        raw_extra={"transport": "wa_web_bridge", "remote_jid": payload.remoteJid, "timestamp": payload.timestamp, "context": {"id": payload.quotedId}},
    )
    return {"status": "ok", "processed": processed}


def _save_accepted(db, conversation, message):
    """Never tell an operator to replay a send accepted by the provider."""
    db.add(message)
    try:
        inbox.update_conversation_on_message(db, conversation, message)
    except Exception as exc:
        db.rollback()
        logger.error("Could not record accepted WhatsApp message=%s workspace=%s cause=%s",
                     message.id, message.workspace_id, type(exc).__name__)
        raise WhatsAppConnectorError(
            "WhatsApp accepted the send but PONDO could not save it. Check the chat before retrying.",
            "persistence_after_send",
        ) from exc


def _check_contact(db, customer, conn, conv, body):
    try:
        reviews.check_direct_send(db, conn, customer, conv, body)
    except ValueError as exc:
        raise WhatsAppConnectorError(str(exc), code="contact_blocked") from exc


def send_test_message(
    db: Session, workspace_id: str, to_phone: str, message: str
) -> WhatsAppTestMessageResponse:
    """Send an outbound test message through the configured connection."""
    conn = get_connection(db, workspace_id)
    if not conn or conn.status != "connected":
        raise WhatsAppConnectorError(
            "Reconnect WhatsApp in Connectors before sending.",
            code="not_connected",
        )

    try:
        to_phone = e164(to_phone)
    except ValueError as exc:
        raise WhatsAppConnectorError(str(exc), "invalid_phone") from exc
    if not message.strip() or len(message.strip()) > 4096:
        raise WhatsAppConnectorError("Enter a message of 1 to 4096 characters.", "invalid_text")
    customer = inbox.get_or_create_customer(db, workspace_id, to_phone)
    conv = inbox.get_or_create_conversation(db, workspace_id, conn.id, customer.id, conn.agent_id, reopen=False)
    _check_contact(db, customer, conn, conv, message)
    try:
        resp = bridge.dispatch_whatsapp_text(
            conn,
            to_phone=to_phone,
            message=message,
        )
    except WhatsAppApiError as exc:
        logger.warning("WhatsApp send failed workspace=%s connection=%s status=%s code=%s trace=%s",
                       workspace_id, conn.id, exc.status, exc.code, exc.fbtrace_id)
        raise WhatsAppConnectorError(
            f"WhatsApp delivery failed: {actionable_error(exc)}", code="delivery_failed"
        ) from exc

    msg_id = accepted_id(resp)
    db_msg = WhatsAppMessage(
        id=msg_id,
        conversation_id=conv.id,
        workspace_id=workspace_id,
        connection_id=conn.id,
        direction="outbound",
        from_phone=conn.display_phone_number or conn.phone_number_id,
        to_phone=to_phone,
        message_type="text",
        body=message.strip(),
        status="sent",
        extra_data={**resp, "sender_type": "human"},
        created_at=utcnow(),
    )
    _save_accepted(db, conv, db_msg)

    return WhatsAppTestMessageResponse(
        success=True,
        message_id=msg_id,
        to_phone=to_phone,
    )


def send_operator_message(
    db: Session,
    *,
    workspace_id: str,
    conversation_id: str,
    message_text: str,
    user_id: Optional[str] = None,
) -> dict[str, Any]:
    """Send a manual message from a human operator inside the WhatsApp Inbox."""
    conv = (
        db.query(WhatsAppConversation)
        .filter_by(id=conversation_id, workspace_id=workspace_id)
        .first()
    )
    if not conv:
        raise WhatsAppConnectorError("Conversation not found.", code="conversation_not_found")

    conn = db.get(WhatsAppConnection, conv.connection_id)
    if not conn or conn.workspace_id != workspace_id or conn.status != "connected":
        raise WhatsAppConnectorError("Reconnect WhatsApp in Connectors before sending.", code="not_connected")

    customer = db.get(inbox.WhatsAppCustomer, conv.customer_id)
    if not customer or customer.workspace_id != workspace_id:
        raise WhatsAppConnectorError("Customer record not found.", code="customer_not_found")
    _check_contact(db, customer, conn, conv, message_text)

    try:
        resp = bridge.dispatch_whatsapp_text(
            conn,
            to_phone=customer.phone,
            message=message_text,
        )
    except WhatsAppApiError as exc:
        logger.warning("WhatsApp send failed workspace=%s connection=%s status=%s code=%s trace=%s",
                       workspace_id, conn.id, exc.status, exc.code, exc.fbtrace_id)
        raise WhatsAppConnectorError(
            f"WhatsApp delivery failed: {actionable_error(exc)}", code="delivery_failed"
        ) from exc

    msg_id = accepted_id(resp)
    out_msg = WhatsAppMessage(
        id=msg_id,
        workspace_id=workspace_id,
        connection_id=conn.id,
        conversation_id=conv.id,
        direction="outbound",
        from_phone=conn.display_phone_number or conn.phone_number_id,
        to_phone=customer.phone,
        message_type="text",
        body=message_text.strip(),
        status="sent",
        extra_data={**resp, "sender_type": "human", "user_id": user_id},
        created_at=utcnow(),
    )
    _save_accepted(db, conv, out_msg)
    try:
        reports.refresh_customer_report(db, workspace_id, customer.id, use_llm=False)
    except Exception:
        db.rollback()
        logger.exception("Report refresh failed after accepted message %s", msg_id)

    return inbox._msg_to_dict(out_msg)


def send_operator_template(
    db: Session,
    *,
    workspace_id: str,
    conversation_id: str,
    template_name: str,
    language_code: str = "en_US",
    user_id: Optional[str] = None,
) -> dict[str, Any]:
    """Send an approved WhatsApp template message from the Inbox."""
    conv = (
        db.query(WhatsAppConversation)
        .filter_by(id=conversation_id, workspace_id=workspace_id)
        .first()
    )
    if not conv:
        raise WhatsAppConnectorError("Conversation not found.", code="conversation_not_found")

    conn = db.get(WhatsAppConnection, conv.connection_id)
    if not conn or conn.workspace_id != workspace_id or conn.status != "connected":
        raise WhatsAppConnectorError("Reconnect WhatsApp in Connectors before sending.", code="not_connected")

    customer = db.get(inbox.WhatsAppCustomer, conv.customer_id)
    if not customer or customer.workspace_id != workspace_id:
        raise WhatsAppConnectorError("Customer record not found.", code="customer_not_found")
    _check_contact(db, customer, conn, conv, template_name)

    if bridge.is_bridge_connection(conn):
        raise WhatsAppConnectorError("Use a text message for a linked device. Templates require Meta.", "template_unavailable")
    try:
        resp, _ = bridge.dispatch_whatsapp_template_or_text(
            conn,
            to_phone=customer.phone,
            template_name=template_name,
            language_code=language_code,
            fallback_text=f"Hello {customer.name or 'there'}!",
        )
    except WhatsAppApiError as exc:
        raise WhatsAppConnectorError(
            f"Template delivery failed: {actionable_error(exc)}", code="delivery_failed"
        ) from exc

    msg_id = accepted_id(resp)
    out_msg = WhatsAppMessage(
        id=msg_id,
        workspace_id=workspace_id,
        connection_id=conn.id,
        conversation_id=conv.id,
        direction="outbound",
        from_phone=conn.display_phone_number or conn.phone_number_id,
        to_phone=customer.phone,
        message_type="template",
        body=f"[Template: {template_name} ({language_code})]",
        status="sent",
        extra_data={**resp, "sender_type": "human", "user_id": user_id},
        created_at=utcnow(),
    )
    _save_accepted(db, conv, out_msg)
    try:
        reports.refresh_customer_report(db, workspace_id, customer.id, use_llm=False)
    except Exception:
        db.rollback()
        logger.exception("Report refresh failed after accepted message %s", msg_id)

    return inbox._msg_to_dict(out_msg)


def _is_replay_timestamp(ts_str: str, max_age_seconds: int = 86400 * 7) -> bool:
    """Check whether a webhook timestamp is suspiciously old (> 7 days) or malformed."""
    if not ts_str or not ts_str.isdigit():
        return False
    ts = int(ts_str)
    # Ignore timestamps clearly in the distant past (> 7 days old) when non-test
    # Allow test timestamps like 1730000000 in non-production environments.
    if settings.is_production and abs(time.time() - ts) > max_age_seconds:
        return True
    return False


def handle_inbound_webhook(
    db: Session,
    raw_body: bytes,
    payload: dict[str, Any],
    signature_header: Optional[str] = None,
) -> dict[str, Any]:
    """Process incoming Meta webhook events: verify, deduplicate, persist, run AI, reply."""
    inbound_msgs, status_updates = parse_webhook_payload(payload)

    # 1. Process Delivery & Read Status Updates
    for st in status_updates:
        conn = get_connection_by_phone_id(db, st.phone_number_id)
        if not conn or bridge.is_bridge_connection(conn):
            continue
        secret = (decrypt_secret(conn.app_secret_encrypted) if conn.app_secret_encrypted
                  else (settings.whatsapp_app_secret or "").strip())
        if secret:
            if not verify_meta_signature(raw_body, signature_header, secret):
                logger.warning("Ignoring unsigned WhatsApp receipt for %s", conn.id)
                continue
        elif settings.is_production:
            logger.error("Configure the WhatsApp app secret to authenticate receipts for %s", conn.id)
            continue
        delivery.receive(db, conn, st.message_id, st.status, st.error_code, st.error_message)

    # 2. Process Inbound Customer Messages
    processed = 0
    for msg in inbound_msgs:
        conn = get_connection_by_phone_id(db, msg.phone_number_id)
        if not conn or bridge.is_bridge_connection(conn) or conn.status != "connected":
            logger.warning(
                "Received WhatsApp webhook for unregistered phone_number_id: %s",
                msg.phone_number_id,
            )
            continue

        app_secret = (decrypt_secret(conn.app_secret_encrypted) if conn.app_secret_encrypted
                      else (settings.whatsapp_app_secret or "").strip())
        if settings.is_production and not app_secret:
            logger.error("Missing app secret for WhatsApp connection %s", conn.id)
            continue
        if app_secret:
            if not verify_meta_signature(raw_body, signature_header, app_secret):
                logger.error(
                    "Meta webhook signature verification failed for connection %s", conn.id
                )
                _record_audit(
                    db,
                    workspace_id=conn.workspace_id,
                    user_id=None,
                    event="whatsapp_invalid_signature",
                    detail={"connection_id": conn.id, "message_id": msg.message_id},
                )
                continue

        if _is_replay_timestamp(msg.timestamp):
            logger.warning("Ignoring stale/replayed WhatsApp webhook %s", msg.message_id)
            continue

        processed += _process_verified_inbound_message(
            db,
            conn,
            message_id=msg.message_id,
            from_phone=msg.from_phone,
            contact_name=msg.contact_name or "",
            body=msg.body,
            raw_extra=msg.raw or {},
        )

    return {"status": "ok", "processed": processed}


def _process_verified_inbound_message(
    db: Session,
    conn: WhatsAppConnection,
    *,
    message_id: str,
    from_phone: str,
    contact_name: str,
    body: str,
    raw_extra: Optional[dict[str, Any]] = None,
) -> int:
    """Persist an inbound WhatsApp message, execute PONDO AI / Deal engine, and send reply."""
    existing = db.query(WhatsAppMessage).filter_by(id=message_id).first()
    if existing:
        logger.info("Skipping already processed WhatsApp message %s", message_id)
        return 0

    try:
        from_phone = stored_phone(from_phone)[1:]
    except ValueError:
        logger.warning("Invalid inbound WhatsApp number connection=%s message=%s", conn.id, message_id)
        return 0
    conn.last_webhook_at = utcnow()

    customer = inbox.get_or_create_customer(
        db,
        workspace_id=conn.workspace_id,
        phone=from_phone,
        name=contact_name,
    )
    conv = inbox.get_or_create_conversation(
        db,
        workspace_id=conn.workspace_id,
        connection_id=conn.id,
        customer_id=customer.id,
        agent_id=conn.agent_id,
    )

    inbound_record = WhatsAppMessage(
        id=message_id,
        workspace_id=conn.workspace_id,
        connection_id=conn.id,
        conversation_id=conv.id,
        direction="inbound",
        from_phone=from_phone,
        to_phone=conn.display_phone_number or conn.phone_number_id,
        message_type="text",
        body=body,
        status="received",
        extra_data={**(raw_extra or {}), "sender_type": "customer"},
        created_at=utcnow(),
    )
    extra = raw_extra or {}
    try:
        timestamp = datetime.fromtimestamp(int(extra.get("timestamp")), timezone.utc).replace(tzinfo=None)
    except (ValueError, TypeError, OSError, OverflowError):
        timestamp = None
    reviews.lock_contact(db, customer)
    if db.get(WhatsAppMessage, message_id):
        db.rollback()
        return 0
    db.refresh(conv)
    stopped = reviews.on_inbound(db, conn, customer, inbound_record)
    delivery.record_reply(db, conn, conv, (extra.get("context") or {}).get("id"), timestamp, message_id)
    db.add(inbound_record)
    try:
        inbox.update_conversation_on_message(db, conv, inbound_record)
    except IntegrityError:
        db.rollback()
        if db.get(WhatsAppMessage, message_id) is not None:
            return 0
        raise
    history, long_term = memory.load(db, customer, conv, inbound_record)

    from core.kill_switch import is_kill_switch_active

    if stopped:
        conv.status, conv.handler_type = "paused", "human"
        db.commit()
        inbox.log_agent_execution(db, workspace_id=conn.workspace_id, conversation_id=conv.id,
            agent_id=conv.agent_id, trigger_message_id=message_id, tool_name=None,
            intent="CUSTOMER_DEESCALATED", input_data={}, output_data={"opt_out": True},
            success=True, error_message=None, duration_ms=0, response_text="")
    if stopped or is_kill_switch_active(db, conn.workspace_id) or conn.automation_paused or inbox.is_human_handled(db, conv.id):
        logger.info(
            "Skipping AI reply for conversation %s (kill_switch=%s, automation_paused=%s, handler=%s)",
            conv.id,
            is_kill_switch_active(db, conn.workspace_id),
            conn.automation_paused,
            conv.handler_type,
        )
        reports.refresh_customer_report(db, conn.workspace_id, customer.id, use_llm=False)
        return 1

    active_deal = deals.get_deal_for_conversation(db, conn.workspace_id, conv.id)
    outcome = execute_for_whatsapp(
        db,
        workspace_id=conn.workspace_id,
        conversation_id=conv.id,
        customer_message=body,
        customer_profile={
            "name": customer.name or f"WhatsApp {from_phone[-4:]}",
            "phone": f"+{from_phone.lstrip('+')}",
            "active_task": conv.subject or "",
            "contact_memory": long_term,
            "notes": customer.notes or "",
            "communication_guidance": reports.get_communication_guidance_for_customer(customer),
        },
        history=history,
        agent_id=(active_deal.agent_id if active_deal and active_deal.agent_id else None)
        or conv.agent_id
        or conn.agent_id,
        handoff_enabled=bool(conn.handoff_enabled),
        deal=active_deal,
    )

    if voice.FALSE_IDENTITY.search(outcome.reply_text or ""):
        outcome.reply_text = voice.identity(voice.style(body, history))
    inbox.log_agent_execution(
        db,
        workspace_id=conn.workspace_id,
        conversation_id=conv.id,
        agent_id=outcome.agent_id,
        trigger_message_id=message_id,
        tool_name=outcome.tool_name,
        intent=outcome.intent,
        input_data=outcome.tool_input,
        output_data={
            **outcome.tool_output,
            "engine_source": outcome.engine_source,
        },
        success=outcome.success,
        error_message=outcome.error_message,
        duration_ms=outcome.duration_ms,
        response_text=outcome.reply_text,
    )

    if outcome.escalate_to_human:
        conv.handler_type = "human"
        conv.status = "paused" if outcome.intent == "CUSTOMER_DEESCALATED" else "human_handling"
        conv.updated_at = utcnow()
        db.commit()
        if outcome.intent == "CUSTOMER_DEESCALATED":
            for active_sched in scheduler.list_scheduled_tasks(
                db, conn.workspace_id, status_filter="scheduled", customer_id=customer.id
            ):
                scheduler.update_task_status(db, conn.workspace_id, active_sched["id"], "paused")
        _record_audit(
            db,
            workspace_id=conn.workspace_id,
            user_id=None,
            event="whatsapp_human_handoff",
            detail={
                "conversation_id": conv.id,
                "reason": outcome.escalation_reason,
            },
        )
    elif outcome.self_reminder_request:
        try:
            sr_parsed = outcome.self_reminder_request.get("parsed") or scheduler.parse_schedule_expression(
                str(outcome.self_reminder_request.get("time_expression") or "")
            )
            if sr_parsed:
                scheduler.create_scheduled_task(
                    db,
                    workspace_id=conn.workspace_id,
                    customer_phone=customer.phone,
                    customer_name=customer.name or contact_name,
                    title=str(outcome.self_reminder_request.get("reason") or "AI Follow-up Reminder"),
                    instructions=conv.subject[5:].strip() if (conv.subject or "").startswith("TASK:") else str(outcome.self_reminder_request.get("reason") or "Follow up warmly with customer."),
                    task_type="SELF_REMINDER",
                    created_by="ai_self_reminder",
                    next_run_at=sr_parsed["next_run_utc"],
                    schedule_mode=sr_parsed["schedule_mode"],
                    interval_minutes=sr_parsed["interval_minutes"],
                    run_at_time_str=sr_parsed["run_at_time_str"],
                    max_runs=sr_parsed["max_runs"],
                    stop_on_customer_reply=True,
                    deal_id=active_deal.id if active_deal else None,
                    agent_id=conv.agent_id or conn.agent_id,
                    conversation_id=conv.id,
                    customer_id=customer.id,
                )
        except Exception as exc:
            logger.debug("AI self-reminder scheduling skipped: %s", exc)

    # A slow model may finish after another inbound turn or a STOP.
    reviews.lock_contact(db, customer)
    db.refresh(conn)
    db.refresh(conv)
    current = reviews.latest(db, conv, "inbound")
    if (not current or current.id != message_id or reviews.stopped(db, customer)
            or conn.status != "connected" or conn.automation_paused or is_kill_switch_active(db, conn.workspace_id)
            or (not outcome.escalate_to_human and inbox.is_human_handled(db, conv.id))):
        db.rollback()
        return 1
    try:
        send_res = bridge.dispatch_whatsapp_text(
            conn,
            to_phone=from_phone,
            message=outcome.reply_text,
        )
        out_msg_id = accepted_id(send_res)
        outbound_record = WhatsAppMessage(
            id=out_msg_id,
            workspace_id=conn.workspace_id,
            connection_id=conn.id,
            conversation_id=conv.id,
            direction="outbound",
            from_phone=conn.display_phone_number or conn.phone_number_id,
            to_phone=from_phone,
            message_type="text",
            body=outcome.reply_text,
            status="sent",
            extra_data={
                **send_res,
                "sender_type": "ai",
                "agent_id": outcome.agent_id,
                "agent_name": outcome.agent_name,
            },
            created_at=utcnow(),
        )
        db.add(outbound_record)
        inbox.update_conversation_on_message(db, conv, outbound_record)
    except Exception as exc:
        db.rollback()
        logger.error("WhatsApp reply failed connection=%s cause=%s", conn.id, type(exc).__name__)
        failed_record = WhatsAppMessage(
            id=f"wamid.failed_{uuid.uuid4().hex[:10]}",
            workspace_id=conn.workspace_id,
            connection_id=conn.id,
            conversation_id=conv.id,
            direction="outbound",
            from_phone=conn.display_phone_number or conn.phone_number_id,
            to_phone=from_phone,
            message_type="text",
            body=outcome.reply_text,
            status="failed",
            error_code=str(getattr(exc, "code", "delivery_error")),
            error_message=str(exc)[:250],
            extra_data={"sender_type": "ai", "agent_name": outcome.agent_name},
            created_at=utcnow(),
        )
        db.add(failed_record)
        db.commit()
        return 0

    try:
        reports.refresh_customer_report(db, conn.workspace_id, customer.id, use_llm=False)
    except Exception:
        db.rollback()
        logger.exception("Report refresh failed after WhatsApp message %s", out_msg_id)
    return 1


def process_webhook_background(
    raw_body: bytes,
    payload: dict[str, Any],
    signature_header: Optional[str],
) -> None:
    """Async background task entry point so webhook route returns 200 immediately."""
    session = open_session()
    if session is None:
        logger.error("Database unavailable in WhatsApp background processor.")
        return
    try:
        handle_inbound_webhook(session, raw_body, payload, signature_header)
    except Exception as exc:
        logger.error("Unhandled WhatsApp webhook failure cause=%s", type(exc).__name__)
    finally:
        session.close()
