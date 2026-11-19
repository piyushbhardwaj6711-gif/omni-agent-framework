"""WhatsApp Connector Service orchestrating Meta Cloud API and AI Agent tasks."""

from __future__ import annotations

import logging
import secrets
import uuid
from typing import Any, Optional
from sqlalchemy.orm import Session

from agent_builder.service import get_agent, AgentNotFound
from application.conversation_service import conversation_service
from config.settings import settings
from core.types import ConversationId, TenantId
from db.base import utcnow
from db.models import WhatsAppConnection, WhatsAppMessage, Workspace
from .client import WhatsAppApiError, whatsapp_client
from .crypto import decrypt_secret, encrypt_secret
from .schemas import (
    WhatsAppConnectRequest,
    WhatsAppStatusResponse,
    WhatsAppTestMessageResponse,
)
from .webhook import InboundTextMessage, MessageStatusUpdate, parse_webhook_payload, verify_meta_signature

logger = logging.getLogger(__name__)


class WhatsAppConnectorError(Exception):
    def __init__(self, message: str, code: str = "whatsapp_error") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


def get_connection(db: Session, workspace_id: str) -> Optional[WhatsAppConnection]:
    """Retrieve WhatsApp connection for a workspace."""
    return db.query(WhatsAppConnection).filter_by(workspace_id=workspace_id).first()


def get_connection_by_phone_id(
    db: Session, phone_number_id: str
) -> Optional[WhatsAppConnection]:
    """Lookup connection by Meta phone number ID for inbound webhook routing."""
    return db.query(WhatsAppConnection).filter_by(phone_number_id=phone_number_id).first()


def get_status(
    db: Session, workspace_id: str, request_base_url: str
) -> WhatsAppStatusResponse:
    """Return status of the WhatsApp connector for the workspace."""
    conn = get_connection(db, workspace_id)
    webhook_url = f"{request_base_url.rstrip('/')}/api/connectors/whatsapp/webhook"

    if conn is None or conn.status == "disconnected":
        return WhatsAppStatusResponse(
            connected=False,
            status="not_configured",
            webhook_url=webhook_url,
        )

    agent_name = None
    if conn.agent_id:
        try:
            agent = get_agent(db, workspace_id, conn.agent_id)
            if agent:
                agent_name = agent.name
        except Exception:
            pass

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
        last_webhook_at=conn.last_webhook_at,
        status_details=conn.status_details,
    )


