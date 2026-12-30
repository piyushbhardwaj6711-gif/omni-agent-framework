"""Connector catalogue, Meta WhatsApp Cloud API, Embedded Signup, and Inbox endpoints."""

from __future__ import annotations

import hmac
import json
import logging
import threading
import time
from collections import defaultdict, deque
from typing import Any, Optional

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Header,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from config.settings import settings
from auth.permissions import has_permission
from core.kill_switch import is_kill_switch_active
from connectors import service
from connectors.dependencies import ConnectorActor, require_connector_permission
from connectors.schemas import ConnectorListResponse, ConnectorOut
from connectors.whatsapp import batches, bridge, deals, inbox, reports, reviews, scheduler
from connectors.whatsapp import service as whatsapp_service
from connectors.whatsapp.client import WhatsAppApiError, whatsapp_client
from connectors.whatsapp.crypto import decrypt_secret
from connectors.whatsapp.schemas import (
    BridgeReceipt,
    ConversationAgentAssignRequest,
    CustomerUpdateRequest,
    SendOperatorMessageRequest,
    SendTemplateMessageRequest,
    WhatsAppBridgeInboundRequest,
    WhatsAppBridgeStartRequest,
    WhatsAppBridgeStatusResponse,
    WhatsAppBridgeStatusSyncRequest,
    WhatsAppConnectEnvRequest,
    WhatsAppConnectRequest,
    WhatsAppDealBulkCreateRequest,
    WhatsAppDealCreateRequest,
    WhatsAppDealStartRequest,
    WhatsAppDealUpdateRequest,
    WhatsAppEmbeddedSignupCompleteRequest,
    WhatsAppEmbeddedSignupStartRequest,
    WhatsAppEmbeddedSignupStartResponse,
    WhatsAppScheduledTaskCreateRequest,
    WhatsAppSettingsUpdateRequest,
    WhatsAppStatusResponse,
    WhatsAppTestMessageRequest,
    WhatsAppTestMessageResponse,
)
from db.base import open_session, get_db
from db.models import WhatsAppConnection

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/connectors", tags=["connectors"])
router.include_router(batches.router)
router.include_router(reviews.router)

# Simple thread-safe sliding window rate limiter for public WhatsApp webhook
_WEBHOOK_WINDOW_LOCK = threading.Lock()
_WEBHOOK_HITS: dict[str, deque[float]] = defaultdict(deque)


def _check_webhook_rate_limit(client_ip: str) -> None:
    limit = max(10, int(settings.whatsapp_webhook_rate_limit_per_ip or 120))
    now = time.monotonic()
    cutoff = now - 60.0
    with _WEBHOOK_WINDOW_LOCK:
        bucket = _WEBHOOK_HITS[client_ip]
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Webhook rate limit exceeded.",
            )
        bucket.append(now)
        if len(_WEBHOOK_HITS) > 5_000:
            for stale in [k for k, v in _WEBHOOK_HITS.items() if not v or v[-1] < cutoff]:
                _WEBHOOK_HITS.pop(stale, None)


# ---------------------------------------------------------------------------
# WhatsApp Business Connector Management & Embedded Signup
# ---------------------------------------------------------------------------


_LLM_RATE_LOCK = threading.Lock()
_LLM_HITS: dict[str, deque[float]] = defaultdict(deque)
_MAX_WEBHOOK_BYTES = 2 * 1024 * 1024


def _check_llm_rate_limit(key: str, limit: int = 20, window: float = 60.0) -> None:
    now = time.monotonic()
    cutoff = now - window
    with _LLM_RATE_LOCK:
        bucket = _LLM_HITS[key]
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= limit:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many AI requests. Please wait a moment and try again.",
            )
        bucket.append(now)
        if len(_LLM_HITS) > 5_000:
            for stale in [k for k, v in _LLM_HITS.items() if not v or v[-1] < cutoff]:
                _LLM_HITS.pop(stale, None)


def _strip_floor_if_denied(data: dict[str, Any], role: str) -> dict[str, Any]:
    # A schedule, customer or inbox response can itself contain a nested deal.
    if not settings.auth_required or has_permission(role, "deals:read_floor"):
        return data

    def redact(value):
        if isinstance(value, list):
            return [redact(v) for v in value]
        if isinstance(value, dict):
            return {k: redact(v) for k, v in value.items()
                    if k not in {"floor_price", "target_price", "deal_payload", "instructions", "active_task",
                                 "last_note", "tool_input", "tool_output", "input_data", "output_data"}
                    and not (k == "subject" and str(v).startswith("TASK:"))}
        return value
    return redact(data)


