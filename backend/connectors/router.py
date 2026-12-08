"""Connector catalogue, Meta WhatsApp Cloud API, Embedded Signup, and Inbox endpoints."""

from __future__ import annotations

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
from connectors import service
from connectors.dependencies import ConnectorActor, require_connector_permission
from connectors.schemas import ConnectorListResponse, ConnectorOut
from connectors.whatsapp import bridge, deals, inbox
from connectors.whatsapp import service as whatsapp_service
from connectors.whatsapp.client import WhatsAppApiError, whatsapp_client
from connectors.whatsapp.crypto import decrypt_secret
from connectors.whatsapp.schemas import (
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
    WhatsAppSettingsUpdateRequest,
    WhatsAppStatusResponse,
    WhatsAppTestMessageRequest,
    WhatsAppTestMessageResponse,
)
from db.base import open_session, get_db
from db.models import WhatsAppConnection

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/connectors", tags=["connectors"])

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


# ---------------------------------------------------------------------------
# WhatsApp Business Connector Management & Embedded Signup
# ---------------------------------------------------------------------------


@router.get("/whatsapp/status", response_model=WhatsAppStatusResponse)
def get_whatsapp_status(
    request: Request,
    actor: ConnectorActor = Depends(require_connector_permission("connectors:read")),
    db: Session = Depends(get_db),
) -> WhatsAppStatusResponse:
    base_url = str(request.base_url)
    return whatsapp_service.get_status(db, actor.workspace_id, base_url)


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
    actor: ConnectorActor = Depends(require_connector_permission("connectors:connect")),
    db: Session = Depends(get_db),
) -> WhatsAppStatusResponse:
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
    try:
        return whatsapp_service.get_bridge_connection_status(
            db, actor.workspace_id, user_id=actor.user_id
        )
    except whatsapp_service.WhatsAppConnectorError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": exc.code, "message": exc.message},
        ) from exc


