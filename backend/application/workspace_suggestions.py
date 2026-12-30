"""Workspace Contextual Suggestions — recommends next actions from previous tasks on entry."""

from __future__ import annotations

from typing import Any

from sqlalchemy import desc, select

from core.kill_switch import is_kill_switch_active
from db.base import open_session
from db.models import (
    ChatSession,
    WhatsAppConnection,
    WhatsAppConversation,
    WhatsAppCustomer,
    WhatsAppDeal,
    WhatsAppScheduledTask,
)


def get_workspace_suggestions(workspace_id: str) -> dict[str, Any]:
    """Build dynamic next-step suggestions for the workspace based on previous tasks, deals, and reports."""
    db = open_session()
    if db is None:
        return {
            "workspace_id": workspace_id,
            "kill_switch_active": False,
            "based_on_previous_tasks": False,
            "greeting_context": "Ready to help you manage customers, negotiate deals, and schedule tasks.",
            "suggestions": [
                {
                    "id": "sug-connect",
                    "title": "Connect your WhatsApp number",
                    "subtitle": "Link WhatsApp via QR / 8-digit code so your AI can message clients.",
                    "category": "setup",
                    "prompt": "Check my WhatsApp status",
                    "target_view": "connectors",
                    "chat_id": None,
                },
                {
                    "id": "sug-neg",
                    "title": "Schedule an 11 AM negotiation",
                    "subtitle": "Let PONDO open, adapt tone, and negotiate within your floor price.",
                    "category": "task",
                    "prompt": "Negotiate with +919822001122 at 11 a.m. asking 1.2 Cr target 1.12 Cr floor 1.05 Cr",
                    "target_view": "chat",
                    "chat_id": None,
                },
            ],
        }

    try:
        ks_active = is_kill_switch_active(db, workspace_id)
        suggestions: list[dict[str, Any]] = []
        context_notes: list[str] = []

        if ks_active:
            suggestions.append(
                {
                    "id": "sug-ks-active",
                    "title": "AI Kill Switch is ACTIVE — resume when ready",
                    "subtitle": "All AI agents, schedules, and WhatsApp automations are halted across every condition.",
                    "category": "safety",
                    "prompt": "Deactivate kill switch",
                    "target_view": "automations",
                    "chat_id": None,
                }
            )
            context_notes.append("AI Kill Switch is currently ON — all autonomous tasks are stopped")

        # 1. Previous scheduled tasks / self-reminders
        scheds = list(
            db.scalars(
                select(WhatsAppScheduledTask)
                .where(WhatsAppScheduledTask.workspace_id == workspace_id)
                .order_by(desc(WhatsAppScheduledTask.updated_at))
                .limit(5)
            )
        )
        scheduled_live = [s for s in scheds if s.status == "scheduled"]
        if scheduled_live:
            top_s = scheduled_live[0]
            cname = top_s.customer_name or f"+{top_s.customer_phone}"
            when_str = top_s.run_at_time_str or top_s.schedule_mode
            suggestions.append(
                {
                    "id": f"sug-sched-{top_s.id}",
                    "title": f"Upcoming task: {top_s.title}",
                    "subtitle": f"{cname} · scheduled ({when_str}, {top_s.schedule_mode}) — check progress or adjust timing.",
                    "category": "schedule",
                    "prompt": "Show my scheduled tasks",
                    "target_view": "automations",
                    "chat_id": None,
                }
            )
            context_notes.append(f"{len(scheduled_live)} scheduled task(s) queued (e.g. {top_s.title})")

        # 2. Active / Agreed / Paused deals from previous work
        deals_list = list(
            db.scalars(
                select(WhatsAppDeal)
                .where(WhatsAppDeal.workspace_id == workspace_id)
                .order_by(desc(WhatsAppDeal.updated_at))
                .limit(5)
            )
        )
        from application.lead_summary import restrictions, phone_key
        blocked, _ = restrictions(db, workspace_id, {phone_key(d.customer_phone) for d in deals_list})
        for d in deals_list[:2]:
            if blocked[phone_key(d.customer_phone)]:
                continue
            cname = d.customer_name or f"+{d.customer_phone}"
            if d.status in ("negotiating", "pending"):
                suggestions.append(
                    {
                        "id": f"sug-deal-{d.id}",
                        "title": f"Continue '{d.title}' negotiation with {cname}",
                        "subtitle": (
                            f"Latest buyer offer: ₹{d.current_offer:,} — check replies or update your floor/target."
                            if d.current_offer
                            else f"Asking ₹{d.asking_price:,} · review outreach or ask PONDO to follow up."
                        ),
                        "category": "deal",
                        "prompt": f"Check how {d.customer_name or d.customer_phone}'s deal is going",
                        "target_view": "whatsapp-inbox",
                        "chat_id": None,
                    }
                )
                context_notes.append(f"active deal '{d.title}' with {cname}")
            elif d.status == "agreed":
                suggestions.append(
                    {
                        "id": f"sug-deal-won-{d.id}",
                        "title": f"Finalize agreed deal: {d.title} ({cname})",
                        "subtitle": f"Buyer agreed — confirm paperwork and closing timeline with {cname}.",
                        "category": "deal",
                        "prompt": f"Check how {d.customer_name or d.customer_phone}'s deal is going",
                        "target_view": "whatsapp-inbox",
                        "chat_id": None,
                    }
                )
                context_notes.append(f"agreed deal '{d.title}' ready to close")

        # 3. Customer Reports & Handled Conversations (from Customer Intelligence Reports)
        customers = list(
            db.scalars(
                select(WhatsAppCustomer)
                .where(WhatsAppCustomer.workspace_id == workspace_id)
                .order_by(desc(WhatsAppCustomer.last_seen_at))
                .limit(5)
            )
        )
        blocked, _ = restrictions(db, workspace_id, {phone_key(c.phone) for c in customers})
        for c in customers[:2]:
            if blocked[phone_key(c.phone)]:
                continue
            rep = (c.extra_data or {}).get("report")
            if isinstance(rep, dict) and rep.get("owner_suggestion"):
                suggestions.append(
                    {
                        "id": f"sug-rep-{c.id}",
                        "title": f"Customer step for {rep.get('customer_name') or c.phone}: {rep.get('detected_intent', 'Follow-up')}",
                        "subtitle": str(rep["owner_suggestion"])[:150],
                        "category": "report",
                        "prompt": f"Check my WhatsApp customer reports & deals for {rep.get('customer_name') or c.phone}",
                        "target_view": "whatsapp-inbox",
                        "chat_id": None,
                    }
                )
                break

        # 4. Human-handoff conversations waiting for operator reply
        handoff_conv = db.scalar(
            select(WhatsAppConversation)
            .where(
                WhatsAppConversation.workspace_id == workspace_id,
                WhatsAppConversation.status == "human_handling",
            )
            .order_by(desc(WhatsAppConversation.updated_at))
        )
        if handoff_conv:
            suggestions.append(
                {
                    "id": f"sug-handoff-{handoff_conv.id}",
                    "title": "Review a human handoff in Inbox",
                    "subtitle": f"Preview: {handoff_conv.last_message_preview or 'Review the conversation and restrictions.'}",
                    "category": "inbox",
                    "prompt": "Check my WhatsApp messages",
                    "target_view": "whatsapp-inbox",
                    "chat_id": None,
                }
            )
            context_notes.append("a WhatsApp customer is waiting in Human Handoff")

        # 5. Most recent real previous Web Chat task
        last_chat = db.scalar(
            select(ChatSession)
            .where(ChatSession.workspace_id == workspace_id, ChatSession.message_count > 1)
            .order_by(desc(ChatSession.updated_at))
        )
        if last_chat:
            suggestions.append(
                {
                    "id": f"sug-chat-{last_chat.id}",
                    "title": f"Resume previous chat: {last_chat.title}",
                    "subtitle": last_chat.preview or "Open PONDO Chat right where you left off.",
                    "category": "chat",
                    "prompt": "",
                    "target_view": "chat",
                    "chat_id": last_chat.id,
                }
            )

        conn = db.scalar(
            select(WhatsAppConnection).where(WhatsAppConnection.workspace_id == workspace_id)
        )
        based_on_previous = bool(context_notes or last_chat or customers or deals_list or scheds)
        from db.whatsapp import Batch
        if db.scalar(select(Batch.id).where(Batch.workspace_id == workspace_id,
                                             Batch.started_at.is_not(None)).limit(1)):
            suggestions.insert(1 if ks_active else 0, {
                "id": "bulk-results", "title": "Review bulk results",
                "subtitle": "Check a contact, a group or the entire campaign.",
                "category": "reports", "prompt": "Latest bulk report",
                "target_view": "whatsapp", "chat_id": None,
            })

        if not suggestions:
            if not conn or conn.status != "connected":
                suggestions.append(
                    {
                        "id": "sug-connect-wa",
                        "title": "Connect your WhatsApp number first",
                        "subtitle": "Scan QR or use 8-digit pairing code in Connectors so AI agents can talk from your number.",
                        "category": "setup",
                        "prompt": "Check my WhatsApp status",
                        "target_view": "connectors",
                        "chat_id": None,
                    }
                )
            suggestions.extend(
                [
                    {
                        "id": "sug-start-neg",
                        "title": "Order PONDO to negotiate or schedule at 11 AM",
                        "subtitle": "Try: 'Negotiate with +919822001122 at 11 a.m. asking 1.2 Cr floor 1.05 Cr'",
                        "category": "task",
                        "prompt": "Negotiate with +919822001122 at 11 a.m. asking 1.2 Cr target 1.12 Cr floor 1.05 Cr",
                        "target_view": "chat",
                        "chat_id": None,
                    },
                    {
                        "id": "sug-build-agent",
                        "title": "Review or build an AI Agent",
                        "subtitle": "Configure personality, instructions, and negotiation permissions.",
                        "category": "agent",
                        "prompt": "Help me configure an AI agent",
                        "target_view": "agents",
                        "chat_id": None,
                    },
                ]
            )
            greeting_context = "Welcome! You can connect WhatsApp, assign your AI agent, or schedule tasks right from here."
        elif context_notes:
            greeting_context = (
                "Based on your previous activity (" + "; ".join(context_notes[:2]) + "), here is what you can do next:"
            )
        else:
            greeting_context = "Welcome back! Pick up your previous chat or review your customer reports below."

        return {
            "workspace_id": workspace_id,
            "kill_switch_active": ks_active,
            "based_on_previous_tasks": based_on_previous,
            "greeting_context": greeting_context,
            "suggestions": suggestions[:5],
        }
    finally:
        db.close()
