"""Global Emergency AI Kill Switch — stops every agent and task across all conditions."""

from __future__ import annotations

import logging
import re
import threading
import uuid
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from db.base import open_session, utcnow
from db.models import (
    Agent,
    AuthAuditLog,
    ChatSession,
    WhatsAppConnection,
    WhatsAppConversation,
    WhatsAppDeal,
    WhatsAppScheduledTask,
    Workspace,
)

logger = logging.getLogger(__name__)

_CACHE_LOCK = threading.Lock()
_ACTIVE_WORKSPACES: set[str] = set()

_KILL_CMD_RE = re.compile(
    r"(\b(?:activate|turn\s+on|trigger|press|hit|enable)\s+(?:the\s+)?(?:ai\s+)?kill\s*switch\b|"
    r"\bkill\s+switch\b|"
    r"\bkill\s+(?:all|every)\s+(?:ai|agent|agents|task|tasks)\b|"
    r"\bstop\s+(?:all|every)\s+(?:ai|agent|agents|task|tasks|automation)\b|"
    r"\bemergency\s+stop\b|"
    r"\bsab\s+(?:ai|agents?)\s+band\s+karo?\b)",
    re.IGNORECASE,
)

_RESUME_CMD_RE = re.compile(
    r"(\b(?:deactivate|turn\s+off|disable|release|reset)\s+(?:the\s+)?(?:ai\s+)?kill\s*switch\b|"
    r"\bresume\s+(?:all\s+)?ai\b)",
    re.IGNORECASE,
)


def looks_like_kill_switch_command(text: str) -> Optional[str]:
    """Return 'activate' or 'deactivate' if user explicitly issued an emergency stop/resume command."""
    if not text:
        return None
    if _RESUME_CMD_RE.search(text):
        return "deactivate"
    if _KILL_CMD_RE.search(text):
        return "activate"
    return None


def is_kill_switch_active(db: Optional[Session], workspace_id: str) -> bool:
    """Return True when the AI Kill Switch is active for this workspace."""
    if not workspace_id:
        return False

    owns_session = False
    session = db
    if session is None:
        session = open_session()
        owns_session = session is not None

    if session is not None:
        try:
            ws = session.get(Workspace, workspace_id)
            active = bool(ws and getattr(ws, "ai_kill_switch", False))
            with _CACHE_LOCK:
                if active:
                    _ACTIVE_WORKSPACES.add(workspace_id)
                else:
                    _ACTIVE_WORKSPACES.discard(workspace_id)
            return active
        finally:
            if owns_session:
                session.close()

    with _CACHE_LOCK:
        return workspace_id in _ACTIVE_WORKSPACES


def get_kill_switch_status(db: Session, workspace_id: str) -> dict[str, Any]:
    """Return complete kill-switch state and workspace task/agent counters."""
    ws = db.get(Workspace, workspace_id)
    active = bool(ws and getattr(ws, "ai_kill_switch", False))
    with _CACHE_LOCK:
        if active:
            _ACTIVE_WORKSPACES.add(workspace_id)
        else:
            _ACTIVE_WORKSPACES.discard(workspace_id)

    active_agents = db.scalar(
        select(func.count()).where(Agent.workspace_id == workspace_id, Agent.status == "active")
    ) or 0
    paused_agents = db.scalar(
        select(func.count()).where(Agent.workspace_id == workspace_id, Agent.status == "paused")
    ) or 0
    scheduled_tasks = db.scalar(
        select(func.count()).where(
            WhatsAppScheduledTask.workspace_id == workspace_id,
            WhatsAppScheduledTask.status == "scheduled",
        )
    ) or 0
    active_deals = db.scalar(
        select(func.count()).where(
            WhatsAppDeal.workspace_id == workspace_id,
            WhatsAppDeal.status.in_(["pending", "negotiating"]),
        )
    ) or 0

    return {
        "workspace_id": workspace_id,
        "active": active,
        "activated_at": ws.ai_kill_switch_at.isoformat() if ws and ws.ai_kill_switch_at else None,
        "activated_by": ws.ai_kill_switch_by if ws else None,
        "reason": (ws.ai_kill_switch_reason or "") if ws else "",
        "active_agents": int(active_agents),
        "paused_agents": int(paused_agents),
        "scheduled_tasks": int(scheduled_tasks),
        "active_deals": int(active_deals),
    }


