"""Application service orchestrating real-time buyer conversations with AI agents."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from agents.base import AgentContext, agent_registry
from application.lead_service import lead_service
from core.events import event_bus
from core.observability import ActivityLog, activity_logger
from core.types import AgentId, ConversationId, LeadId, TenantId
from db.base import open_session, utcnow
from db.models import ChatSession
from domains.real_estate.mock_data import DEMO_TENANT_ID
from domains.real_estate.models import (
    Conversation,
    ConversationStatus,
    Lead,
    Message,
    MessageRole,
)


def _summarize_chat_title(messages: list[Message]) -> str:
    """Derive a human-readable title from the first user prompt."""
    for msg in messages:
        if msg.role == MessageRole.USER and msg.content.strip():
            raw = " ".join(msg.content.strip().split())
            return raw[:58] + ("…" if len(raw) > 58 else "")
    return "New PONDO AI Chat"


def _summarize_chat_preview(messages: list[Message]) -> str:
    for msg in reversed(messages):
        if msg.content and msg.content.strip():
            raw = " ".join(msg.content.strip().split())
            return raw[:140] + ("…" if len(raw) > 140 else "")
    return ""


class ConversationService:
    """Manages conversational sessions between workspace owners/buyers and PONDO AI."""

    def __init__(self) -> None:
        self._conversations: dict[ConversationId, Conversation] = {}
        self._context_store: dict[ConversationId, dict[str, Any]] = {}

    def _persist_session(
        self,
        conv: Conversation,
        ctx_data: dict[str, Any],
    ) -> None:
        session = open_session()
        if session is None:
            return
        try:
            row = session.get(ChatSession, str(conv.id))
            msgs_json = [m.model_dump(mode="json") for m in conv.messages]
            title = _summarize_chat_title(conv.messages)
            preview = _summarize_chat_preview(conv.messages)
            if row is None:
                row = ChatSession(
                    id=str(conv.id),
                    workspace_id=str(conv.tenant_id),
                    lead_id=str(conv.lead_id) if conv.lead_id else None,
                    title=title,
                    preview=preview,
                    status=conv.status.value,
                    message_count=len(conv.messages),
                    messages_json=msgs_json,
                    context_json=ctx_data,
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
                session.add(row)
            else:
                row.workspace_id = str(conv.tenant_id)
                row.lead_id = str(conv.lead_id) if conv.lead_id else None
                row.title = title
                row.preview = preview
                row.status = conv.status.value
                row.message_count = len(conv.messages)
                row.messages_json = msgs_json
                row.context_json = ctx_data
                row.updated_at = utcnow()
            session.commit()
        except Exception:
            session.rollback()
        finally:
            session.close()

    def _load_session_from_db(
        self, conversation_id: str, tenant_id: Optional[str] = None
    ) -> Optional[Conversation]:
        session = open_session()
        if session is None:
            return None
        try:
            row = session.get(ChatSession, str(conversation_id))
            if row is None:
                return None
            if tenant_id and str(row.workspace_id) != str(tenant_id):
                return None
            msgs = [Message.model_validate(m) for m in (row.messages_json or [])]
            conv = Conversation(
                id=ConversationId(row.id),
                tenant_id=TenantId(row.workspace_id),
                lead_id=LeadId(row.lead_id) if row.lead_id else None,
                messages=msgs,
                created_at=row.created_at.replace(tzinfo=timezone.utc) if row.created_at else datetime.now(timezone.utc),
                status=ConversationStatus(row.status or "ACTIVE"),
            )
            self._conversations[conv.id] = conv
            self._context_store[conv.id] = dict(row.context_json or {})
            return conv
        finally:
            session.close()

    def list_conversations(
        self, tenant_id: TenantId, limit: int = 40
    ) -> list[dict[str, Any]]:
        """List saved Web Chat conversations for a workspace ordered newest first."""
        session = open_session()
        if session is None:
            items = [
                {
                    "id": str(c.id),
                    "workspace_id": str(c.tenant_id),
                    "title": _summarize_chat_title(c.messages),
                    "preview": _summarize_chat_preview(c.messages),
                    "message_count": len(c.messages),
                    "status": c.status.value,
                    "created_at": c.created_at.isoformat(),
                    "updated_at": (
                        c.messages[-1].timestamp.isoformat()
                        if c.messages
                        else c.created_at.isoformat()
                    ),
                }
                for c in self._conversations.values()
                if str(c.tenant_id) == str(tenant_id) and len(c.messages) > 1
            ]
            items.sort(key=lambda x: x["updated_at"], reverse=True)
            return items[:limit]

        try:
            rows = (
                session.query(ChatSession)
                .filter(
                    ChatSession.workspace_id == str(tenant_id),
                    ChatSession.message_count > 1,
                )
                .order_by(ChatSession.updated_at.desc())
                .limit(limit)
                .all()
            )
            return [
                {
                    "id": r.id,
                    "workspace_id": r.workspace_id,
                    "title": r.title,
                    "preview": r.preview,
                    "message_count": r.message_count,
                    "status": r.status,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                    "updated_at": r.updated_at.isoformat() if r.updated_at else None,
                }
                for r in rows
            ]
        finally:
            session.close()

    def delete_conversation(self, conversation_id: ConversationId, tenant_id: TenantId) -> bool:
        """Delete a Web Chat session belonging to the workspace."""
        self._conversations.pop(conversation_id, None)
        self._context_store.pop(conversation_id, None)
        session = open_session()
        if session is None:
            return True
        try:
            row = session.get(ChatSession, str(conversation_id))
            if row is None or str(row.workspace_id) != str(tenant_id):
                return False
            session.delete(row)
            session.commit()
            return True
        finally:
            session.close()

    def start_conversation(self, tenant_id: TenantId = DEMO_TENANT_ID) -> Conversation:
        """Initialize a new conversation with a context-aware welcome prompt."""
        cid = ConversationId(f"conv-{uuid.uuid4().hex[:8]}")

        from application.workspace_suggestions import get_workspace_suggestions

        ctx_sug = get_workspace_suggestions(str(tenant_id))
        dyn_suggestions = [
            s["prompt"] for s in (ctx_sug.get("suggestions") or []) if s.get("prompt")
        ][:3] or [
            "Negotiate with Rahul on +919822001122 at 11 a.m. asking 1.2 Cr target 1.12 Cr floor 1.05 Cr",
            "Check my WhatsApp customer reports & active deals",
            "Remind me daily at 10 AM to follow up with Baner 3BHK leads",
        ]

        context_line = ctx_sug.get("greeting_context") or ""
        if ctx_sug.get("kill_switch_active"):
            welcome_text = (
                "Namaste! Main **PONDO AI** hoon.\n\n"
                "**Notice:** Emergency **AI Kill Switch** is currently **ACTIVE** in this workspace — "
                "all AI agents and scheduled tasks are paused. Use **Resume AI** whenever you're ready to run tasks again."
            )
        elif ctx_sug.get("based_on_previous_tasks") and context_line:
            welcome_text = (
                "Namaste! Main **PONDO AI** hoon.\n\n"
                f"{context_line}\n\n"
                "Aap niche suggestions mein se choose kar sakte hain ya mujhe koi naya task, "
                "scheduled follow-up, ya customer chat instruction de sakte hain!"
            )
        else:
            welcome_text = (
                "Namaste! Main **PONDO AI** hoon.\n\n"
                "Aap mujhse kisi bhi customer se baat karne, deal negotiate karne, "
                "**11 AM ya kisi bhi time ke liye task/reminder schedule karne**, "
                "ya property options & CRM reports dekhne ke liye bol sakte hain!"
            )

        first_msg = Message(
            id=f"msg-{uuid.uuid4().hex[:6]}",
            role=MessageRole.AGENT,
            content=welcome_text,
            timestamp=datetime.now(timezone.utc),
            metadata={
                "initial_greeting": True,
                "suggestions": dyn_suggestions,
            },
        )

        conv = Conversation(
            id=cid,
            tenant_id=tenant_id,
            messages=[first_msg],
            status=ConversationStatus.ACTIVE,
        )

        self._conversations[cid] = conv
        self._context_store[cid] = {
            "customer_profile": {
                "name": "Gaurav Kulkarni",
                "phone": "+91-9823012345",
            },
            "matched_properties": [],
        }
        self._persist_session(conv, self._context_store[cid])

        activity_logger.log(
            ActivityLog(
                id=f"act-{uuid.uuid4().hex[:6]}",
                tenant_id=tenant_id,
                actor="System",
                action="CONVERSATION_STARTED",
                details={"conversation_id": str(cid)},
            )
        )
        event_bus.publish("CONVERSATION_STARTED", {"conversation_id": str(cid)})

        return conv

    def get_conversation(
        self, conversation_id: ConversationId, tenant_id: Optional[TenantId] = None
    ) -> Optional[Conversation]:
        conv = self._conversations.get(conversation_id)
        if conv is not None:
            if tenant_id and str(conv.tenant_id) != str(tenant_id):
                return None
            return conv
        return self._load_session_from_db(
            str(conversation_id), tenant_id=str(tenant_id) if tenant_id else None
        )

    def process_message(
        self,
        conversation_id: ConversationId,
        message_text: str,
        tenant_id: Optional[TenantId] = None,
    ) -> dict[str, Any]:
        """Process incoming user prompt, invoke WhatsApp Commander or SalesAgent, update CRM lead and audit log."""
        conv = self.get_conversation(conversation_id, tenant_id=tenant_id)
        if not conv:
            conv = self.start_conversation(tenant_id=tenant_id or DEMO_TENANT_ID)
            conversation_id = conv.id
        elif tenant_id and conv.tenant_id == DEMO_TENANT_ID and tenant_id != DEMO_TENANT_ID:
            conv.tenant_id = tenant_id

        # Record User message
        user_msg = Message(
            id=f"msg-{uuid.uuid4().hex[:6]}",
            role=MessageRole.USER,
            content=message_text,
            timestamp=datetime.now(timezone.utc),
        )
        conv.messages.append(user_msg)

        ctx_data = self._context_store.setdefault(conversation_id, {})
        history = [
            {"role": m.role.value, "content": m.content}
            for m in conv.messages[-6:]
        ]

        start_time = datetime.now(timezone.utc)
        from core.kill_switch import is_kill_switch_active, looks_like_kill_switch_command
        from agents.whatsapp_commander import execute_whatsapp_command

        ks_cmd = looks_like_kill_switch_command(message_text)
        response = execute_whatsapp_command(
            workspace_id=str(conv.tenant_id),
            message_text=message_text,
            history=history,
            ctx_data=ctx_data,
        )
        if response is None and ks_cmd is None:
            if is_kill_switch_active(None, str(conv.tenant_id)):
                from agents.base import AgentResponse

                response = AgentResponse(
                    message=(
                        "AI Kill Switch is currently ACTIVE in this workspace — every AI agent and autonomous task is paused. "
                        "Use the **Resume AI** button in the top bar (or say *\"deactivate kill switch\"*) whenever you want AI active again."
                    ),
                    actions_taken=["blocked_by_kill_switch"],
                    suggestions=["Deactivate kill switch"],
                    metadata={"kill_switch_active": True},
                )
            else:
                agent_ctx = AgentContext(
                    tenant_id=conv.tenant_id,
                    conversation_id=conversation_id,
                    customer_profile=ctx_data.get("customer_profile", {}),
                    conversation_history=history,
                    business_context={
                        "last_matched_properties": ctx_data.get("matched_properties", []),
                    },
                )

                # Invoke SalesAgent for buyer discovery / EMI / site visits
                agent = agent_registry.get(AgentId("agent-sales-001"))
                response = agent.process_message(message_text, agent_ctx)
        elapsed_ms = (datetime.now(timezone.utc) - start_time).total_seconds() * 1000

        # Cache matched properties in context
        if response.properties:
            ctx_data["matched_properties"] = response.properties

        # Handle CRM Lead creation or update
        associated_lead: Optional[Lead] = None
        if response.lead_update:
            if not conv.lead_id:
                # Create lead
                lead_data = dict(response.lead_update)
                new_lead = lead_service.create_lead(conv.tenant_id, lead_data)
                conv.lead_id = new_lead.id
                associated_lead = new_lead
                ctx_data["customer_profile"]["lead_id"] = str(new_lead.id)
            else:
                associated_lead = lead_service.update_lead(conv.lead_id, response.lead_update)

        # Record Agent response message
        agent_msg = Message(
            id=f"msg-{uuid.uuid4().hex[:6]}",
            role=MessageRole.AGENT,
            content=response.message,
            timestamp=datetime.now(timezone.utc),
            metadata={
                "properties": response.properties,
                "suggestions": response.suggestions,
                "actions_taken": response.actions_taken,
                "metadata": response.metadata,
                "lead_id": str(conv.lead_id) if conv.lead_id else None,
            },
        )
        conv.messages.append(agent_msg)
        self._persist_session(conv, ctx_data)

        # Log activity
        activity_logger.log(
            ActivityLog(
                id=f"act-{uuid.uuid4().hex[:6]}",
                tenant_id=conv.tenant_id,
                actor="SalesAgent",
                action="MESSAGE_PROCESSED",
                details={
                    "conversation_id": str(conversation_id),
                    "actions": response.actions_taken,
                    "lead_id": str(conv.lead_id) if conv.lead_id else None,
                },
                duration_ms=round(elapsed_ms, 1),
            )
        )

        return {
            "conversation_id": str(conversation_id),
            "agent_response": {
                "message": response.message,
                "properties": response.properties,
                "actions_taken": response.actions_taken,
                "suggestions": response.suggestions,
                "lead_update": response.lead_update,
                "metadata": response.metadata,
            },
            "lead": associated_lead.model_dump(mode="json") if associated_lead else None,
            "conversation": conv.model_dump(mode="json"),
        }


# Singleton instance
conversation_service = ConversationService()
