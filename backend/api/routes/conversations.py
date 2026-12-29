"""Endpoints for customer-agent conversations (supports /conversations and /chat aliases)."""

from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.middleware import get_tenant_context
from application.chat_lock import ChatBusy
from application.conversation_service import ConversationNotFound, conversation_service
from application.workspace_suggestions import get_workspace_suggestions
from auth.permissions import has_permission
from config.settings import settings
from core.types import ConversationId, TenantContext

router = APIRouter(tags=["conversations"])


class SendMessageRequest(BaseModel):
    content: Optional[str] = Field(default=None, max_length=4000)
    message: Optional[str] = Field(default=None, max_length=4000)

    def get_text(self) -> str:
        text = self.content if self.content is not None else self.message
        if not text or not text.strip():
            raise ValueError("Message content cannot be empty")
        return text.strip()


def _require_conv_perm(tenant_ctx: TenantContext, permission: str, msg: str = "Permission denied.") -> None:
    if not settings.auth_required:
        return
    if not any(has_permission(r, permission) for r in (tenant_ctx.roles or [])):
        raise HTTPException(
            status_code=403,
            detail={"code": "permission_denied", "message": msg},
        )


def _format_send_response(result: dict[str, Any]) -> dict[str, Any]:
    """Return top-level response compatible with both frontend formats."""
    agent_resp = result.get("agent_response", {})
    return {
        "conversation_id": result.get("conversation_id"),
        "message": agent_resp.get("message", ""),
        "properties": agent_resp.get("properties", []),
        "actions_taken": agent_resp.get("actions_taken", []),
        "suggestions": agent_resp.get("suggestions", []),
        "lead_update": agent_resp.get("lead_update"),
        "metadata": agent_resp.get("metadata", {}),
        "agent_response": agent_resp,
        "lead": result.get("lead"),
        "conversation": result.get("conversation"),
    }


@router.get("/conversations/workspace-suggestions", summary="Contextual suggestions from previous tasks")
@router.get("/chat/workspace-suggestions", summary="Alias: Contextual suggestions from previous tasks")
def get_workspace_context_suggestions(
    tenant_ctx: TenantContext = Depends(get_tenant_context),
) -> dict[str, Any]:
    _require_conv_perm(tenant_ctx, "conversations:read", "Read permission required.")
    return get_workspace_suggestions(str(tenant_ctx.tenant_id))


@router.get("/conversations", summary="List previous Web Chat conversations")
@router.get("/chat", summary="Alias: List previous Web Chat conversations")
def list_conversations(
    tenant_ctx: TenantContext = Depends(get_tenant_context),
) -> dict[str, Any]:
    _require_conv_perm(tenant_ctx, "conversations:read", "Read permission required.")
    convs = conversation_service.list_conversations(tenant_id=tenant_ctx.tenant_id)
    return {"conversations": convs, "total": len(convs)}


@router.post("/conversations", summary="Start a new AI sales conversation")
@router.post("/chat/start", summary="Alias: Start chat conversation")
def start_conversation(
    tenant_ctx: TenantContext = Depends(get_tenant_context),
) -> dict[str, Any]:
    _require_conv_perm(tenant_ctx, "conversations:write", "Write permission required.")
    conv = conversation_service.start_conversation(tenant_id=tenant_ctx.tenant_id)
    first_msg = conv.messages[0] if conv.messages else None
    return {
        "conversation_id": str(conv.id),
        "welcome_message": first_msg.content if first_msg else "",
        "suggestions": first_msg.metadata.get("suggestions", []) if first_msg else [],
        "created_at": conv.created_at.isoformat(),
        "status": conv.status.value,
    }


@router.get("/conversations/{conversation_id}", summary="Get conversation history")
@router.get("/chat/{conversation_id}", summary="Alias: Get chat history")
def get_conversation(
    conversation_id: str,
    tenant_ctx: TenantContext = Depends(get_tenant_context),
) -> dict[str, Any]:
    _require_conv_perm(tenant_ctx, "conversations:read", "Read permission required.")
    conv = conversation_service.get_conversation(
        ConversationId(conversation_id), tenant_id=tenant_ctx.tenant_id
    )
    if not conv:
        if conversation_id in ("demo", "new"):
            # Read-only preview; do NOT create DB rows on GET.
            return {
                "id": conversation_id,
                "tenant_id": str(tenant_ctx.tenant_id),
                "status": "active",
                "messages": [],
                "preview": True,
            }
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conv.model_dump(mode="json")


@router.delete("/conversations/{conversation_id}", summary="Delete a previous chat")
@router.delete("/chat/{conversation_id}", summary="Alias: Delete a previous chat")
def delete_conversation(
    conversation_id: str,
    tenant_ctx: TenantContext = Depends(get_tenant_context),
) -> dict[str, bool]:
    _require_conv_perm(tenant_ctx, "conversations:write", "Write permission required.")
    try:
        deleted = conversation_service.delete_conversation(
            ConversationId(conversation_id), tenant_id=tenant_ctx.tenant_id
        )
    except ChatBusy as exc:
        raise HTTPException(409, "This chat is still processing. Try deleting it again shortly.") from exc
    if not deleted:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return {"success": True}


@router.post("/conversations/{conversation_id}/messages", summary="Send message to agent")
@router.post("/chat/{conversation_id}/message", summary="Alias: Send chat message")
def send_message(
    conversation_id: str,
    payload: SendMessageRequest,
    tenant_ctx: TenantContext = Depends(get_tenant_context),
) -> dict[str, Any]:
    _require_conv_perm(
        tenant_ctx,
        "conversations:write",
        "Write permission required to message or run commands.",
    )
    try:
        text = payload.get_text()
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    cid = ConversationId(conversation_id)
    if conversation_id in ("demo", "new"):
        conv = conversation_service.start_conversation(tenant_id=tenant_ctx.tenant_id)
        cid = conv.id

    actor_role = next((r for r in tenant_ctx.roles if has_permission(r, "connectors:configure")), (tenant_ctx.roles or ["viewer"])[0])
    actor_user_id = str(tenant_ctx.user_id) if tenant_ctx.user_id else None
    try:
        result = conversation_service.process_message(
            conversation_id=cid,
            message_text=text,
            tenant_id=tenant_ctx.tenant_id,
            actor_role=actor_role,
            actor_user_id=actor_user_id,
        )
    except ChatBusy as exc:
        raise HTTPException(409, "The previous reply is still processing. Please retry this message shortly.") from exc
    except ConversationNotFound as exc:
        raise HTTPException(404, "Conversation not found") from exc
    return _format_send_response(result)