def activate_kill_switch(
    db: Optional[Session],
    workspace_id: str,
    *,
    user_id: Optional[str] = None,
    reason: str = "Emergency AI Kill Switch activated by user",
) -> dict[str, Any]:
    """Atomically halt every AI agent, task, schedule, conversation, deal, and draft in the workspace."""
    now = utcnow()
    owns_session = False
    session = db
    if session is None:
        session = open_session()
        owns_session = session is not None

    agents_killed = 0
    tasks_killed = 0
    deals_paused = 0
    conversations_paused = 0
    drafts_cleared = 0

    try:
        if session is not None:
            ws = session.get(Workspace, workspace_id)
            if ws is None:
                raise ValueError(f"Workspace '{workspace_id}' not found.")

            ws.ai_kill_switch = True
            ws.ai_kill_switch_at = now
            ws.ai_kill_switch_by = user_id
            ws.ai_kill_switch_reason = (reason or "Emergency AI Kill Switch activated")[:300]

            # 1. Pause ALL active AI agents in this workspace
            active_agents = list(
                session.scalars(
                    select(Agent).where(Agent.workspace_id == workspace_id, Agent.status == "active")
                )
            )
            for ag in active_agents:
                ag.status = "paused"
                agents_killed += 1

            # 2. Cancel ALL scheduled / pending / running / awaiting_review tasks & pending follow-up reviews
            live_tasks = list(
                session.scalars(
                    select(WhatsAppScheduledTask).where(
                        WhatsAppScheduledTask.workspace_id == workspace_id,
                        WhatsAppScheduledTask.status.in_(["scheduled", "pending", "running", "awaiting_review"]),
                    )
                )
            )
            for t in live_tasks:
                t.status = "cancelled"
                t.last_error = "Killed by Emergency AI Kill Switch"
                t.last_result = "Stopped immediately by AI Kill Switch."
                t.updated_at = now
                tasks_killed += 1

            from db.whatsapp import FollowUp
            pending_reviews = list(
                session.scalars(
                    select(FollowUp).where(
                        FollowUp.workspace_id == workspace_id,
                        FollowUp.state == "pending",
                    )
                )
            )
            for rev in pending_reviews:
                rev.state = "cancelled"
                rev.reason = "Cancelled by Emergency AI Kill Switch."
                rev.decided_at = now

            # 3. Pause WhatsApp Connection automation & ALL active AI conversations
            conns = list(
                session.scalars(
                    select(WhatsAppConnection).where(WhatsAppConnection.workspace_id == workspace_id)
                )
            )
            for conn in conns:
                if not conn.automation_paused:
                    conn.automation_paused = True
                    detail = (conn.status_details or "").strip()
                    if not detail.startswith("[KS]"):
                        conn.status_details = f"[KS]{detail}"[:255]

            ai_convs = list(
                session.scalars(
                    select(WhatsAppConversation).where(
                        WhatsAppConversation.workspace_id == workspace_id,
                        WhatsAppConversation.status.in_(["active"]),
                    )
                )
            )
            for conv in ai_convs:
                conv.handler_type = "kill_switch"
                conv.status = "paused"
                conv.updated_at = now
                conversations_paused += 1

            # 4. Pause ALL pending / negotiating deals
            open_deals = list(
                session.scalars(
                    select(WhatsAppDeal).where(
                        WhatsAppDeal.workspace_id == workspace_id,
                        WhatsAppDeal.status.in_(["pending", "negotiating"]),
                    )
                )
            )
            for d in open_deals:
                d.status = "paused"
                d.last_note = "Halted immediately by Emergency AI Kill Switch."
                d.updated_at = now
                deals_paused += 1

            # 5. Clear all pending multi-turn Web Chat drafts stored in DB
            chat_rows = list(
                session.scalars(select(ChatSession).where(ChatSession.workspace_id == workspace_id))
            )
            for row in chat_rows:
                ctx = dict(row.context_json or {})
                if "pending_wa_order" in ctx:
                    ctx.pop("pending_wa_order", None)
                    row.context_json = ctx
                    row.updated_at = now
                    drafts_cleared += 1

            session.add(
                AuthAuditLog(
                    id=f"aud-{uuid.uuid4().hex[:12]}",
                    workspace_id=workspace_id,
                    user_id=user_id,
                    event="ai_kill_switch_activated",
                    detail={
                        "reason": ws.ai_kill_switch_reason,
                        "agents_killed": agents_killed,
                        "tasks_killed": tasks_killed,
                        "conversations_paused": conversations_paused,
                        "deals_paused": deals_paused,
                        "drafts_cleared": drafts_cleared,
                    },
                    created_at=now,
                )
            )
            session.commit()

        # Also clear in-memory ConversationService pending drafts for this workspace
        try:
            from application.conversation_service import conversation_service

            for cid, ctx in list(conversation_service._context_store.items()):
                conv_obj = conversation_service._conversations.get(cid)
                if conv_obj and str(conv_obj.tenant_id) == str(workspace_id):
                    if "pending_wa_order" in ctx:
                        ctx.pop("pending_wa_order", None)
                        drafts_cleared += 1
        except Exception:
            pass

        with _CACHE_LOCK:
            _ACTIVE_WORKSPACES.add(workspace_id)

        status_payload = (
            get_kill_switch_status(session, workspace_id)
            if session is not None
            else {
                "workspace_id": workspace_id,
                "active": True,
                "activated_at": now.isoformat(),
                "activated_by": user_id,
                "reason": reason,
                "active_agents": 0,
                "paused_agents": agents_killed,
                "scheduled_tasks": 0,
                "active_deals": 0,
            }
        )
        return {
            **status_payload,
            "agents_killed": agents_killed,
            "tasks_killed": tasks_killed,
            "conversations_paused": conversations_paused,
            "deals_paused": deals_paused,
            "drafts_cleared": drafts_cleared,
        }
    finally:
        if owns_session and session is not None:
            session.close()


