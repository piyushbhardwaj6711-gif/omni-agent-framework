"""WhatsApp Connector Service orchestrating Meta Cloud API, Embedded Signup, and AI Agent Execution."""

from __future__ import annotations

import logging
import os
import re
import secrets
import time
import uuid
from .restrictions import workspace_block, contact_block, dispatch_attempt, mark_unknown
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import delete, or_, select, update
from db.models import WhatsAppSignupState, InboundTurn, WhatsAppCustomer
from . import automation, media, setup
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from agent_builder.service import AgentNotFound, get_agent
from agents.execution_engine import execute_for_whatsapp, detect_human_handoff_request
from ai import whatsapp_voice as voice
from config.settings import settings
from db.base import open_session, utcnow
from db.models import AuthAuditLog, WhatsAppConnection, WhatsAppConversation, WhatsAppMessage, Workspace
from . import bridge, campaigns, deals, delivery, inbox, memory, reports, reviews, scheduler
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
    matches = db.query(WhatsAppConnection).filter_by(phone_number_id=phone_number_id).limit(2).all()
    if len(matches) > 1:
        logger.error("Ambiguous WhatsApp destination. Resolve duplicate connection before routing.")
        return None
    return matches[0] if matches else None


def _embedded_signup_available() -> bool:
    return bool(
        (settings.whatsapp_meta_app_id or "").strip()
        and (settings.whatsapp_app_secret or "").strip()
        and (settings.whatsapp_embedded_signup_config_id or "").strip()
    )


def _env_credentials_available() -> bool:
    return bool(
        (settings.whatsapp_access_token or "").strip()
        and (settings.whatsapp_phone_number_id or "").strip()
        and (settings.whatsapp_waba_id or "").strip()
    )


import hashlib as _hashlib


def _store_signup_nonce(nonce: str, workspace_id: str, user_id: Optional[str]) -> None:
    now = utcnow()
    with open_session() as db:
        setup.record(db, workspace_id, "in_progress" if _embedded_signup_available() or not _signature_required() else "incomplete",
                     attempt=_hashlib.sha256(nonce.encode()).hexdigest(), expires=now+timedelta(minutes=10))
        db.add(WhatsAppSignupState(id=_hashlib.sha256(nonce.encode()).hexdigest(),
            workspace_id=workspace_id, user_id=user_id or "", expires_at=now+timedelta(minutes=10)))
        db.commit()


def _consume_signup_nonce(db, nonce: str, workspace_id: str, user_id: Optional[str]) -> bool:
    consumed = db.execute(delete(WhatsAppSignupState).filter_by(
        id=_hashlib.sha256(nonce.encode()).hexdigest(), workspace_id=workspace_id, user_id=user_id or ""
    ).where(WhatsAppSignupState.expires_at > utcnow())).rowcount
    # Commit before exchanging the code. A failed exchange needs a new state.
    db.commit()
    return consumed == 1


def _signature_required():
    return settings.is_production or not (settings.allow_mock_whatsapp or settings.environment == "test")


def _bridge_phone_id(workspace_id: str) -> str:
    candidate = f"waweb_{workspace_id}"
    if len(candidate) <= 64:
        return candidate
    return f"waweb_{_hashlib.sha256(workspace_id.encode('utf-8')).hexdigest()[:32]}"


def _reconcile_live_bridge_status(
    db: Session,
    conn: Optional[WhatsAppConnection],
    workspace_id: str,
) -> Optional[str]:
    """Check the live WhatsApp bridge and return effective status override ('reconnecting' or None).

    - Syncs DB to 'connected' when live bridge confirms connected.
    - Syncs DB to 'disconnected' only when live bridge is reachable and explicitly reports disconnected/expired/error.
    - Preserves DB state cleanly when bridge is unreachable during automated tests.
    """
    if conn is None or conn.waba_id != "wa_web_bridge" or conn.status == "disconnected":
        return None
    try:
        snap = bridge.get_session_status(workspace_id)
    except Exception:
        if (
            not bridge._is_test_runtime()
            and settings.whatsapp_bridge_autostart
            and bridge.is_bridge_installed()
            and conn.status in ("connected", "pending")
        ):
            bridge.kick_bridge_autostart()
            return "reconnecting"
        return None

    live_status = str(snap.get("status") or "").lower()
    if live_status == "connected":
        if conn.status != "connected" or (
            snap.get("displayPhoneNumber") and snap.get("displayPhoneNumber") != conn.display_phone_number
        ):
            _sync_bridge_connection_state(db, workspace_id=workspace_id, bridge_snap=snap)
            db.refresh(conn)
        return "connected"
    if live_status in ("initializing", "connecting", "reconnecting"):
        return "reconnecting"
    if live_status in ("disconnected", "expired", "error"):
        if conn.status != "disconnected":
            _sync_bridge_connection_state(db, workspace_id=workspace_id, bridge_snap=snap)
            db.refresh(conn)
        return "disconnected"
    return None


