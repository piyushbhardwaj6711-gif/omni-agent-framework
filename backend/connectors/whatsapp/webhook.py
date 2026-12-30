"""Meta WhatsApp Webhook verification and payload extraction."""

from __future__ import annotations

import hashlib
import hmac
import logging
from dataclasses import dataclass
from typing import Any, Optional

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class InboundTextMessage:
    message_id: str
    from_phone: str
    phone_number_id: str
    body: str
    timestamp: str
    contact_name: Optional[str] = None
    raw: dict[str, Any] = None


@dataclass(frozen=True)
class MessageStatusUpdate:
    message_id: str
    status: str  # sent, delivered, read, failed
    recipient_id: str
    timestamp: str
    phone_number_id: str
    error_code: Optional[str] = None
    error_message: Optional[str] = None


def verify_meta_signature(
    raw_body: bytes, signature_header: Optional[str], app_secret: str
) -> bool:
    """Verify X-Hub-Signature-256 using HMAC-SHA256."""
    if not signature_header or not app_secret:
        return False

    prefix = "sha256="
    if not signature_header.startswith(prefix):
        return False

    given_signature = signature_header[len(prefix) :].strip()
    expected_signature = hmac.new(
        app_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()

    return given_signature.isascii() and hmac.compare_digest(given_signature, expected_signature)


def parse_webhook_payload(
    payload: dict[str, Any],
) -> tuple[list[InboundTextMessage], list[MessageStatusUpdate]]:
    """Extract inbound messages and status updates from Meta webhook JSON."""
    messages: list[InboundTextMessage] = []
    statuses: list[MessageStatusUpdate] = []

    if payload.get("object") != "whatsapp_business_account":
        return messages, statuses

    entries = payload.get("entry", [])
    for entry in entries:
        changes = entry.get("changes", [])
        for change in changes:
            if change.get("field") != "messages":
                continue

            value = change.get("value", {})
            metadata = value.get("metadata", {})
            phone_number_id = metadata.get("phone_number_id", "")

            # Extract Contact Name mapping
            contacts_map: dict[str, str] = {}
            for contact in value.get("contacts", []):
                wa_id = contact.get("wa_id")
                profile_name = contact.get("profile", {}).get("name")
                if wa_id and profile_name:
                    contacts_map[wa_id] = profile_name

            # Inbound messages
            for msg in value.get("messages", []):
                msg_id = msg.get("id")
                from_num = msg.get("from")
                msg_type = msg.get("type")
                ts = str(msg.get("timestamp", ""))

                body = ""
                if msg_type == "text":
                    body = msg.get("text", {}).get("body", "")
                elif msg_type in ("image", "video", "document"):
                    body = (msg.get(msg_type) or {}).get("caption", "")
                elif msg_type == "button":
                    body = msg.get("button", {}).get("text", "")
                elif msg_type == "interactive":
                    interactive = msg.get("interactive", {})
                    itype = interactive.get("type")
                    if itype == "button_reply":
                        body = interactive.get("button_reply", {}).get("title", "")
                    elif itype == "list_reply":
                        body = interactive.get("list_reply", {}).get("title", "")

                if msg_type in ("audio","image") and not body:
                    body = "[Voice note]" if msg_type=="audio" else "[Image]"
                if msg_id and from_num and body:
                    contact_name = contacts_map.get(from_num)
                    messages.append(
                        InboundTextMessage(
                            message_id=msg_id,
                            from_phone=from_num,
                            phone_number_id=phone_number_id,
                            body=body,
                            timestamp=ts,
                            contact_name=contact_name,
                            raw=msg,
                        )
                    )

            # Delivery status updates
            for st in value.get("statuses", []):
                s_id = st.get("id")
                status_str = st.get("status")
                recipient = st.get("recipient_id", "")
                ts = str(st.get("timestamp", ""))

                err_code = None
                err_msg = None
                errors = st.get("errors", [])
                if errors:
                    err_code = str(errors[0].get("code", ""))
                    err_msg = ((errors[0].get("error_data") or {}).get("details")
                               or errors[0].get("message") or errors[0].get("title"))

                if s_id and status_str:
                    statuses.append(
                        MessageStatusUpdate(
                            message_id=s_id,
                            status=status_str,
                            recipient_id=recipient,
                            timestamp=ts,
                            phone_number_id=phone_number_id,
                            error_code=err_code,
                            error_message=err_msg,
                        )
                    )

    return messages, statuses