@router.get("/whatsapp/status", response_model=WhatsAppStatusResponse)
def get_whatsapp_status(
    request: Request,
    actor: ConnectorActor = Depends(require_connector_permission("connectors:read")),
    db: Session = Depends(get_db),
) -> WhatsAppStatusResponse:
    base_url = str(request.base_url)
    can_manage = (not settings.auth_required) or has_permission(actor.role, "connectors:connect")
    return whatsapp_service.get_status(
        db, actor.workspace_id, base_url, include_verify_token=can_manage
    )


@router.post("/whatsapp/connect", response_model=WhatsAppStatusResponse)
def connect_whatsapp(
    payload: WhatsAppConnectRequest,
    actor: ConnectorActor = Depends(require_connector_permission("connectors:connect")),
    db: Session = Depends(get_db),
) -> WhatsAppStatusResponse:
    try:
        return whatsapp_service.connect_whatsapp(
            db, actor.workspace_id, payload, user_id=actor.user_id
        )
    except whatsapp_service.WhatsAppConnectorError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.post("/whatsapp/connect-env", response_model=WhatsAppStatusResponse)
def connect_whatsapp_from_env(
    payload: WhatsAppConnectEnvRequest = WhatsAppConnectEnvRequest(),
    actor: ConnectorActor = Depends(require_connector_permission("connectors:connect_env")),
    db: Session = Depends(get_db),
) -> WhatsAppStatusResponse:
    if settings.is_production:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "env_connect_disabled", "message": "Connecting server .env WhatsApp credentials is disabled in production."},
        )
    allowlist_raw = (getattr(settings, "platform_operator_emails", "") or "").strip()
    if allowlist_raw and actor.user_id:
        from db.models import User
        allowed = {e.strip().lower() for e in allowlist_raw.split(",") if e.strip()}
        user = db.get(User, actor.user_id)
        if not user or user.email.lower() not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={"code": "operator_only", "message": "Only platform operators can bind server .env credentials."},
            )
    try:
        return whatsapp_service.connect_from_env(
            db, actor.workspace_id, agent_id=payload.agent_id, user_id=actor.user_id
        )
    except whatsapp_service.WhatsAppConnectorError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.post("/whatsapp/bridge/start", response_model=WhatsAppBridgeStatusResponse)
def start_whatsapp_bridge(
    payload: WhatsAppBridgeStartRequest,
    actor: ConnectorActor = Depends(require_connector_permission("connectors:connect")),
    db: Session = Depends(get_db),
) -> WhatsAppBridgeStatusResponse:
    try:
        return whatsapp_service.start_bridge_connection(
            db, actor.workspace_id, payload, user_id=actor.user_id
        )
    except whatsapp_service.WhatsAppConnectorError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.get("/whatsapp/bridge/status", response_model=WhatsAppBridgeStatusResponse)
def get_whatsapp_bridge_status(
    actor: ConnectorActor = Depends(require_connector_permission("connectors:read")),
    db: Session = Depends(get_db),
) -> WhatsAppBridgeStatusResponse:
    can_manage = (not settings.auth_required) or has_permission(actor.role, "connectors:connect")
    try:
        return whatsapp_service.get_bridge_connection_status(
            db,
            actor.workspace_id,
            user_id=actor.user_id,
            include_pairing_secrets=can_manage,
            sync_db=can_manage,
        )
    except whatsapp_service.WhatsAppConnectorError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


def _verify_bridge(request: Request, secret: Optional[str]) -> None:
    configured = (settings.whatsapp_bridge_secret or "").strip()
    if not configured and settings.is_production:
        raise HTTPException(503, "Personal WhatsApp bridge authentication is not configured.")
    expected = configured or bridge.get_effective_bridge_secret()
    if not secret or not hmac.compare_digest(secret.encode(), expected.encode()):
        raise HTTPException(401, "Invalid bridge secret.")