def deactivate_kill_switch(
    db: Optional[Session],
    workspace_id: str,
    *,
    user_id: Optional[str] = None,
) -> dict[str, Any]:
    """Release the AI Kill Switch so newly created/resumed tasks and agents can operate again."""
    now = utcnow()
    owns_session = False
    session = db
    if session is None:
        session = open_session()
        owns_session = session is not None

    try:
        if session is not None:
            ws = session.get(Workspace, workspace_id)
            if ws is not None:
                ws.ai_kill_switch = False
                ws.ai_kill_switch_reason = ""
            conns = list(
                session.scalars(
                    select(WhatsAppConnection).where(WhatsAppConnection.workspace_id == workspace_id)
                )
            )
            for conn in conns:
                # Only clear automation_paused if we know it was not paused manually prior
                # (keep automation_paused=True cleared on explicit kill-switch release? Safer:
                #  leave connections tagged via status_details when kill switch paused them).
                if (conn.status_details or "").startswith("[KS]"):
                    conn.automation_paused = False
                    conn.status_details = (conn.status_details or "")[4:].strip() or None
                else:
                    conn.automation_paused = False

            # Restore threads that were specifically paused by the kill switch (leave manual/human pauses untouched)
            ks_convs = list(
                session.scalars(
                    select(WhatsAppConversation).where(
                        WhatsAppConversation.workspace_id == workspace_id,
                        WhatsAppConversation.status == "paused",
                        WhatsAppConversation.handler_type == "kill_switch",
                    )
                )
            )
            for conv in ks_convs:
                conv.handler_type = "ai"
                conv.status = "active"
                conv.updated_at = now

            session.add(
                AuthAuditLog(
                    id=f"aud-{uuid.uuid4().hex[:12]}",
                    workspace_id=workspace_id,
                    user_id=user_id,
                    event="ai_kill_switch_deactivated",
                    detail={},
                    created_at=now,
                )
            )
            session.commit()

        with _CACHE_LOCK:
            _ACTIVE_WORKSPACES.discard(workspace_id)

        if session is not None:
            return get_kill_switch_status(session, workspace_id)
        return {
            "workspace_id": workspace_id,
            "active": False,
            "activated_at": None,
            "activated_by": None,
            "reason": "",
            "active_agents": 0,
            "paused_agents": 0,
            "scheduled_tasks": 0,
            "active_deals": 0,
        }
    finally:
        if owns_session and session is not None:
            session.close()