def connect_whatsapp(
    db: Session, workspace_id: str, payload: WhatsAppConnectRequest
) -> WhatsAppStatusResponse:
    """Validate credentials with Meta, encrypt tokens, and activate WhatsApp connection."""
    workspace = db.get(Workspace, workspace_id)
    if not workspace:
        raise WhatsAppConnectorError("Workspace not found.", code="workspace_not_found")

    # Step 1: Validate credentials with Meta Graph API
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

    display_phone = meta_info.get("display_phone_number")
    verified_name = meta_info.get("verified_name")

    # Step 2: Encrypt credentials
    encrypted_access_token = encrypt_secret(payload.access_token)
    encrypted_app_secret = (
        encrypt_secret(payload.app_secret) if payload.app_secret else None
    )
    verify_token = payload.verify_token or secrets.token_urlsafe(32)

    # Step 3: Check existing connection for this workspace or phone_number_id
    existing_phone = (
        db.query(WhatsAppConnection)
        .filter_by(phone_number_id=payload.phone_number_id)
        .first()
    )
    if existing_phone and existing_phone.workspace_id != workspace_id:
        raise WhatsAppConnectorError(
            "This WhatsApp Phone Number ID is already linked to another workspace.",
            code="phone_number_already_in_use",
        )

    conn = get_connection(db, workspace_id)
    if conn is None:
        conn = WhatsAppConnection(
            id=f"wconn-{uuid.uuid4().hex[:12]}",
            workspace_id=workspace_id,
            waba_id=payload.waba_id,
            phone_number_id=payload.phone_number_id,
            display_phone_number=display_phone,
            verified_name=verified_name,
            access_token_encrypted=encrypted_access_token,
            verify_token=verify_token,
            app_secret_encrypted=encrypted_app_secret,
            status="connected",
            agent_id=payload.agent_id,
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        db.add(conn)
    else:
        conn.waba_id = payload.waba_id
        conn.phone_number_id = payload.phone_number_id
        conn.display_phone_number = display_phone or conn.display_phone_number
        conn.verified_name = verified_name or conn.verified_name
        conn.access_token_encrypted = encrypted_access_token
        conn.verify_token = verify_token
        conn.app_secret_encrypted = encrypted_app_secret or conn.app_secret_encrypted
        conn.status = "connected"
        conn.status_details = None
        conn.agent_id = payload.agent_id
        conn.updated_at = utcnow()

    db.commit()
    db.refresh(conn)

    webhook_url = f"/api/connectors/whatsapp/webhook"
    return WhatsAppStatusResponse(
        connected=True,
        status="connected",
        waba_id=conn.waba_id,
        phone_number_id=conn.phone_number_id,
        display_phone_number=conn.display_phone_number,
        verified_name=conn.verified_name,
        verify_token=conn.verify_token,
        webhook_url=webhook_url,
        agent_id=conn.agent_id,
        last_webhook_at=conn.last_webhook_at,
    )


def disconnect_whatsapp(db: Session, workspace_id: str) -> bool:
    """Disconnect WhatsApp integration for the workspace."""
    conn = get_connection(db, workspace_id)
    if not conn:
        return False
    conn.status = "disconnected"
    conn.status_details = "Disconnected by user."
    conn.updated_at = utcnow()
    db.commit()
    return True


def send_test_message(
    db: Session, workspace_id: str, to_phone: str, message: str
) -> WhatsAppTestMessageResponse:
    """Send an outbound test message through the configured connection."""
    conn = get_connection(db, workspace_id)
    if not conn or conn.status != "connected":
        raise WhatsAppConnectorError(
            "WhatsApp connector is not connected for this workspace.",
            code="not_connected",
        )

    access_token = decrypt_secret(conn.access_token_encrypted)
    try:
        resp = whatsapp_client.send_text_message(
            phone_number_id=conn.phone_number_id,
            access_token=access_token,
            to_phone=to_phone,
            message=message,
        )
    except WhatsAppApiError as exc:
        raise WhatsAppConnectorError(
            f"Meta delivery failed: {exc.message}", code="delivery_failed"
        ) from exc

    msg_id = (
        resp.get("messages", [{}])[0].get("id") or f"wamid.mock_{uuid.uuid4().hex[:8]}"
    )

    # Record message in database
    db_msg = WhatsAppMessage(
        id=msg_id,
        workspace_id=workspace_id,
        connection_id=conn.id,
        direction="outbound",
        from_phone=conn.display_phone_number or conn.phone_number_id,
        to_phone=to_phone,
        message_type="text",
        body=message,
        status="sent",
        extra_data=resp,
        created_at=utcnow(),
    )
    db.add(db_msg)
    db.commit()

    return WhatsAppTestMessageResponse(
        success=True,
        message_id=msg_id,
        to_phone=to_phone,
    )


def handle_inbound_webhook(
    db: Session,
    raw_body: bytes,
    payload: dict[str, Any],
    signature_header: Optional[str] = None,
) -> dict[str, Any]:
    """Process incoming Meta webhook events: deduplicate, route to AI agent, reply."""
    inbound_msgs, status_updates = parse_webhook_payload(payload)

    # 1. Process Status Updates
    for st in status_updates:
        db_msg = db.query(WhatsAppMessage).filter_by(id=st.message_id).first()
        if db_msg:
            db_msg.status = st.status
            if st.error_code:
                db_msg.error_code = st.error_code
                db_msg.error_message = st.error_message
            db.commit()

    # 2. Process Inbound Messages
    processed = 0
    for msg in inbound_msgs:
        # Resolve workspace by phone_number_id
        conn = get_connection_by_phone_id(db, msg.phone_number_id)
        if not conn or conn.status != "connected":
            logger.warning(
                "Received WhatsApp webhook for unregistered phone_number_id: %s",
                msg.phone_number_id,
            )
            continue

        # Verify signature if app_secret is configured
        if conn.app_secret_encrypted:
            app_secret = decrypt_secret(conn.app_secret_encrypted)
            if not verify_meta_signature(raw_body, signature_header, app_secret):
                logger.error("Meta webhook signature verification failed for connection %s", conn.id)
                continue

        # Idempotency check: deduplicate by Meta message ID (wamid)
        existing = db.query(WhatsAppMessage).filter_by(id=msg.message_id).first()
        if existing:
            logger.info("Skipping already processed WhatsApp message %s", msg.message_id)
            continue

        # Update last webhook timestamp
        conn.last_webhook_at = utcnow()

        # Step A: Find or Create Conversation Thread for this customer
        # Map customer's phone number to an active conversation
        recent_msg = (
            db.query(WhatsAppMessage)
            .filter_by(workspace_id=conn.workspace_id, from_phone=msg.from_phone)
            .order_by(WhatsAppMessage.created_at.desc())
            .first()
        )

        conv_id: ConversationId
        if recent_msg and recent_msg.conversation_id:
            conv_id = ConversationId(recent_msg.conversation_id)
        else:
            new_conv = conversation_service.start_conversation(
                tenant_id=TenantId(conn.workspace_id)
            )
            conv_id = new_conv.id
            # Seed profile with WhatsApp contact info
            conversation_service._context_store[conv_id] = {
                "customer_profile": {
                    "name": msg.contact_name or f"WhatsApp {msg.from_phone[-4:]}",
                    "phone": f"+{msg.from_phone}",
                },
                "matched_properties": [],
            }

        # Step B: Record inbound message
        inbound_record = WhatsAppMessage(
            id=msg.message_id,
            workspace_id=conn.workspace_id,
            connection_id=conn.id,
            conversation_id=str(conv_id),
            direction="inbound",
            from_phone=msg.from_phone,
            to_phone=conn.display_phone_number or conn.phone_number_id,
            message_type="text",
            body=msg.body,
            status="received",
            extra_data=msg.raw or {},
            created_at=utcnow(),
        )
        db.add(inbound_record)
        db.commit()

        # Step C: Dispatch to PONDO AI Agent Pipeline
        try:
            agent_result = conversation_service.process_message(
                conversation_id=conv_id,
                message_text=msg.body,
            )
            agent_text = (
                agent_result.get("agent_response", {}).get("message")
                or agent_result.get("message")
                or "Namaste! Main aapki inquiry par kaam kar raha hoon."
            )
        except Exception as exc:
            logger.error("AI Agent processing failed for message %s: %s", msg.message_id, exc)
            agent_text = (
                "Namaste! Mujhe aapka message mil gaya hai. Hamare sales team executive "
                "aapse jald sampark karenge."
            )

        # Step D: Dispatch AI Response Back to Customer on WhatsApp
        access_token = decrypt_secret(conn.access_token_encrypted)
        try:
            send_res = whatsapp_client.send_text_message(
                phone_number_id=conn.phone_number_id,
                access_token=access_token,
                to_phone=msg.from_phone,
                message=agent_text,
            )
            out_msg_id = (
                send_res.get("messages", [{}])[0].get("id")
                or f"wamid.agent_{uuid.uuid4().hex[:8]}"
            )
            outbound_record = WhatsAppMessage(
                id=out_msg_id,
                workspace_id=conn.workspace_id,
                connection_id=conn.id,
                conversation_id=str(conv_id),
                direction="outbound",
                from_phone=conn.display_phone_number or conn.phone_number_id,
                to_phone=msg.from_phone,
                message_type="text",
                body=agent_text,
                status="sent",
                extra_data=send_res,
                created_at=utcnow(),
            )
            db.add(outbound_record)
            db.commit()
            processed += 1
        except Exception as exc:
            logger.error("Failed to send WhatsApp reply to %s: %s", msg.from_phone, exc)

    return {"status": "ok", "processed": processed}