@router.post("/whatsapp/bridge/status-sync")
def sync_whatsapp_bridge_status(
    payload: WhatsAppBridgeStatusSyncRequest,
    request: Request,
    x_bridge_secret: Optional[str] = Header(None, alias="X-Bridge-Secret"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    expected = (settings.whatsapp_bridge_secret or "").strip()
    if expected:
        if x_bridge_secret != expected:
            raise HTTPException(status_code=401, detail="Invalid bridge secret.")
    else:
        client_host = request.client.host if request.client else ""
        if client_host not in ("127.0.0.1", "::1", "localhost", "testclient"):
            raise HTTPException(status_code=403, detail="Local bridge access only.")
    whatsapp_service._sync_bridge_connection_state(
        db,
        workspace_id=payload.workspaceId,
        bridge_snap=payload.model_dump(),
    )
    return {"ok": True}


@router.post("/whatsapp/bridge/inbound")
def receive_whatsapp_bridge_inbound(
    payload: WhatsAppBridgeInboundRequest,
    request: Request,
    x_bridge_secret: Optional[str] = Header(None, alias="X-Bridge-Secret"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    expected = (settings.whatsapp_bridge_secret or "").strip()
    if expected:
        if x_bridge_secret != expected:
            raise HTTPException(status_code=401, detail="Invalid bridge secret.")
    else:
        client_host = request.client.host if request.client else ""
        if client_host not in ("127.0.0.1", "::1", "localhost", "testclient"):
            raise HTTPException(status_code=403, detail="Local bridge access only.")
    return whatsapp_service.handle_bridge_inbound(db, payload)


@router.post(
    "/whatsapp/embedded-signup/start",
    response_model=WhatsAppEmbeddedSignupStartResponse,
)
def start_whatsapp_embedded_signup(
    payload: WhatsAppEmbeddedSignupStartRequest,
    actor: ConnectorActor = Depends(require_connector_permission("connectors:connect")),
) -> WhatsAppEmbeddedSignupStartResponse:
    try:
        return whatsapp_service.start_embedded_signup(payload)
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
    disconnected = whatsapp_service.disconnect_whatsapp(
        db, actor.workspace_id, user_id=actor.user_id
    )
    return {"success": disconnected, "workspace_id": actor.workspace_id}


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
    return inbox.list_conversations(
        db,
        actor.workspace_id,
        status_filter=status_filter,
        handler_filter=handler_filter,
        unread_only=unread_only,
        search_query=q,
        limit=limit,
        offset=offset,
    )


@router.get("/whatsapp/conversations/{conversation_id}")
def get_whatsapp_conversation(
    conversation_id: str,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv = inbox.get_conversation(db, actor.workspace_id, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return conv


@router.get("/whatsapp/conversations/{conversation_id}/messages")
def get_whatsapp_conversation_messages(
    conversation_id: str,
    limit: int = Query(100, ge=1, le=500),
    actor: ConnectorActor = Depends(require_connector_permission("conversations:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv = inbox.get_conversation(db, actor.workspace_id, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return inbox.get_conversation_messages(
        db, actor.workspace_id, conversation_id, limit=limit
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
    return conv


@router.post("/whatsapp/conversations/{conversation_id}/resume-ai")
def resume_conversation_ai(
    conversation_id: str,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv = inbox.handoff_to_ai(db, actor.workspace_id, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return conv


@router.post("/whatsapp/conversations/{conversation_id}/pause-ai")
def pause_conversation_ai(
    conversation_id: str,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv = inbox.pause_ai_conversation(db, actor.workspace_id, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return conv


@router.post("/whatsapp/conversations/{conversation_id}/close")
def close_whatsapp_conversation(
    conversation_id: str,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv = inbox.close_conversation(db, actor.workspace_id, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return conv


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
    return conv


@router.get("/whatsapp/conversations/{conversation_id}/executions")
def get_whatsapp_conversation_executions(
    conversation_id: str,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    conv = inbox.get_conversation(db, actor.workspace_id, conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return {
        "executions": inbox.get_conversation_executions(
            db, actor.workspace_id, conversation_id
        )
    }


@router.get("/whatsapp/customers/{customer_id}")
def get_whatsapp_customer(
    customer_id: str,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    cust = inbox.get_customer(db, actor.workspace_id, customer_id)
    if not cust:
        raise HTTPException(status_code=404, detail="Customer not found.")
    return cust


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
    return cust


# ---------------------------------------------------------------------------
# WhatsApp Deals & AI Negotiation Launch
# ---------------------------------------------------------------------------


@router.get("/whatsapp/deals")
def list_whatsapp_deals(
    status_filter: Optional[str] = Query(None, alias="status"),
    actor: ConnectorActor = Depends(require_connector_permission("conversations:read")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    return {"deals": deals.list_deals(db, actor.workspace_id, status_filter=status_filter)}


@router.post("/whatsapp/deals", status_code=status.HTTP_201_CREATED)
def create_whatsapp_deal(
    payload: WhatsAppDealCreateRequest,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        return {"deal": deals.create_deal(db, actor.workspace_id, payload.model_dump())}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/whatsapp/deals/bulk", status_code=status.HTTP_201_CREATED)
def bulk_create_whatsapp_deals(
    payload: WhatsAppDealBulkCreateRequest,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:write")),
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
    actor: ConnectorActor = Depends(require_connector_permission("conversations:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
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
            failed.append({"deal_id": d["id"], "error": str(exc)})
    return {"started": started, "failed": failed}


@router.patch("/whatsapp/deals/{deal_id}")
def update_whatsapp_deal(
    deal_id: str,
    payload: WhatsAppDealUpdateRequest,
    actor: ConnectorActor = Depends(require_connector_permission("conversations:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    updated = deals.update_deal(
        db, actor.workspace_id, deal_id, payload.model_dump(exclude_unset=True)
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Deal not found.")
    return {"deal": updated}


@router.post("/whatsapp/deals/{deal_id}/start")
def start_whatsapp_deal_negotiation(
    deal_id: str,
    payload: WhatsAppDealStartRequest = WhatsAppDealStartRequest(),
    actor: ConnectorActor = Depends(require_connector_permission("conversations:write")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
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
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (RuntimeError, WhatsAppApiError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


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
                and hub_verify_token == settings.whatsapp_verify_token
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

    raw_body = await request.body()
    try:
        payload = json.loads(raw_body.decode("utf-8")) if raw_body else {}
    except Exception as exc:
        logger.error("Failed to parse Meta webhook JSON: %s", exc)
        return {"status": "ignored"}

    background_tasks.add_task(
        whatsapp_service.process_webhook_background,
        raw_body,
        payload,
        x_hub_signature_256,
    )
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