def get_status(
    db: Session,
    workspace_id: str,
    request_base_url: str,
    *,
    include_verify_token: bool = True,
) -> WhatsAppStatusResponse:
    """Return status of the WhatsApp connector for the workspace."""
    conn = get_connection(db, workspace_id)
    # Reconcile DB row against live bridge state in BOTH directions so status is always honest.
    blocked_personal = bool(conn and settings.is_production and bridge.is_bridge_connection(conn))
    live_override = None if blocked_personal else _reconcile_live_bridge_status(db, conn, workspace_id)
    missing = bool(conn and conn.status != "disconnected" and not bridge.is_bridge_connection(conn)
                   and _signature_required() and not (conn.app_secret_encrypted or (settings.whatsapp_app_secret or "").strip()))
    lifecycle = setup.describe(db, workspace_id, conn, missing_secret=missing)
    if live_override == "reconnecting":
        lifecycle.update(setup_state="incomplete", live_connected=False)
    public_base = (getattr(settings, "public_base_url", "") or "").strip()
    effective_base = public_base if (public_base or settings.is_production) else request_base_url
    webhook_url = f"{effective_base.rstrip('/')}/api/connectors/whatsapp/webhook" if effective_base else "/api/connectors/whatsapp/webhook"
    es_available = _embedded_signup_available()
    env_available = _env_credentials_available()
    bridge_avail = (not settings.is_production and lifecycle["integration_mode"] != "synthetic"
                    and bridge.is_bridge_installed())
    meta_app_id = (settings.whatsapp_meta_app_id or "").strip() or None
    es_config_id = (settings.whatsapp_embedded_signup_config_id or "").strip() or None

    if live_override == "reconnecting" and conn is not None:
        return WhatsAppStatusResponse(**lifecycle,
            connected=False,
            status="reconnecting",
            waba_id=conn.waba_id,
            phone_number_id=conn.phone_number_id,
            display_phone_number=conn.display_phone_number,
            verified_name=conn.verified_name,
            webhook_url=webhook_url,
            agent_id=conn.agent_id,
            status_details="Reconnecting to your WhatsApp…",
            embedded_signup_available=es_available,
            env_credentials_available=env_available,
            bridge_available=bridge_avail,
            transport="wa_web_bridge",
            meta_app_id=meta_app_id,
            embedded_signup_config_id=es_config_id,
        )

    if conn is None or conn.status == "disconnected" or missing or blocked_personal:
        return WhatsAppStatusResponse(**lifecycle,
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

    return WhatsAppStatusResponse(**lifecycle,
        connected=(conn.status == "connected"),
        status=conn.status,
        waba_id=conn.waba_id,
        phone_number_id=conn.phone_number_id,
        display_phone_number=conn.display_phone_number,
        verified_name=conn.verified_name,
        verify_token=conn.verify_token if include_verify_token else None,
        webhook_url=webhook_url,
        agent_id=conn.agent_id,
        agent_name=agent_name,
        business_account_status=conn.business_account_status or "UNKNOWN",
        messaging_capability_status=conn.messaging_capability_status or "UNKNOWN",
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
    setup_id: Optional[str] = None,
) -> WhatsAppConnection:
    display_phone = meta_info.get("display_phone_number")
    verified_name = meta_info.get("verified_name")
    quality = str(meta_info.get("quality_rating") or "UNKNOWN").upper()
    code_status = str(meta_info.get("code_verification_status") or "UNKNOWN").upper()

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

    if not setup.record(db, workspace_id, "connected", expected=setup_id):
        db.rollback()
        raise WhatsAppConnectorError("Setup changed. Restart WhatsApp setup.", "invalid_oauth_state")
    encrypted_access_token = encrypt_secret(access_token)
    app_secret = (app_secret or "").strip() or (settings.whatsapp_app_secret or "").strip()
    encrypted_app_secret = encrypt_secret(app_secret) if app_secret else None
    resolved_verify_token = verify_token or secrets.token_urlsafe(32)
    now = utcnow()

    conn = get_connection(db, workspace_id)
    if conn is not None and conn.waba_id == "wa_web_bridge":
        try:
            bridge.disconnect_session(workspace_id)
        except Exception as exc:
            logger.warning("Bridge disconnect cleanup failed during Meta switch workspace=%s cause=%s", workspace_id, type(exc).__name__)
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
            messaging_capability_status=f"QUALITY ({quality})" if quality != "UNKNOWN" else "UNKNOWN",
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
        conn.app_secret_encrypted = encrypted_app_secret
        conn.status = "connected"
        conn.status_details = None
        conn.business_account_status = code_status
        conn.messaging_capability_status = f"QUALITY ({quality})" if quality != "UNKNOWN" else "UNKNOWN"
        conn.agent_id = agent_id
        conn.connected_at = now
        conn.updated_at = now

    conn.status_details = "Credentials accepted. Verify webhook delivery before relying on inbound messages."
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

    if _signature_required() and not ((payload.app_secret or "").strip() or (settings.whatsapp_app_secret or "").strip()):
        raise WhatsAppConnectorError("Configure a webhook signing secret first.", "missing_app_secret")
    setup_id = uuid.uuid4().hex
    setup.record(db, workspace_id, "in_progress", attempt=setup_id, expires=utcnow()+timedelta(minutes=10))
    db.commit()
    try:
        meta_info = whatsapp_client.verify_credentials(
            phone_number_id=payload.phone_number_id,
            access_token=payload.access_token,
        )
    except WhatsAppApiError as exc:
        setup.record(db, workspace_id, "failed", expected=setup_id)
        db.commit()
        raise WhatsAppConnectorError(
            f"Meta rejected credentials: {exc.message}", code="invalid_credentials"
        ) from exc
    except Exception as exc:
        setup.record(db, workspace_id, "failed", expected=setup_id)
        db.commit()
        raise WhatsAppConnectorError(
            "Failed to verify credentials with Meta. Retry setup.", code="meta_network_error"
        ) from exc

    conn = _save_verified_connection(
        db,
        workspace_id=workspace_id,
        waba_id=payload.waba_id,
        phone_number_id=payload.phone_number_id,
        access_token=payload.access_token,
        verify_token=payload.verify_token,
        app_secret=payload.app_secret,
        setup_id=setup_id,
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
    *,
    workspace_id: Optional[str] = None,
    user_id: Optional[str] = None,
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
    if workspace_id:
        _store_signup_nonce(nonce, workspace_id, user_id)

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
    if not _consume_signup_nonce(db, payload.state_nonce, workspace_id, user_id):
        raise WhatsAppConnectorError(
            "Invalid or expired Embedded Signup state token. Restart the signup flow.",
            code="invalid_oauth_state",
        )

    attempt = _hashlib.sha256(payload.state_nonce.encode()).hexdigest()
    try:
        return _exchange_signup(db, workspace_id, payload, user_id, attempt)
    except Exception as error:
        db.rollback()
        setup.record(db, workspace_id, "failed", expected=attempt)
        db.commit()
        if isinstance(error, WhatsAppConnectorError):
            raise
        raise WhatsAppConnectorError("Setup failed. Restart WhatsApp setup.", "signup_failed") from error


def _exchange_signup(db, workspace_id, payload, user_id, attempt):
    app_id = (settings.whatsapp_meta_app_id or "").strip()
    app_secret = (settings.whatsapp_app_secret or "").strip()

    is_test_code = (
        bool(getattr(settings, "allow_mock_whatsapp", False))
        or (settings.environment or "").strip().lower() == "test"
    ) and payload.code.startswith("test_code_")
    if not is_test_code and (not app_id or not app_secret):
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
        setup_id=attempt,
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
) -> dict[str, Any]:
    """Disconnect WhatsApp integration for the workspace and wipe stored secrets."""
    conn = get_connection(db, workspace_id)
    setup.record(db, workspace_id, "disconnected")
    if not conn:
        db.commit()
        return {"disconnected": False, "bridge_cleanup_ok": True}
    bridge_cleanup_ok = True
    if bridge.is_bridge_connection(conn):
        try:
            bridge.disconnect_session(workspace_id)
        except Exception as exc:
            bridge_cleanup_ok = False
            logger.warning("Bridge disconnect cleanup failed workspace=%s cause=%s", workspace_id, type(exc).__name__)
    else:
        # Best-effort unsubscribe Meta webhook app before clearing credentials
        try:
            if conn.access_token_encrypted and conn.waba_id:
                tok = decrypt_secret(conn.access_token_encrypted)
                whatsapp_client.unsubscribe_app_from_waba(waba_id=conn.waba_id, access_token=tok)
        except Exception:
            pass
    conn.status = "disconnected"
    conn.status_details = (
        "Disconnected by user."
        if bridge_cleanup_ok
        else "Disconnected in workspace, but local bridge cleanup failed — retry unlink on the device."
    )
    conn.access_token_encrypted = ""
    conn.app_secret_encrypted = None
    conn.verify_token = secrets.token_urlsafe(32)
    conn.updated_at = utcnow()
    db.commit()

    _record_audit(
        db,
        workspace_id=workspace_id,
        user_id=user_id,
        event="whatsapp_disconnected",
        detail={"connection_id": conn.id, "bridge_cleanup_ok": bridge_cleanup_ok},
    )
    return {"disconnected": True, "bridge_cleanup_ok": bridge_cleanup_ok}


def _sync_bridge_connection_state(
    db: Session,
    *,
    workspace_id: str,
    bridge_snap: dict[str, Any],
    agent_id: Optional[str] = None,
    user_id: Optional[str] = None,
    allow_replace_meta: bool = False,
) -> bool:
    """Persist WhatsAppConnection for Personal WhatsApp bridge without clobbering active Meta Cloud connections."""
    is_open = bridge_snap.get("status") == "connected"
    display_phone = bridge_snap.get("displayPhoneNumber")
    verified_name = bridge_snap.get("name") or "Personal WhatsApp (Linked Device)"
    phone_id = _bridge_phone_id(workspace_id)
    now = utcnow()

    conn = get_connection(db, workspace_id)
    # A remote status call can outlive a disconnect or an account change.
    if conn is not None:
        db.refresh(conn)
    if conn is not None and conn.waba_id != "wa_web_bridge" and (
        not allow_replace_meta or conn.status != "disconnected"
    ):
        logger.warning("Refused bridge status-sync overwrite of Meta connection workspace=%s", workspace_id)
        return False
    if not allow_replace_meta and (conn is None or conn.status == "disconnected"):
        # Stale bridge responses cannot relink an explicitly unlinked workspace.
        return False
    if not is_open:
        disconnected = bridge_snap.get("status") in {"disconnected", "expired", "error"}
        if allow_replace_meta and not disconnected and (conn is None or conn.status == "disconnected"):
            # Persist pairing intent before the QR poll. A passive poll must
            # never switch a Meta account to the personal bridge.
            if conn is None:
                conn = WhatsAppConnection(id=f"wconn-{uuid.uuid4().hex[:12]}", workspace_id=workspace_id)
                db.add(conn)
            conn.waba_id = "wa_web_bridge"
            conn.phone_number_id = phone_id
            conn.access_token_encrypted = ""
            conn.app_secret_encrypted = None
            conn.verify_token = secrets.token_urlsafe(24)
            conn.display_phone_number = None
            conn.verified_name = None
            conn.agent_id = agent_id
            conn.connected_at = None
            conn.status_details = None
            conn.business_account_status = "WA_WEB_BRIDGE"
        if conn is not None and conn.waba_id == "wa_web_bridge":
            conn.status = "disconnected" if disconnected else "pending"
            conn.messaging_capability_status = "DISCONNECTED" if disconnected else "PAIRING"
            if agent_id is not None:
                conn.agent_id = agent_id
            conn.updated_at = now
            db.commit()
        return True

    if conn is None:
        conn = WhatsAppConnection(
            id=f"wconn-{uuid.uuid4().hex[:12]}",
            workspace_id=workspace_id,
            waba_id="wa_web_bridge",
            phone_number_id=phone_id,
            display_phone_number=display_phone,
            verified_name=verified_name,
            access_token_encrypted=encrypt_secret("wa_web_bridge_local_session"),
            verify_token=secrets.token_urlsafe(24),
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
        conn.access_token_encrypted = encrypt_secret("wa_web_bridge_local_session")
        conn.app_secret_encrypted = None
        conn.verify_token = secrets.token_urlsafe(24)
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
    return True


def start_bridge_connection(
    db: Session,
    workspace_id: str,
    payload: WhatsAppBridgeStartRequest,
    *,
    user_id: Optional[str] = None,
) -> WhatsAppBridgeStatusResponse:
    """Personal pairing is only supported on a non-production demo."""
    if settings.is_production:
        raise WhatsAppConnectorError("Personal WhatsApp is demo-only. Connect Meta Cloud API.", "demo_only")
    workspace = db.get(Workspace, workspace_id)
    if not workspace:
        raise WhatsAppConnectorError("Workspace not found.", code="workspace_not_found")

    existing = get_connection(db, workspace_id)
    if existing and existing.waba_id != "wa_web_bridge" and existing.status != "disconnected":
        raise WhatsAppConnectorError("Disconnect the active Meta account before linking a personal number.",
                                     code="active_meta_connection")
    if payload.agent_id:
        try:
            get_agent(db, workspace_id=workspace_id, agent_id=payload.agent_id)
        except AgentNotFound as exc:
            raise WhatsAppConnectorError("Agent not found in this workspace.", code="agent_not_found") from exc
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

    applied = _sync_bridge_connection_state(
        db,
        workspace_id=workspace_id,
        bridge_snap=snap,
        agent_id=payload.agent_id,
        user_id=user_id,
        allow_replace_meta=True,
    )
    if not applied:
        raise WhatsAppConnectorError("The account changed during pairing. Review the connected sender.",
                                     code="connection_changed")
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
    include_pairing_secrets: bool = True,
    sync_db: bool = True,
) -> WhatsAppBridgeStatusResponse:
    """Poll live WhatsApp Web bridge pairing status and optionally sync DB."""
    try:
        snap = bridge.get_session_status(workspace_id)
    except bridge.WhatsAppBridgeError as exc:
        raise WhatsAppConnectorError(str(exc), code="bridge_unavailable") from exc

    st = str(snap.get("status") or "disconnected")
    if sync_db and st in ("connected", "disconnected", "expired"):
        applied = _sync_bridge_connection_state(
            db,
            workspace_id=workspace_id,
            bridge_snap=snap,
            user_id=user_id,
        )
        if not applied:
            st = "disconnected"

    return WhatsAppBridgeStatusResponse(
        workspace_id=workspace_id,
        status=st,
        pairing_code=snap.get("pairingCode") if include_pairing_secrets else None,
        qr_data_url=snap.get("qrDataUrl") if include_pairing_secrets else None,
        display_phone_number=snap.get("displayPhoneNumber"),
        name=snap.get("name"),
        last_error=snap.get("lastError"),
        connected=(st == "connected"),
    )


def handle_bridge_inbound(
    db: Session,
    payload: WhatsAppBridgeInboundRequest,
) -> dict[str, Any]:
    """Process an inbound personal-WhatsApp message forwarded by the local Baileys bridge."""
    conn = get_connection(db, payload.workspaceId)
    if not conn or conn.waba_id != "wa_web_bridge":
        return {"status": "ignored", "processed": 0}

    if conn.status != "connected":
        return {"status": "ignored", "processed": 0}

    if payload.fromMe:
        return automation.phone_takeover(db,conn,payload)
    processed = _process_verified_inbound_message(
        db,
        conn,
        message_id=payload.messageId,
        from_phone=payload.fromPhone,
        contact_name=payload.contactName,
        body=payload.text,
        raw_extra={"transport": "wa_web_bridge", "type":payload.mediaType or "text", "inline":payload.inline,"remote_jid": payload.remoteJid, "timestamp": payload.timestamp, "context": {"id": payload.quotedId}},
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


def _check_contact(db, customer, conn, conv, body, *, manual=False):
    try:
        reviews.check_direct_send(db, conn, customer, conv, body, manual=manual)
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
        with dispatch_attempt(db, customer, None):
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
    _check_contact(db, customer, conn, conv, message_text, manual=True)

    try:
        with dispatch_attempt(db, customer, None):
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
    conv.operator_message_id = None
    _save_accepted(db, conv, out_msg)
    try:
        reports.refresh_customer_report(db, workspace_id, customer.id, use_llm=False)
    except Exception:
        db.rollback()
        logger.exception("Report refresh failed after accepted message %s", msg_id)

    return inbox._msg_to_dict(out_msg)


def send_brochure(db,wid,cid,user_id,pdf,filename):
    thread=db.scalar(select(WhatsAppConversation).filter_by(id=cid,workspace_id=wid))
    if not thread:
        raise WhatsAppConnectorError("Conversation not found.",code="conversation_not_found")
    conn=get_connection(db,wid)
    cust=db.scalar(select(inbox.WhatsAppCustomer).filter_by(id=thread.customer_id,workspace_id=wid))
    if not conn or not cust or thread.connection_id != conn.id or bridge.is_bridge_connection(conn):
        raise WhatsAppConnectorError("Connect Meta Cloud API first.",code="not_connected")
    _check_contact(db,cust,conn,thread,filename,manual=True)
    from .reminders import free_text_allowed
    if not free_text_allowed(db,conn,thread,utcnow()):
        raise WhatsAppConnectorError("A recent customer message is required for a PDF.",code="reply_window")
    try:
        with dispatch_attempt(db, cust, None):
            result=whatsapp_client.send_document(phone_number_id=conn.phone_number_id,access_token=bridge._token(conn),
                to_phone=cust.phone,pdf=pdf,filename=filename)
            msg_id=accepted_id(result)
    except Exception as exc:
        logger.warning("PDF delivery unconfirmed workspace=%s cause=%s",wid,type(exc).__name__)
        raise WhatsAppConnectorError("Check WhatsApp before retrying this PDF.",code="delivery_failed") from None
    msg=WhatsAppMessage(id=msg_id,workspace_id=wid,conversation_id=cid,connection_id=conn.id,
        direction="outbound",from_phone=conn.display_phone_number or conn.phone_number_id,to_phone=cust.phone,
        message_type="document",body=filename,status="sent",created_at=utcnow(),
        extra_data={"sender_type":"human","user_id":user_id})
    thread.handler_type,thread.status="human","human_handling"
    thread.operator_message_id=None
    _save_accepted(db,thread,msg)
    return {"id":msg_id,"status":"sent"}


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
    _check_contact(db, customer, conn, conv, template_name, manual=True)

    if bridge.is_bridge_connection(conn):
        raise WhatsAppConnectorError("Use a text message for a linked device. Templates require Meta.", "template_unavailable")
    try:
        with dispatch_attempt(db, customer, None):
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
    conv.operator_message_id = None
    _save_accepted(db, conv, out_msg)
    try:
        reports.refresh_customer_report(db, workspace_id, customer.id, use_llm=False)
    except Exception:
        db.rollback()
        logger.exception("Report refresh failed after accepted message %s", msg_id)

    return inbox._msg_to_dict(out_msg)


def _is_replay_timestamp(ts_str: str, max_age_seconds: int = 900) -> bool:
    """Reject missing, malformed, or stale (> 15 min) webhook timestamps outside explicit test/mock mode."""
    allow_mock = not settings.is_production and (
        bool(getattr(settings, "allow_mock_whatsapp", False))
        or (settings.environment or "").strip().lower() == "test"
    )
    if not re.fullmatch(r"[1-9][0-9]{0,10}", ts_str or ""):
        return not allow_mock
    ts = int(ts_str)
    if allow_mock and not settings.is_production:
        return False
    return abs(time.time() - ts) > max_age_seconds


def authenticate_webhook(raw, payload, signature):
    """Verify every destination before acknowledging or scheduling any work."""
    from db.base import open_session
    if not signature or not isinstance(payload, dict):
        return False
    try:
        phones = {change["value"]["metadata"]["phone_number_id"]
                  for entry in payload["entry"] for change in entry["changes"]}
        if not phones or payload.get("object") != "whatsapp_business_account":
            return False
        with open_session() as db:
            for phone in phones:
                conn = get_connection_by_phone_id(db, phone)
                if not conn or bridge.is_bridge_connection(conn):
                    return False
                secret = (decrypt_secret(conn.app_secret_encrypted) if conn.app_secret_encrypted
                          else settings.whatsapp_app_secret.strip())
                if not verify_meta_signature(raw, signature, secret):
                    return False
        return True
    except (KeyError, ValueError, TypeError, AttributeError):
        return False


def handle_inbound_webhook(
    db: Session,
    raw_body: bytes,
    payload: dict[str, Any],
    signature_header: Optional[str] = None,
    *,
    deferred: Optional[list] = None,
) -> dict[str, Any]:
    """Process incoming Meta webhook events: verify, deduplicate, persist, run AI, reply."""
    inbound_msgs, status_updates = parse_webhook_payload(payload)
    allow_mock = not settings.is_production and (
        bool(getattr(settings, "allow_mock_whatsapp", False))
        or (settings.environment or "").strip().lower() == "test"
    )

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
        elif not allow_mock:
            logger.error("Configure the WhatsApp app secret to authenticate receipts for %s", conn.id)
            continue
        delivery.receive(db, conn, st.message_id, st.status, st.error_code, st.error_message)

    # 2. Process Inbound Customer Messages
    processed = 0
    ordered=sorted(inbound_msgs, key=lambda m: not voice.is_opt_out(m.body))
    unique={ (m.phone_number_id,m.message_id):m for m in reversed(ordered) }
    ordered=[m for m in ordered if unique[(m.phone_number_id,m.message_id)] is m]
    # Only committed, unfinished turns may enter the worker.
    pending_turns = {}
    for msg in ordered:
        conn = get_connection_by_phone_id(db, msg.phone_number_id)
        if not conn or bridge.is_bridge_connection(conn) or conn.status != "connected":
            logger.warning(
                "Received WhatsApp webhook for unregistered phone_number_id: %s",
                msg.phone_number_id,
            )
            continue

        app_secret = (decrypt_secret(conn.app_secret_encrypted) if conn.app_secret_encrypted
                      else (settings.whatsapp_app_secret or "").strip())
        if not app_secret and not allow_mock:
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
            # Only a verified, well-formed past withdrawal bypasses freshness.
            # It still goes through the workspace-scoped unique message ledger.
            if not (app_secret and re.fullmatch(r"[1-9][0-9]{0,10}", msg.timestamp)
                    and int(msg.timestamp) < time.time() and voice.is_opt_out(msg.body)):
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
            pending_turns=pending_turns,
        )

    for key in pending_turns.values():
        if deferred is not None:
            deferred.append(key)
        elif not _run_saved_turn(db, *key):
            processed -= 1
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
    pending_turns: Optional[dict] = None,
) -> int:
    """Persist an inbound WhatsApp message, execute PONDO AI / Deal engine, and send reply."""
    wid, external_id = conn.workspace_id, message_id
    if not message_id or len(message_id)>128:
        return 0
    try:
        from_phone = stored_phone(from_phone)[1:]
    except ValueError:
        logger.warning("Invalid inbound WhatsApp number connection=%s message=%s", conn.id, message_id)
        return 0
    seen = select(InboundTurn).filter_by(workspace_id=wid,wa_message_id=external_id)
    prior = db.scalar(seen.execution_options(populate_existing=True))
    if prior:
        if not prior.pending:
            return 0
        saved = db.get(WhatsAppMessage, prior.message_id)
        if (not saved or saved.workspace_id != wid or saved.connection_id != conn.id
                or saved.from_phone != from_phone or saved.body != body):
            return 0
        key = (wid, saved.id)
        if pending_turns is None:
            return _run_saved_turn(db, *key)
        pending_turns.setdefault((wid, prior.conversation_id), key)
        return 1
    # Old installations used the provider ID as the global primary key.
    if db.scalar(select(WhatsAppMessage.id).filter_by(workspace_id=wid,id=message_id)):
        return 0
    if db.get(WhatsAppMessage,message_id):
        message_id="in-"+uuid.uuid5(uuid.NAMESPACE_URL,wid+"/"+external_id).hex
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
        agent_id=conn.agent_id, reopen=False,
    )

    inbound_record = WhatsAppMessage(
        id=message_id,
        workspace_id=conn.workspace_id,
        connection_id=conn.id,
        conversation_id=conv.id,
        direction="inbound",
        from_phone=from_phone,
        to_phone=conn.display_phone_number or conn.phone_number_id,
        message_type=(raw_extra or {}).get("type","text"),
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
    if db.scalar(seen) or db.scalar(select(WhatsAppMessage.id).filter_by(workspace_id=wid,id=message_id)):
        db.rollback()
        return 0
    db.refresh(conv)
    inbound_record.created_at=utcnow()
    customer.first_inbound_at=customer.first_inbound_at or utcnow()
    stopped = reviews.on_inbound(db, conn, customer, inbound_record)
    db.add(InboundTurn(id=uuid.uuid4().hex,workspace_id=wid,conversation_id=conv.id,
        wa_message_id=external_id,message_id=message_id,pending=not stopped))
    # Commit the hold with the inbound message under the same contact lock,
    # before any model, deal, scheduled send or acknowledgement can run.
    explicit = not stopped and detect_human_handoff_request(body)
    # Only the transition from autonomous control can issue a single acknowledgement.
    acknowledge = explicit and conv.handler_type not in ("human", "paused", "kill_switch") and conv.status not in (
        "closed", "paused", "human_handling") and not conv.operator_message_id and not conn.automation_paused
    inbound_record.extra_data = {**inbound_record.extra_data, "_handoff_ack": acknowledge}
    if stopped:
        conv.operator_message_id = None
        conv.status, conv.handler_type = "paused", "human"
        db.execute(update(InboundTurn).filter_by(workspace_id=wid, conversation_id=conv.id,
            pending=True).values(pending=False, lease_token=None, lease_until=None))
    elif explicit:
        conv.handler_type, conv.status = "human", "human_handling"
    elif campaigns.requires_operator(body):
        campaigns.hold(conv, inbound_record)
    delivery.record_reply(db, conn, conv, (extra.get("context") or {}).get("id"), timestamp, message_id)
    db.add(inbound_record)
    try:
        inbox.update_conversation_on_message(db, conv, inbound_record)
    except IntegrityError:
        db.rollback()
        if db.get(WhatsAppMessage, message_id) is not None:
            return 0
        raise
    if stopped:
        if pending_turns is not None:
            pending_turns.pop((wid, conv.id), None)
        inbox.log_agent_execution(db, workspace_id=wid, conversation_id=conv.id,
            agent_id=conv.agent_id, trigger_message_id=message_id, intent="CUSTOMER_DEESCALATED",
            output_data={"opt_out": True})
        return 1
    if pending_turns is not None:
        pending_turns[(wid, conv.id)] = (wid, message_id)
        return 1
    return _run_saved_turn(db, wid, message_id)


def _run_saved_turn(db, wid, message_id, *, debounce=True):
    token = uuid.uuid4().hex
    try:
        msg = db.scalar(select(WhatsAppMessage).filter_by(workspace_id=wid, id=message_id,
            direction="inbound").execution_options(populate_existing=True))
        if not msg:
            return 0
        conv = db.scalar(select(WhatsAppConversation).filter_by(workspace_id=wid,
            id=msg.conversation_id).execution_options(populate_existing=True))
        conn = db.scalar(select(WhatsAppConnection).filter_by(workspace_id=wid,
            id=msg.connection_id).execution_options(populate_existing=True))
        customer = db.get(WhatsAppCustomer, conv.customer_id) if conv else None
        if (not conn or not customer or customer.workspace_id != wid or conv.connection_id != conn.id
                or stored_phone(customer.phone) != stored_phone(msg.from_phone)):
            return 0
        bubbles = automation.claim(db, customer, conv, msg, token,
            debounce=debounce and not conn.automation_paused and conv.handler_type != "human")
        if not bubbles:
            return 1
        result = _complete_verified_turn(db, conn, customer, conv, msg, bubbles, token)
        automation.finish(db, wid, token)
        db.commit()
        return result
    except Exception:
        automation.release(db, wid, token)
        logger.error("WhatsApp inbound processing failed workspace=%s message=%s", wid, message_id)
        return 0


def _complete_verified_turn(db, conn, customer, conv, inbound_record, bubbles, token):
    wid, message_id = conn.workspace_id, inbound_record.id
    from_phone = inbound_record.from_phone
    body="\n".join(m.body for m in bubbles)
    if contact_block(db, customer):
        return 1
    history, long_term = memory.load(db, customer, conv, inbound_record)
    if len(bubbles)>1:
        history=history[:max(0,len(history)-len(bubbles)+1)]
    reviews.lock_contact(db,customer)
    if contact_block(db, customer) or reviews.latest(db, conv, "inbound").id != message_id:
        db.rollback()
        return 1
    tier=automation.sync_lead(db,customer,body,long_term["facts"])
    db.commit()
    db.refresh(conn)
    db.refresh(conv)
    acknowledgement = bool(inbound_record.extra_data.get("_handoff_ack")) and detect_human_handoff_request(inbound_record.body)
    def taken_over():
        if acknowledgement:
            return (conv.handler_type != "human" or conv.status != "human_handling"
                    or conv.handled_by_user_id or conv.operator_message_id)
        return inbox.is_human_handled(db, conv.id, wid)

    if conv.operator_message_id==message_id and automation.finish(db, wid, token):
        automation.log_turn(db,conv,inbound_record,"OPERATOR_DECISION",len(bubbles),0)
        db.commit()
        automation.alert(db,conn,customer,"Review requested terms",body)

    from core.kill_switch import is_kill_switch_active

    if conn.status != "connected" or workspace_block(db, conn.workspace_id, conn) or taken_over():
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
    long_term["first_notice"] = settings.is_production and not customer.notice_at
    started=time.monotonic()
    media_parts = [] if acknowledgement else media.load(conn,bubbles)
    db.refresh(conv)
    db.refresh(customer)
    db.refresh(conn)
    if (not db.scalar(select(InboundTurn.id).filter_by(workspace_id=wid, message_id=message_id,
            pending=True, lease_token=token).where(InboundTurn.lease_until > utcnow()))
            or taken_over() or contact_block(db,customer) or conn.status != "connected"
            or workspace_block(db, wid, conn) or reviews.latest(db,conv,"inbound").id != message_id):
        return 1
    if acknowledgement:
        body = inbound_record.body
    elif detect_human_handoff_request(body):
        return 1
    outcome = execute_for_whatsapp(
        db,
        workspace_id=conn.workspace_id,
        conversation_id=conv.id,
        customer_message=body,
        customer_profile={
            "name": customer.name or f"WhatsApp {from_phone[-4:]}",
            "phone": f"+{from_phone.lstrip('+')}",
            "active_task": conv.subject or "",
            "media":media_parts,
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

    reviews.lock_contact(db,customer)
    db.refresh(conv)
    db.refresh(conn)
    latest_turn=reviews.latest(db,conv,"inbound")
    if (not latest_turn or latest_turn.id!=message_id or workspace_block(db, wid, conn) or
            taken_over() or contact_block(db,customer)
            or (acknowledgement and outcome.engine_source != "handoff_detector")):
        db.rollback()
        return 1
    if not automation.finish(db, wid, token):
        db.rollback()
        return 1
    automation.log_turn(db,conv,inbound_record,outcome.intent,len(bubbles),
        int((time.monotonic()-started)*1000),outcome.tool_output,outcome.engine_source)
    if outcome.intent == "OPT_OUT":
        # Never synthesize a customer STOP event from a model classification.
        campaigns.hold(conv, inbound_record)
        db.commit()
        return 1
    if outcome.tool_output.get("stated"):
        tier=automation.sync_lead(db,customer,body,long_term["facts"],outcome.tool_output["stated"])
    if outcome.engine_source=="gemini" and tier.upper()=="HOT":
        outcome.escalate_to_human=True
        outcome.escalation_reason="Qualified lead. Offer a visit or next step."
    if (outcome.escalate_to_human and not outcome.reply_text) or outcome.intent == "OPERATOR_DECISION" or (
            long_term.get("from_sheet") and (
                outcome.escalate_to_human or campaigns.holding_reply(outcome.reply_text))):
        reviews.lock_contact(db, customer)
        db.refresh(conv)
        current = reviews.latest(db, conv, "inbound")
        if current and current.id == message_id and not contact_block(db, customer):
            campaigns.hold(conv, inbound_record)
            db.commit()
            automation.alert(db,conn,customer,outcome.escalation_reason or "Customer needs your input",body)
        else:
            db.rollback()
        return 1

    if outcome.engine_source == "gemini":
        from ai import grounding
        from agents.chat_activity import unsupported_claim
        active_floor = None
        if active_deal and active_deal.status != "agreed":
            active_floor = active_deal.floor_price
        elif (conv.subject or "").startswith("TASK:"):
            from ai.price_parser import extract_floor_and_asking
            _ask, _fl = extract_floor_and_asking(conv.subject[5:])
            if _fl:
                active_floor = _fl
            else:
                m_fl = re.search(
                    r"(?:floor|minimum|min|lowest|bottom|फ्लोर|न्यूनतम|सबसे\s*कम)\s*(?:price|कीमत|मूल्य)?\s*(?:is|at|of|:|=|है)?\s*₹?\s*(\d[\d,]*(?:\.\d+)?)\s*(crores?|cr|करोड़|करोड|lakhs?|lacs?|l|लाख|k|thousand|हज़ार|हजार)?",
                    conv.subject[5:],
                    re.I,
                )
                if m_fl:
                    active_floor = deals.extract_offer_amount(f"{m_fl.group(1)} {m_fl.group(2) or ''}".strip(), asking_price=10_000_000)
        ok, reason = grounding.validate_ai_reply(
            outcome.reply_text or "",
            customer_message=body,
            verified_context=outcome.tool_output.get("verified_context",""),
            tool_output=outcome.tool_output,
            allow_booking=False,
            allow_schedule=False,
            allow_handoff=bool(outcome.escalate_to_human),
            floor_price=active_floor,
        )
        tone = voice.style(body, history, long_term.get("import_context", {}).get("language"))
        if (outcome.checked_reply != outcome.reply_text or not ok
                or (not outcome.escalate_to_human and unsupported_claim(outcome.reply_text))):
            outcome.reply_text = grounding.safe_abstention(tone, reason)
        elif (long_term.get("from_sheet") and not active_deal and not outcome.tool_output.get("verified_context")
              and not outcome.tool_output.get("recalled_budget_lakhs")
              and voice.unverified_sales_claim(outcome.reply_text or "")):
            # Verified RAG, deterministic calculators and approved negotiation
            # use dedicated response paths. An LLM draft cannot set terms.
            outcome.reply_text = voice.localized(tone,
                "I can’t verify those details yet. Which part would you like the team to check?",
                "Abhi ye details confirm nahi hain. Aap kya verify karwana chahenge?",
                "अभी इन बातों की पुष्टि नहीं हुई है। आप किस बात की जाँच करवाना चाहेंगे?")
    if voice.FALSE_IDENTITY.search(outcome.reply_text or ""):
        outcome.reply_text = voice.identity(voice.style(body, history))
    # Commit the dispatch fence with the execution record before external effects.
    # If the process dies afterwards, leave an inspectable, non-retryable attempt.
    attempt = update(InboundTurn).filter_by(workspace_id=wid, message_id=message_id)
    db.execute(attempt.values(dispatch_state="dispatching", lease_until=utcnow()+timedelta(minutes=10)))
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
        reviews.lock_contact(db,customer)
        db.refresh(conv)
        if taken_over() or reviews.latest(db,conv,"inbound").id != message_id:
            db.rollback()
            return 1
        conv.handler_type = "human"
        conv.status = "paused" if outcome.intent == "CUSTOMER_DEESCALATED" else "human_handling"
        conv.updated_at = utcnow()
        db.commit()
        handoff_at=conv.updated_at
        automation.alert(db,conn,customer,outcome.escalation_reason or "Team requested",body)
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
            sr_parsed = scheduler.customer_reminder(body)
            reviews.lock_contact(db, customer)
            db.refresh(conn)
            db.refresh(conv)
            latest = reviews.latest(db, conv, "inbound")
            if (sr_parsed and latest and latest.id == message_id and not contact_block(db, customer)
                    and conn.status == "connected" and not conn.automation_paused
                    and not workspace_block(db, conn.workspace_id, conn) and not inbox.is_human_handled(db, conv.id, conn.workspace_id)):
                scheduler.create_scheduled_task(
                    db,
                    workspace_id=conn.workspace_id,
                    customer_phone=customer.phone,
                    customer_name=customer.name or "",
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
            db.rollback()
            logger.debug("AI self-reminder scheduling skipped: %s", exc)

    # A slow model may finish after another inbound turn or a STOP.
    reviews.lock_contact(db, customer)
    db.refresh(conn)
    db.refresh(conv)
    current = reviews.latest(db, conv, "inbound")
    if (not db.scalar(select(InboundTurn.id).filter_by(workspace_id=wid, message_id=message_id,
            dispatch_state="dispatching")) or (outcome.escalate_to_human and (conv.handled_by_user_id or conv.updated_at!=handoff_at))
            or conv.operator_message_id or not current or current.id != message_id or contact_block(db, customer)
            or conn.status != "connected" or workspace_block(db, conn.workspace_id, conn)
            or (not outcome.escalate_to_human and inbox.is_human_handled(db, conv.id, conn.workspace_id))):
        db.execute(attempt.filter_by(dispatch_state="dispatching").values(dispatch_state="cancelled"))
        db.commit()
        return 1
    notice = settings.is_production and not customer.notice_at and not outcome.escalate_to_human
    if notice:
        language=voice.style(body,history)
        disclosure=voice.localized(language,"I’m an AI assistant. We store this chat to handle your enquiry. Reply STOP to opt out.",
            "Main AI assistant hoon. Aapki enquiry ke liye chat save hoti hai. Messages rokne ke liye STOP likhein.",
            "मैं एआई सहायक हूँ। आपकी पूछताछ के लिए यह चैट सहेजी जाती है। संदेश रोकने के लिए STOP लिखें।")
        outcome.reply_text=disclosure+"\n"+outcome.reply_text
    if len(outcome.reply_text.split()) > 45:
        # Never clip a price qualifier, exclusion or opt-out instruction.
        db.execute(attempt.values(dispatch_state="held"))
        campaigns.hold(conv, inbound_record)
        db.commit()
        automation.alert(db, conn, customer, "Reply needs shortening before sending", body)
        return 1
    try:
        send_res = bridge.dispatch_whatsapp_text(
            conn,
            to_phone=from_phone,
            message=outcome.reply_text,
        )
        out_msg_id = accepted_id(send_res)
        if notice:
            customer.notice_at=utcnow()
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
                "knowledge_reference": (outcome.tool_output or {}).get("reference")
                if outcome.engine_source == "knowledge" else None,
            },
            created_at=utcnow(),
        )
        db.add(outbound_record)
        db.execute(attempt.values(dispatch_state="sent"))
        inbox.update_conversation_on_message(db, conv, outbound_record)
    except Exception as exc:
        if not db.is_active:
            db.rollback()
            reviews.lock_contact(db, customer)
        logger.error("WhatsApp reply failed connection=%s cause=%s", conn.id, type(exc).__name__)
        if isinstance(exc, WhatsAppApiError) and (exc.code == 190 or exc.status == 401):
            conn.status = "expired_auth"
            conn.status_details = "Meta access expired. Reconnect WhatsApp."
        ambiguous = not isinstance(exc, WhatsAppApiError) or (exc.status or exc.code) in (0, 408) or 500 <= (exc.status or exc.code) < 600
        state = "UNKNOWN" if ambiguous else "REJECTED"
        if ambiguous:
            mark_unknown(customer, message_id, type(exc).__name__)
        db.execute(attempt.values(dispatch_state="uncertain" if ambiguous else "failed"))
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
            error_message="Delivery unconfirmed. Check WhatsApp before sending anything again." if ambiguous else actionable_error(exc),
            extra_data={"sender_type": "ai", "agent_name": outcome.agent_name,
                        "delivery_state": state, "trigger": message_id, "cause": type(exc).__name__},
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


def persist_webhook(raw, payload, signature):
    """Persist before HTTP acknowledgement, including all consent decisions."""
    deferred = []
    with open_session() as db:
        handle_inbound_webhook(db, raw, payload, signature, deferred=deferred)
    return deferred


def process_webhook_background(keys):
    for wid, mid in keys:
        with open_session() as db:
            _run_saved_turn(db, wid, mid)


def recover_pending(db, limit=10):
    """Resume abandoned work even if Meta has already received a 200."""
    now = utcnow()
    rows = db.execute(select(InboundTurn.workspace_id, InboundTurn.message_id).where(
        InboundTurn.pending.is_(True),
        InboundTurn.created_at < now - timedelta(seconds=45),
        or_(InboundTurn.lease_until.is_(None), InboundTurn.lease_until <= now)
    ).order_by(InboundTurn.created_at.desc()).limit(limit)).all()
    for wid, mid in rows:
        _run_saved_turn(db, wid, mid, debounce=False)