@router.post("/whatsapp/bridge/status-sync")
def sync_whatsapp_bridge_status(
    payload: WhatsAppBridgeStatusSyncRequest,
    request: Request,
    x_bridge_secret: Optional[str] = Header(None, alias="X-Bridge-Secret"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _verify_bridge(request, x_bridge_secret)
    if settings.is_production:
        raise HTTPException(403, "Personal WhatsApp is demo-only.")
    whatsapp_service._sync_bridge_connection_state(
        db,
        workspace_id=payload.workspaceId,
        bridge_snap=payload.model_dump(),
    )
    return {"ok": True}


@router.post("/whatsapp/bridge/receipt")
def receive_whatsapp_bridge_receipt(
    payload: BridgeReceipt,
    request: Request,
    x_bridge_secret: Optional[str] = Header(None, alias="X-Bridge-Secret"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    from connectors.whatsapp import delivery
    _verify_bridge(request, x_bridge_secret)
    if settings.is_production:
        raise HTTPException(403, "Personal WhatsApp is demo-only.")
    conn = whatsapp_service.get_connection(db, payload.workspaceId)
    if not bridge.is_bridge_connection(conn):
        raise HTTPException(404, "WhatsApp bridge not linked.")
    delivery.receive(db, conn, payload.messageId, payload.status, reason=payload.error)
    return {"ok": True}


@router.post("/whatsapp/bridge/inbound")
def receive_whatsapp_bridge_inbound(
    payload: WhatsAppBridgeInboundRequest,
    request: Request,
    x_bridge_secret: Optional[str] = Header(None, alias="X-Bridge-Secret"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _verify_bridge(request, x_bridge_secret)
    if settings.is_production:
        raise HTTPException(403, "Personal WhatsApp is demo-only.")
    return whatsapp_service.handle_bridge_inbound(db, payload)


@router.get("/whatsapp/contacts")
def list_whatsapp_contacts(
    q: str = "",
    limit: int = 50,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List searchable workspace contacts across inbox history, deals, and synced WhatsApp bridge."""
    conn = whatsapp_service.get_connection(db, actor.workspace_id)
    from agents.whatsapp_commander import search_workspace_contacts

    contacts = search_workspace_contacts(db, actor.workspace_id, conn, query=q, limit=min(200, max(1, limit)))
    return {"contacts": contacts, "count": len(contacts)}


@router.post("/whatsapp/contacts/{phone}/re-opt-in")
def re_opt_in_whatsapp_contact(
    phone: str,
    payload: CustomerUpdateRequest | None = None,
    reason: str = Query(..., min_length=3, max_length=300),
    actor: ConnectorActor = Depends(require_connector_permission("reviews:approve")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Audited explicit re-opt-in to lift an accidental ContactStop suppression."""
    try:
        removed = reviews.unblock_contact_stop(
            db,
            actor.workspace_id,
            phone,
            actor_user_id=actor.user_id,
            reason=reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"success": removed, "phone": phone}


@router.post(
    "/whatsapp/embedded-signup/start",
    response_model=WhatsAppEmbeddedSignupStartResponse,
)
def start_whatsapp_embedded_signup(
    payload: WhatsAppEmbeddedSignupStartRequest,
    actor: ConnectorActor = Depends(require_connector_permission("connectors:connect")),
) -> WhatsAppEmbeddedSignupStartResponse:
    try:
        return whatsapp_service.start_embedded_signup(
            payload, workspace_id=actor.workspace_id, user_id=actor.user_id
        )
    except whatsapp_service.WhatsAppConnectorError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.post(
    "/whatsapp/embedded-signup/complete",
    response_model=WhatsAppStatusResponse,
)
def complete_whatsapp_embedded_signup(
    payload: WhatsAppEmbeddedSignupCompleteRequest,
    actor: ConnectorActor = Depends(require_connector_permission("connectors:connect")),
    db: Session = Depends(get_db),
) -> WhatsAppStatusResponse:
    try:
        return whatsapp_service.complete_embedded_signup(
            db, actor.workspace_id, payload, user_id=actor.user_id
        )
    except whatsapp_service.WhatsAppConnectorError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.patch("/whatsapp/settings", response_model=WhatsAppStatusResponse)
def update_whatsapp_settings(
    payload: WhatsAppSettingsUpdateRequest,
    actor: ConnectorActor = Depends(require_connector_permission("connectors:connect")),
    db: Session = Depends(get_db),
) -> WhatsAppStatusResponse:
    try:
        return whatsapp_service.update_whatsapp_settings(
            db, actor.workspace_id, payload, user_id=actor.user_id
        )
    except whatsapp_service.WhatsAppConnectorError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.post("/whatsapp/disconnect")
def disconnect_whatsapp(
    actor: ConnectorActor = Depends(require_connector_permission("connectors:disconnect")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    res = whatsapp_service.disconnect_whatsapp(
        db, actor.workspace_id, user_id=actor.user_id
    )
    if isinstance(res, dict):
        return {
            "success": bool(res.get("disconnected")),
            "bridge_cleanup_ok": bool(res.get("bridge_cleanup_ok", True)),
            "workspace_id": actor.workspace_id,
        }
    return {"success": bool(res), "workspace_id": actor.workspace_id}


@router.post("/whatsapp/test-message", response_model=WhatsAppTestMessageResponse)
def send_whatsapp_test_message(
    payload: WhatsAppTestMessageRequest,
    actor: ConnectorActor = Depends(require_connector_permission("connectors:connect")),
    db: Session = Depends(get_db),
) -> WhatsAppTestMessageResponse:
    try:
        return whatsapp_service.send_test_message(
            db, actor.workspace_id, payload.to_phone, payload.message
        )
    except whatsapp_service.WhatsAppConnectorError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.get("/whatsapp/templates")
def list_whatsapp_templates(
    actor: ConnectorActor = Depends(require_connector_permission("conversations:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conn = whatsapp_service.get_connection(db, actor.workspace_id)
    if not conn or conn.status != "connected" or bridge.is_bridge_connection(conn):
        return {"templates": []}
    try:
        token = decrypt_secret(conn.access_token_encrypted)
        templates = whatsapp_client.fetch_message_templates(
            waba_id=conn.waba_id, access_token=token
        )
        return {"templates": templates}
    except Exception as exc:
        logger.warning("Failed to fetch WhatsApp templates: %s", exc)
        return {"templates": []}


@router.get("/whatsapp/stats")
def get_whatsapp_stats(
    actor: ConnectorActor = Depends(require_connector_permission("conversations:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return inbox.get_inbox_stats(db, actor.workspace_id)


# ---------------------------------------------------------------------------
# WhatsApp Inbox & Human Handoff Endpoints
# ---------------------------------------------------------------------------


@router.get("/whatsapp/conversations")
def list_whatsapp_conversations(
    status_filter: Optional[str] = Query(None, alias="status"),
    handler_filter: Optional[str] = Query(None, alias="handler"),
    unread_only: bool = Query(False),
    q: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    actor: ConnectorActor = Depends(require_connector_permission("conversations:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return _strip_floor_if_denied(inbox.list_conversations(
        db,
        actor.workspace_id,
        status_filter=status_filter,
        handler_filter=handler_filter,
        unread_only=unread_only,
        search_query=q,
        limit=limit,
        offset=offset,
    ), actor.role)


@router.get("/whatsapp/conversations/{conversation_id}")
def get_whatsapp_conversation(
    conversation_id: str,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv = inbox.get_conversation(db, actor.workspace_id, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return _strip_floor_if_denied(conv, actor.role)


@router.get("/whatsapp/conversations/{conversation_id}/messages")
def get_whatsapp_conversation_messages(
    conversation_id: str,
    limit: int = Query(100, ge=1, le=500),
    before: Optional[str] = None,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv = inbox.get_conversation(db, actor.workspace_id, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return inbox.get_conversation_messages(
        db, actor.workspace_id, conversation_id, limit=limit, before=before
    )


@router.post("/whatsapp/conversations/{conversation_id}/messages")
def send_whatsapp_conversation_message(
    conversation_id: str,
    payload: SendOperatorMessageRequest,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        msg = whatsapp_service.send_operator_message(
            db,
            workspace_id=actor.workspace_id,
            conversation_id=conversation_id,
            message_text=payload.message,
            user_id=actor.user_id,
        )
        return {"message": msg}
    except whatsapp_service.WhatsAppConnectorError as exc:
        code_status = 404 if exc.code == "conversation_not_found" else 400
        raise HTTPException(
            status_code=code_status,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.post("/whatsapp/conversations/{conversation_id}/brochure")
async def send_brochure(request: Request,conversation_id:str,filename:str,
        actor: ConnectorActor=Depends(require_connector_permission("conversations:write")),
        db:Session=Depends(get_db)):
    from starlette.concurrency import run_in_threadpool
    if not filename.lower().endswith(".pdf") or len(filename)>160 or any(c in filename for c in "\\/\"\r\n"):
        raise HTTPException(422,"Choose a PDF with a plain filename.")
    pdf=bytearray()
    async for chunk in request.stream():
        if len(pdf)+len(chunk)>15*1024*1024:
            raise HTTPException(413,"PDF exceeds 15 MB.")
        pdf.extend(chunk)
    if not pdf.startswith(b"%PDF-"):
        raise HTTPException(422,"Choose a valid PDF.")
    try:
        return await run_in_threadpool(whatsapp_service.send_brochure,db,actor.workspace_id,conversation_id,
                                       actor.user_id,bytes(pdf),filename)
    except whatsapp_service.WhatsAppConnectorError as exc:
        raise HTTPException(400,exc.message) from None


@router.post("/whatsapp/conversations/{conversation_id}/template")
def send_whatsapp_conversation_template(
    conversation_id: str,
    payload: SendTemplateMessageRequest,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        msg = whatsapp_service.send_operator_template(
            db,
            workspace_id=actor.workspace_id,
            conversation_id=conversation_id,
            template_name=payload.template_name,
            language_code=payload.language_code,
            user_id=actor.user_id,
        )
        return {"message": msg}
    except whatsapp_service.WhatsAppConnectorError as exc:
        code_status = 404 if exc.code == "conversation_not_found" else 400
        raise HTTPException(
            status_code=code_status,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.post("/whatsapp/conversations/{conversation_id}/read")
def mark_whatsapp_conversation_read(
    conversation_id: str,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:write")),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    ok = inbox.mark_conversation_read(db, actor.workspace_id, conversation_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return {"success": True}


@router.post("/whatsapp/conversations/{conversation_id}/handoff")
def handoff_conversation_to_human(
    conversation_id: str,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv = inbox.handoff_to_human(
        db, actor.workspace_id, conversation_id, actor.user_id or "operator"
    )
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return _strip_floor_if_denied(conv, actor.role)


@router.post("/whatsapp/conversations/{conversation_id}/resume-ai")
def resume_conversation_ai(
    conversation_id: str,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if is_kill_switch_active(db, actor.workspace_id):
        raise HTTPException(
            status_code=409,
            detail="AI Kill Switch is active — deactivate it before resuming AI on conversations.",
        )
    try:
        conv = inbox.handoff_to_ai(db, actor.workspace_id, conversation_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return _strip_floor_if_denied(conv, actor.role)


@router.post("/whatsapp/conversations/{conversation_id}/pause-ai")
def pause_conversation_ai(
    conversation_id: str,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv = inbox.pause_ai_conversation(db, actor.workspace_id, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return _strip_floor_if_denied(conv, actor.role)


@router.post("/whatsapp/conversations/{conversation_id}/close")
def close_whatsapp_conversation(
    conversation_id: str,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv = inbox.close_conversation(db, actor.workspace_id, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return _strip_floor_if_denied(conv, actor.role)


@router.patch("/whatsapp/conversations/{conversation_id}/agent")
def assign_whatsapp_conversation_agent(
    conversation_id: str,
    payload: ConversationAgentAssignRequest,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv = inbox.assign_conversation_agent(
        db, actor.workspace_id, conversation_id, payload.agent_id
    )
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation or agent not found.")
    return _strip_floor_if_denied(conv, actor.role)


@router.get("/whatsapp/conversations/{conversation_id}/executions")
def get_whatsapp_conversation_executions(
    conversation_id: str,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv = inbox.get_conversation(db, actor.workspace_id, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return _strip_floor_if_denied({
        "executions": inbox.get_conversation_executions(
            db, actor.workspace_id, conversation_id
        )
    }, actor.role)


@router.get("/whatsapp/customers/reports")
def list_whatsapp_customer_reports(
    limit: int = Query(100, ge=1, le=200),
    actor: ConnectorActor = Depends(require_connector_permission("conversations:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    items = reports.list_customer_reports(db, actor.workspace_id, limit=limit)
    return _strip_floor_if_denied({"reports": items, "total": len(items)}, actor.role)


@router.get("/whatsapp/customers/{customer_id}")
def get_whatsapp_customer(
    customer_id: str,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cust = inbox.get_customer(db, actor.workspace_id, customer_id)
    if not cust:
        raise HTTPException(status_code=404, detail="Customer not found.")
    cust["report"] = reports.get_customer_report(db, actor.workspace_id, customer_id)
    cust["schedules"] = scheduler.list_scheduled_tasks(
        db, actor.workspace_id, customer_id=customer_id, limit=20
    )
    return _strip_floor_if_denied(cust, actor.role)


@router.get("/whatsapp/customers/{customer_id}/report")
def get_whatsapp_customer_report(
    customer_id: str,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rep = reports.get_customer_report(db, actor.workspace_id, customer_id)
    if not rep:
        raise HTTPException(status_code=404, detail="Customer report not found.")
    return _strip_floor_if_denied({"report": rep}, actor.role)


@router.post("/whatsapp/customers/{customer_id}/report/refresh")
def refresh_whatsapp_customer_report(
    customer_id: str,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    _check_llm_rate_limit(f"report:{actor.workspace_id}:{actor.user_id or 'anon'}", limit=15, window=60.0)
    rep = reports.refresh_customer_report(db, actor.workspace_id, customer_id, use_llm=True)
    if not rep:
        raise HTTPException(status_code=404, detail="Customer not found.")
    return _strip_floor_if_denied({"report": rep}, actor.role)


@router.patch("/whatsapp/customers/{customer_id}")
def update_whatsapp_customer(
    customer_id: str,
    payload: CustomerUpdateRequest,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cust = inbox.update_customer(
        db,
        actor.workspace_id,
        customer_id,
        payload.model_dump(exclude_unset=True),
    )
    if not cust:
        raise HTTPException(status_code=404, detail="Customer not found.")
    return _strip_floor_if_denied(cust, actor.role)


# ---------------------------------------------------------------------------
# WhatsApp Deals & AI Negotiation Launch
# ---------------------------------------------------------------------------


@router.get("/whatsapp/deals")
def list_whatsapp_deals(
    status_filter: Optional[str] = Query(None, alias="status"),
    actor: ConnectorActor = Depends(require_connector_permission("conversations:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    items = deals.list_deals(db, actor.workspace_id, status_filter=status_filter)
    return {"deals": [_strip_floor_if_denied(d, actor.role) for d in items]}


@router.post("/whatsapp/deals", status_code=status.HTTP_201_CREATED)
def create_whatsapp_deal(
    payload: WhatsAppDealCreateRequest,
    actor: ConnectorActor = Depends(require_connector_permission("deals:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return {"deal": deals.create_deal(db, actor.workspace_id, payload.model_dump())}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/whatsapp/deals/bulk", status_code=status.HTTP_201_CREATED)
def bulk_create_whatsapp_deals(
    payload: WhatsAppDealBulkCreateRequest,
    actor: ConnectorActor = Depends(require_connector_permission("deals:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    created = []
    try:
        for item in payload.deals:
            created.append(deals.create_deal(db, actor.workspace_id, item.model_dump()))
        return {"deals": created, "count": len(created)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/whatsapp/deals/start-all")
def start_all_pending_deals(
    payload: WhatsAppDealStartRequest = WhatsAppDealStartRequest(),
    actor: ConnectorActor = Depends(require_connector_permission("deals:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if is_kill_switch_active(db, actor.workspace_id):
        raise HTTPException(
            status_code=409,
            detail="AI Kill Switch is active — deactivate it before starting deal outreach.",
        )
    pending = deals.list_deals(db, actor.workspace_id, status_filter="pending")
    started = []
    failed = []
    for d in pending:
        try:
            started.append(
                deals.start_deal_negotiation(
                    db,
                    workspace_id=actor.workspace_id,
                    deal_id=d["id"],
                    use_template=payload.use_template,
                    template_name=payload.template_name,
                    language_code=payload.language_code,
                    custom_opening=payload.custom_opening,
                )
            )
        except Exception as exc:
            logger.warning("Start-all deal failed deal=%s cause=%s", d["id"], type(exc).__name__)
            failed.append({"deal_id": d["id"], "error": "Could not start negotiation for this deal."})
    return {"started": started, "failed": failed}


@router.patch("/whatsapp/deals/{deal_id}")
def update_whatsapp_deal(
    deal_id: str,
    payload: WhatsAppDealUpdateRequest,
    actor: ConnectorActor = Depends(require_connector_permission("deals:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        updated = deals.update_deal(
            db, actor.workspace_id, deal_id, payload.model_dump(exclude_unset=True)
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not updated:
        raise HTTPException(status_code=404, detail="Deal not found.")
    return {"deal": updated}


@router.post("/whatsapp/deals/{deal_id}/start")
def start_whatsapp_deal_negotiation(
    deal_id: str,
    payload: WhatsAppDealStartRequest = WhatsAppDealStartRequest(),
    actor: ConnectorActor = Depends(require_connector_permission("deals:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if is_kill_switch_active(db, actor.workspace_id):
        raise HTTPException(
            status_code=409,
            detail="AI Kill Switch is active — deactivate it before starting deal outreach.",
        )
    try:
        return deals.start_deal_negotiation(
            db,
            workspace_id=actor.workspace_id,
            deal_id=deal_id,
            use_template=payload.use_template,
            template_name=payload.template_name,
            language_code=payload.language_code,
            custom_opening=payload.custom_opening,
        )
    except ValueError as exc:
        msg = str(exc)
        status_code = 404 if "not found" in msg.lower() else 409
        raise HTTPException(status_code=status_code, detail=msg) from exc
    except (RuntimeError, WhatsAppApiError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Scheduled Tasks, Recurring Follow-ups & Self-Reminders
# ---------------------------------------------------------------------------


@router.get("/whatsapp/schedules")
def list_whatsapp_schedules(
    status_filter: Optional[str] = Query(None, alias="status"),
    customer_id: Optional[str] = Query(None),
    actor: ConnectorActor = Depends(require_connector_permission("conversations:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    items = scheduler.list_scheduled_tasks(
        db, actor.workspace_id, status_filter=status_filter, customer_id=customer_id
    )
    return _strip_floor_if_denied({"schedules": items, "total": len(items)}, actor.role)


@router.post("/whatsapp/schedules", status_code=status.HTTP_201_CREATED)
def create_whatsapp_schedule(
    payload: WhatsAppScheduledTaskCreateRequest,
    actor: ConnectorActor = Depends(require_connector_permission("schedules:manage")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if is_kill_switch_active(db, actor.workspace_id):
        raise HTTPException(
            status_code=409,
            detail="AI Kill Switch is active — deactivate it before creating new scheduled AI tasks.",
        )
    from datetime import datetime, timedelta, timezone as dt_timezone

    parsed = scheduler.parse_schedule_expression(payload.schedule_text or "") if payload.schedule_text else None
    if payload.next_run_at_iso:
        try:
            dt = datetime.fromisoformat(payload.next_run_at_iso.replace("Z", "+00:00"))
            if dt.tzinfo is not None:
                dt = dt.astimezone(dt_timezone.utc).replace(tzinfo=None)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid next_run_at_iso: {exc}") from exc
        mode = payload.schedule_mode or "once"
        interval_mins = payload.interval_minutes
        max_runs = payload.max_runs or (5 if mode != "once" else 1)
        run_at_str = dt.strftime("%H:%M")
    elif parsed:
        dt = parsed["next_run_utc"]
        mode = parsed["schedule_mode"] if payload.schedule_mode == "once" else payload.schedule_mode
        interval_mins = payload.interval_minutes or parsed["interval_minutes"]
        max_runs = payload.max_runs or parsed["max_runs"]
        run_at_str = parsed["run_at_time_str"]
    else:
        dt = datetime.now(dt_timezone.utc).replace(tzinfo=None) + timedelta(minutes=60)
        mode = payload.schedule_mode or "once"
        interval_mins = payload.interval_minutes
        max_runs = payload.max_runs or (5 if mode != "once" else 1)
        run_at_str = None

    try:
        task = scheduler.create_scheduled_task(
            db, workspace_id=actor.workspace_id, customer_phone=payload.customer_phone,
            customer_name=payload.customer_name, title=payload.title,
            instructions=payload.instructions or payload.title, task_type=payload.task_type,
            created_by=actor.user_id or "operator", next_run_at=dt, schedule_mode=mode, interval_minutes=interval_mins,
            run_at_time_str=run_at_str, max_runs=max_runs, stop_on_customer_reply=payload.stop_on_customer_reply,
            deal_id=payload.deal_id, deal_payload=payload.deal_payload, agent_id=payload.agent_id,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"schedule": task}


@router.post("/whatsapp/schedules/{task_id}/pause")
def pause_whatsapp_schedule(
    task_id: str,
    actor: ConnectorActor = Depends(require_connector_permission("schedules:manage")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    task = scheduler.update_task_status(db, actor.workspace_id, task_id, "paused")
    if not task:
        raise HTTPException(status_code=404, detail="Scheduled task not found.")
    return {"schedule": task}


@router.post("/whatsapp/schedules/{task_id}/resume")
def resume_whatsapp_schedule(
    task_id: str,
    actor: ConnectorActor = Depends(require_connector_permission("schedules:manage")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if is_kill_switch_active(db, actor.workspace_id):
        raise HTTPException(
            status_code=409,
            detail="AI Kill Switch is active — deactivate it before resuming scheduled tasks.",
        )
    task = scheduler.update_task_status(db, actor.workspace_id, task_id, "scheduled")
    if not task:
        raise HTTPException(status_code=404, detail="Scheduled task not found.")
    return {"schedule": task}


@router.post("/whatsapp/schedules/{task_id}/cancel")
def cancel_whatsapp_schedule(
    task_id: str,
    actor: ConnectorActor = Depends(require_connector_permission("schedules:manage")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    task = scheduler.update_task_status(db, actor.workspace_id, task_id, "cancelled")
    if not task:
        raise HTTPException(status_code=404, detail="Scheduled task not found.")
    return {"schedule": task}


@router.post("/whatsapp/schedules/{task_id}/run-now")
def run_whatsapp_schedule_now(
    task_id: str,
    actor: ConnectorActor = Depends(require_connector_permission("schedules:manage")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if is_kill_switch_active(db, actor.workspace_id):
        raise HTTPException(
            status_code=409,
            detail="AI Kill Switch is active — deactivate it before running AI tasks.",
        )
    try:
        task = scheduler.execute_single_task(db, task_id, workspace_id=actor.workspace_id)
        return {"schedule": task}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Public WhatsApp Webhooks (Meta Graph API)
# ---------------------------------------------------------------------------


@router.get("/whatsapp/webhook", response_class=PlainTextResponse)
def whatsapp_webhook_challenge(
    hub_mode: Optional[str] = Query(None, alias="hub.mode"),
    hub_verify_token: Optional[str] = Query(None, alias="hub.verify_token"),
    hub_challenge: Optional[str] = Query(None, alias="hub.challenge"),
) -> Response:
    """Meta Webhook verification handshake."""
    if hub_mode != "subscribe" or not hub_verify_token:
        raise HTTPException(status_code=403, detail="Invalid verification request.")

    session = open_session()
    if session is None:
        raise HTTPException(status_code=503, detail="Database unavailable.")
    try:
        conn = (
            session.query(WhatsAppConnection)
            .filter_by(verify_token=hub_verify_token, status="connected")
            .first()
        )
        if not conn:
            if (
                settings.whatsapp_verify_token
                and hmac.compare_digest(hub_verify_token, settings.whatsapp_verify_token)
            ):
                return PlainTextResponse(content=hub_challenge or "", status_code=200)
            raise HTTPException(status_code=403, detail="Verify token does not match.")
        return PlainTextResponse(content=hub_challenge or "", status_code=200)
    finally:
        session.close()


@router.post("/whatsapp/webhook")
async def whatsapp_webhook_event(
    request: Request,
    background_tasks: BackgroundTasks,
    x_hub_signature_256: Optional[str] = Header(None, alias="X-Hub-Signature-256"),
) -> dict[str, str]:
    """Ingest inbound WhatsApp messages and status callbacks asynchronously."""
    client_ip = request.client.host if request.client else "unknown"
    _check_webhook_rate_limit(client_ip)

    buf = bytearray()
    async for chunk in request.stream():
        if len(buf) + len(chunk) > _MAX_WEBHOOK_BYTES:
            raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Webhook payload too large.")
        buf.extend(chunk)
    raw_body = bytes(buf)
    try:
        payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    except Exception as exc:
        logger.error("Failed to parse Meta webhook JSON: %s", exc)
        raise HTTPException(400, "Invalid webhook JSON.") from None

    from starlette.concurrency import run_in_threadpool
    if not await run_in_threadpool(whatsapp_service.authenticate_webhook, raw_body, payload, x_hub_signature_256):
        raise HTTPException(403, "Invalid WhatsApp signature.")
    try:
        keys = await run_in_threadpool(whatsapp_service.persist_webhook, raw_body, payload, x_hub_signature_256)
    except Exception as exc:
        logger.error("WhatsApp persistence failed cause=%s", type(exc).__name__)
        raise HTTPException(503, "WhatsApp storage unavailable. Retry delivery.") from None
    if keys:
        background_tasks.add_task(whatsapp_service.process_webhook_background, keys)
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Connector Catalogue
# ---------------------------------------------------------------------------


@router.get("", response_model=ConnectorListResponse)
def list_connectors(
    actor: ConnectorActor = Depends(require_connector_permission("connectors:read")),
    db: Session = Depends(get_db),
) -> ConnectorListResponse:
    return ConnectorListResponse(
        connectors=service.list_connectors(db=db, workspace_id=actor.workspace_id)
    )


@router.get("/{connector_id}", response_model=ConnectorOut)
def get_connector(
    connector_id: str,
    actor: ConnectorActor = Depends(require_connector_permission("connectors:read")),
    db: Session = Depends(get_db),
) -> ConnectorOut:
    try:
        return service.get_connector(
            connector_id, db=db, workspace_id=actor.workspace_id
        )
    except service.ConnectorNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "connector_not_found", "message": exc.message},
        ) from exc
