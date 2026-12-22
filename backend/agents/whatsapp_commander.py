"""WhatsApp Agent Commander — executes owner orders from Web Chat on connected WhatsApp.

Allows a workspace owner to tell their AI agent directly inside Web Chat:
- "Negotiate with +919822001122 for Skyline 3BHK — asking 1.2 Cr, target 1.12 Cr, floor 1.05 Cr"
- "Check my WhatsApp messages / how is the deal with Rohan going?"
- "Message Rohan on WhatsApp that 1 covered parking is included"

Routes every outbound send through the workspace's active WhatsApp transport
(Personal WhatsApp Linked Device Bridge OR Official Meta Cloud API) and persists
all customers, threads, messages, and deals cleanly in SQLite/Postgres.
"""

from __future__ import annotations

import logging
import re
import uuid
from typing import Any, Optional

from sqlalchemy.orm import Session

from agents.base import AgentResponse
from ai.gemini_provider import gemini_provider
from db.base import open_session, utcnow
from db.models import (
    Agent,
    WhatsAppConnection,
    WhatsAppConversation,
    WhatsAppCustomer,
    WhatsAppDeal,
    WhatsAppMessage,
)

if False:  # Type-checking only; runtime import stays lazy to avoid circular cycle with execution_engine
    pass

logger = logging.getLogger(__name__)

_PHONE_RE = re.compile(r"(?:\+?\d[\d\-\s]{8,15}\d)")
_COMMAND_KEYWORDS_RE = re.compile(
    r"\b(whatsapp|negotiate|negotiation|deal|deals|inbox|client|reach out|talk to|"
    r"message\s+\+?\d|send\s+(?:a\s+)?(?:whatsapp|message)|check\s+(?:my\s+)?(?:whatsapp|chats|messages|reports?|schedules?)|"
    r"status\s+of|counter\s*offer|floor\s*price|schedule|scheduled|follow\s*up|coordinate|ask\s+them|"
    r"remind\w*|report\w*|baje|daily|tomorrow|again\s+and\s+again|every\s+\d+\s*(?:hours?|days?|mins?))\b",
    re.IGNORECASE,
)


# A planner classification cannot grant permission for an external action.
_OUTBOUND_REQUEST = re.compile(
    r"^(?:(?:hi|hey|pondo|please|pls|kindly|okay|ok|now|can you|could you|would you|i want you to|"
    r"tell (?:my |the )?agent to|help me|go ahead and)[, ]+)*"
    r"(?:send|message|text|whatsapp|ping|reply|tell|reach out|talk to|contact|ask|coordinate|"
    r"follow[ -]?up|schedule|remind|negotiate|start (?:a )?(?:deal|negotiation)|"
    r"order (?:my |the )?agent|update|change|lower|raise|close)\b|"
    r"\b(?:bhej do|bhejo|baat karo|negotiat(?:e|ion) karo)\b|भेज दो|भेजो|बात करो", re.I)
_DRAFT_REQUEST = re.compile(r"^(?:(?:can you|could you|please|help me|pls|kindly) )*(?:draft|write|compose|suggest|prepare a draft)\b", re.I)


def looks_like_whatsapp_command(message_text: str, *, has_pending: bool = False) -> bool:
    if has_pending:
        return True
    if not message_text:
        return False
    if _PHONE_RE.search(message_text):
        return True
    return bool(_COMMAND_KEYWORDS_RE.search(message_text))


def _normalize_phone(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    from connectors.whatsapp.phones import e164
    try:
        return e164(raw)
    except ValueError:
        return None


def _clean_digits(raw: Optional[str]) -> str:
    return "".join(c for c in str(raw or "") if c.isdigit())


def _parse_money_expr(text: str) -> Optional[int]:
    from connectors.whatsapp import deals

    return deals.extract_offer_amount(text, asking_price=10_000_000)


def _extract_labeled_price(text: str, labels: tuple[str, ...]) -> Optional[int]:
    from connectors.whatsapp import deals

    label_pat = "|".join(re.escape(l) for l in labels)
    m = re.search(
        rf"(?:{label_pat})\s*(?:is|at|of|:|=|price)?\s*₹?\s*(\d+(?:\.\d+)?)\s*(crores?|cr|lakhs?|lacs?|l|k|thousand)?",
        text,
        re.IGNORECASE,
    )
    if not m:
        return None
    snippet = f"{m.group(1)} {m.group(2) or ''}".strip()
    return deals.extract_offer_amount(snippet, asking_price=10_000_000)


def _format_money(amount: Optional[int], currency: str = "INR") -> str:
    if amount is None:
        return "—"
    if (currency or "INR").upper() == "INR":
        if amount >= 10_000_000:
            return f"₹{amount / 10_000_000:.2f} Cr"
        if amount >= 100_000:
            return f"₹{amount / 100_000:.2f} L"
        return f"₹{amount:,}"
    return f"{currency} {amount:,}"


def _fallback_parse_command(
    text: str, pending: Optional[dict[str, Any]] = None
) -> dict[str, Any]:
    from connectors.whatsapp import scheduler

    lower = text.lower()
    phone_match = _PHONE_RE.search(text)
    phone = _normalize_phone(phone_match.group(0)) if phone_match else None

    asking = _extract_labeled_price(text, ("asking", "ask", "list", "price", "quoted", "rate"))
    target = _extract_labeled_price(text, ("target", "goal", "aim"))
    floor = _extract_labeled_price(text, ("floor", "minimum", "min", "lowest", "bottom"))
    parsed_sched = scheduler.parse_schedule_expression(text)

    if pending:
        merged = dict(pending)
        if merged.get("action") == "SEND_WHATSAPP_MESSAGE" and not phone:
            explicit = re.fullmatch(r"(?:say(?:ing)?|send|message|text)\s+(.+)", text.strip(), re.I)
            if explicit:
                merged["message_to_send"] = explicit[1].strip()
        if phone:
            merged["customer_phone"] = phone
        if asking:
            merged["asking_price"] = asking
        if target:
            merged["target_price"] = target
        if floor:
            merged["floor_price"] = floor
        if parsed_sched and not merged.get("schedule_time_text"):
            merged["schedule_time_text"] = text.strip()
            merged["recurrence"] = parsed_sched["schedule_mode"]
            merged["interval_minutes"] = parsed_sched["interval_minutes"]
            merged["max_runs"] = parsed_sched["max_runs"]
        if not merged.get("action") or merged.get("action") == "NONE":
            merged["action"] = "NEGOTIATE_DEAL"
        return merged

    if re.search(r"\b(show|list|view|check)\b", lower) and re.search(r"\b(schedules?|scheduled|reminders?|automations?)\b", lower) and not phone:
        action = "VIEW_SCHEDULES"
    elif re.search(r"\b(check|show|status|what happened|replies|messages|inbox|summary|how is|reports?|report)\b", lower) and not re.search(r"\b(negotiate|send|tell|message|ask|schedule|remind)\b", lower):
        action = "CHECK_WHATSAPP"
    elif re.search(r"\b(update|change|lower|raise|close)\b", lower) and re.search(r"\b(deal|target|floor|asking)\b", lower):
        action = "UPDATE_DEAL"
    elif re.search(r"\b(negotiate|deal|close deal|bargain)\b", lower):
        action = "NEGOTIATE_DEAL"
    elif re.search(r"\b(task|ask\b|schedule|follow\s*up|remind\w*|coordinate|agent\s+(?:on\s+whatsapp\s+)?to\s+confirm)\b", lower) and (phone or parsed_sched or re.search(r"\b(client|whatsapp|with|them|him|her|lead)\b", lower)):
        action = "CUSTOM_TASK"
    elif phone or re.search(r"\b(send|tell|reply|message|text|ping)\b", lower):
        action = "SEND_WHATSAPP_MESSAGE"
    else:
        action = "NONE"

    # Extract explicit "saying ..." / ": ..." message body
    msg_to_send = None
    m_msg = re.search(r"\b(?:saying|say)\s+[\"']?(.+?)[\"']?$", text, re.IGNORECASE)
    if not m_msg:
        m_msg = re.search(r"(?:\bthat|:)\s+[\"']?(.+?)[\"']?$", text, re.IGNORECASE)
    if action == "SEND_WHATSAPP_MESSAGE" and m_msg:
        msg_to_send = m_msg.group(1).strip()

    # Best-effort deal title extraction
    deal_title = None
    m_title = re.search(r"(?:for|about|on|property)\s+([A-Za-z0-9 #\-\/]{3,60}?)(?:\s*(?:,|—|-|\basking\b|\btarget\b|\bfloor\b|\bprice\b|\bat\b|\bon whatsapp\b|$))", text, re.IGNORECASE)
    if m_title:
        candidate = m_title.group(1).strip()
        if not candidate.lower().startswith(("whatsapp", "the ", "a ")):
            deal_title = candidate

    return {
        "action": action,
        "customer_phone": phone,
        "customer_name": None,
        "deal_title": deal_title,
        "task_goal": text.strip() if action == "CUSTOM_TASK" else None,
        "schedule_time_text": text.strip() if parsed_sched else None,
        "recurrence": parsed_sched["schedule_mode"] if parsed_sched else None,
        "interval_minutes": parsed_sched["interval_minutes"] if parsed_sched else None,
        "max_runs": parsed_sched["max_runs"] if parsed_sched else None,
        "asking_price": asking,
        "target_price": target,
        "floor_price": floor,
        "terms": None,
        "message_to_send": msg_to_send,
        "use_template": False,
        "clarification_question": None,
    }


def _find_negotiation_agent(db: Session, workspace_id: str, conn: Optional[WhatsAppConnection]) -> Optional[Agent]:
    agents = (
        db.query(Agent)
        .filter_by(workspace_id=workspace_id, status="active")
        .order_by(Agent.updated_at.desc())
        .all()
    )
    for ag in agents:
        if "negotiation" in (ag.capabilities or []):
            return ag
    if conn and conn.agent_id:
        ag = db.get(Agent, conn.agent_id)
        if ag and ag.status == "active":
            return ag
    return None


def _resolve_customer_by_name_or_phone(
    db: Session,
    workspace_id: str,
    *,
    phone: Optional[str],
    name: Optional[str],
) -> tuple[Optional[str], Optional[str]]:
    norm = _normalize_phone(phone)
    if norm:
        cust = (
            db.query(WhatsAppCustomer)
            .filter_by(workspace_id=workspace_id, phone=_clean_digits(norm))
            .first()
        )
        return norm, (name or (cust.name if cust and cust.name else None))

    if name and name.strip():
        needle = name.strip().lower()
        custs = db.query(WhatsAppCustomer).filter_by(workspace_id=workspace_id).all()
        matches = [c for c in custs if c.name and c.name.strip().lower() == needle]
        if len(matches) == 1:
            return _normalize_phone("+" + matches[0].phone.lstrip("+")), matches[0].name
    return None, name


def execute_whatsapp_command(
    *,
    workspace_id: str,
    message_text: str,
    history: list[dict[str, Any]],
    ctx_data: dict[str, Any],
) -> Optional[AgentResponse]:
    """Run an owner-directed WhatsApp check, custom follow-up task, direct message, or autonomous deal negotiation."""
    from core.kill_switch import (
        activate_kill_switch,
        deactivate_kill_switch,
        is_kill_switch_active,
        looks_like_kill_switch_command,
    )

    def awaiting_review(review_id):
        ctx_data.pop("pending_wa_order", None)
        return AgentResponse(message="No message sent. Open WhatsApp Inbox → Review messages to check the number and approve or reject the proposed text.",
            actions_taken=["proposed_whatsapp_followup"], metadata={"whatsapp_action": "REVIEW", "review_id": review_id})

    # A negative instruction overrides both pending drafts and model routing.
    text = " ".join((message_text or "").casefold().replace("’", "'").split())
    if re.search(
        r"\b(?:do not|don'?t|never|must not|should not|shouldn'?t|please stop|avoid|cancel)\s+"
        r"(?:[a-z]+\s+){0,3}(?:send\w*|whatsapp|messag\w*|text\w*|contact\w*|follow[ -]?up|reach out|ping\w*|schedul\w*)\b|"
        r"\b(?:no sending|no outreach|draft only|mat (?:bhej\w*|kar\w*)|nahi bhej\w*)\b|मत भेज", text
    ):
        ctx_data.pop("pending_wa_order", None)
        return AgentResponse(message="No message sent or scheduled. I cleared the draft.",
            actions_taken=["cancelled_whatsapp_draft"], metadata={"whatsapp_action": "CANCELLED"})
    if re.search(r"(?<!\d)\+?\d{7,}\.\d+", text):
        return AgentResponse(message="Please enter the full international phone number without decimals.",
            actions_taken=["invalid_phone"], metadata={"whatsapp_action": "INVALID_PHONE"})

    ks_cmd = looks_like_kill_switch_command(message_text)
    if ks_cmd == "activate":
        res = activate_kill_switch(None, workspace_id, reason="Triggered via PONDO Chat order")
        ctx_data.pop("pending_wa_order", None)
        return AgentResponse(
            message=(
                "**Emergency AI Kill Switch ACTIVATED.**\n\n"
                f"Every AI agent and task in your workspace has been halted immediately:\n"
                f"- **Agents paused:** {res['agents_killed']}\n"
                f"- **Scheduled tasks / self-reminders cancelled:** {res['tasks_killed']}\n"
                f"- **Active deals paused:** {res['deals_paused']}\n"
                f"- **WhatsApp conversations paused:** {res['conversations_paused']}\n\n"
                "No autonomous AI replies, negotiations, or scheduled follow-ups will fire until you release the Kill Switch."
            ),
            actions_taken=["ai_kill_switch_activated"],
            suggestions=["Deactivate kill switch", "Check my WhatsApp customer reports & deals"],
            metadata={"whatsapp_action": "KILL_SWITCH_ACTIVATED", "kill_switch": res},
        )
    if ks_cmd == "deactivate":
        res = deactivate_kill_switch(None, workspace_id)
        return AgentResponse(
            message=(
                "**AI Kill Switch Deactivated.** WhatsApp automation flag has been re-enabled so new tasks you give me can run cleanly. "
                "Previously halted deals and cancelled schedules stay safely stopped unless you re-schedule or resume them manually."
            ),
            actions_taken=["ai_kill_switch_deactivated"],
            metadata={"whatsapp_action": "KILL_SWITCH_DEACTIVATED", "kill_switch": res},
        )

    pending = ctx_data.get("pending_wa_order")
    if pending and re.match(r"^\s*(cancel|stop|never\s*mind|leave\s*it|chhod\s*do|band\s*karo|ruko)\b", message_text or "", re.IGNORECASE):
        ctx_data.pop("pending_wa_order", None)
        return AgentResponse(
            message="Bilkul, koi problem nahi — maine yeh task draft cancel kar diya hai. Jab bhi koi naya task ya deal start karni ho, bas bata dijiyega!",
            actions_taken=["cancelled_pending_wa_order"],
            metadata={"whatsapp_action": "CANCELLED"},
        )

    from agents.chat_activity import asks_status
    if asks_status(message_text):
        return AgentResponse(message="No message was sent by this check. Open the original chat to verify its status.", metadata={"send_status": "unverified"})

    if _DRAFT_REQUEST.search(text) and (pending or looks_like_whatsapp_command(message_text)):
        body = _fallback_parse_command(message_text).get("message_to_send")
        return AgentResponse(message=("Draft only. Nothing sent.\n\n> " + body if body else
                              "Nothing sent. What would you like the draft to say?"),
                             metadata={"whatsapp_action": "DRAFT"})
    if pending and _PHONE_RE.search(text):
        if not re.fullmatch(r"(?:(?:to|on|number|phone|send to|their number is|the number is)[: ]+)?"
                            r"\+?\d[\d -]{8,15}\d[.!]?", text) or pending.get("customer_phone"):
            return AgentResponse(message="No message sent. Please give just the missing number, or cancel the draft before changing recipients.",
                                 metadata={"whatsapp_action": "DRAFT", "pending": True})
    if pending:
        # Don't hand an unrelated turn to a planner which can complete and
        # dispatch an old order, especially after the bridge reconnects.
        details = _fallback_parse_command(message_text, pending=pending)
        continuation = re.fullmatch(r"(?:go ahead|proceed|resume|continue)", text)
        if details == pending and not continuation:
            if not looks_like_whatsapp_command(message_text):
                return None
            return AgentResponse(
                message="There’s an unfinished WhatsApp request. Please provide the missing details or cancel the draft before starting another.",
                metadata={"whatsapp_action": "DRAFT", "pending": True},
            )

    if not looks_like_whatsapp_command(message_text, has_pending=bool(pending)):
        return None

    if is_kill_switch_active(None, workspace_id):
        ctx_data.pop("pending_wa_order", None)
        return AgentResponse(
            message=(
                "The **AI Kill Switch is currently ON**, so every AI agent and WhatsApp task in this workspace is halted. "
                "Click **Resume AI** in the top bar (or tell me *\"deactivate kill switch\"*) before assigning new WhatsApp or negotiation tasks."
            ),
            actions_taken=["blocked_by_kill_switch"],
            suggestions=["Deactivate kill switch"],
            metadata={"whatsapp_action": "KILL_SWITCH_ACTIVE", "kill_switch_active": True},
        )

    from connectors.whatsapp import bridge, deals, inbox, reports, reviews, scheduler, service as whatsapp_service

    db = open_session()
    if db is None:
        return None

    try:
        conn = whatsapp_service.get_connection(db, workspace_id)
        is_connected = bool(conn and conn.status == "connected")
        wa_summary = {
            "connected": is_connected,
            "transport": "wa_web_bridge" if bridge.is_bridge_connection(conn) else "meta_cloud",
            "connected_number": conn.display_phone_number if conn else None,
        }
        all_deals = deals.list_deals(db, workspace_id)
        convs_data = inbox.list_conversations(db, workspace_id, limit=10).get("conversations", [])

        plan: dict[str, Any] = {}
        if pending:
            plan = details
        elif gemini_provider.is_configured():
            try:
                plan = gemini_provider.plan_owner_command(
                    owner_message=message_text,
                    history=history,
                    wa_status=wa_summary,
                    deals_summary=all_deals[:10],
                    conversations_summary=convs_data[:10],
                    pending_order=pending,
                )
            except Exception as exc:
                logger.warning("Gemini plan_owner_command failed, falling back to rules: %s", exc)

        if not plan or not plan.get("action"):
            plan = _fallback_parse_command(message_text, pending=pending)

        # The planner can classify intent but a phone number from its prompt,
        # workspace inbox or training data is never authority to contact someone.
        if str(plan.get("action")).upper() in {"SEND_WHATSAPP_MESSAGE", "CUSTOM_TASK", "NEGOTIATE_DEAL", "UPDATE_DEAL"}:
            if not pending and not _OUTBOUND_REQUEST.search(text):
                return AgentResponse(
                    message="I haven't sent anything. Please give an explicit instruction with the recipient and the message or task.",
                    metadata={"whatsapp_action": "NO_SEND"})
            source = _fallback_parse_command(message_text, pending=pending)
            matches = _PHONE_RE.findall(message_text)
            if len(matches) > 1 or (matches and not _normalize_phone(matches[0])):
                return AgentResponse(message="Please specify one valid international phone number.",
                                     metadata={"whatsapp_action": "INVALID_PHONE"})
            plan["customer_phone"] = source.get("customer_phone")
            name = str(plan.get("customer_name") or "").strip()
            if not pending and (not name or not re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", message_text, re.I)):
                plan["customer_name"] = None
            if str(plan["action"]).upper() == "SEND_WHATSAPP_MESSAGE":
                plan["message_to_send"] = source.get("message_to_send")

        # Deterministic supplement: if owner mentioned a schedule or recurrence phrase, ensure it's captured
        parsed_sched = scheduler.parse_schedule_expression(
            str(plan.get("schedule_time_text") or message_text)
        )
        if parsed_sched and not plan.get("schedule_time_text"):
            if re.search(r"\b(at\s+\d|a\.?\s*m\.?|p\.?\s*m\.?|baje|tomorrow|kal|daily|every\s+\d|again\s*,?\s*again|again\s+and\s+again|in\s+\d+\s*(?:min|hour)|after\s+\d+)\b", message_text, re.IGNORECASE):
                plan["schedule_time_text"] = message_text.strip()
                plan.setdefault("recurrence", parsed_sched["schedule_mode"])
                plan.setdefault("interval_minutes", parsed_sched["interval_minutes"])
                plan.setdefault("max_runs", parsed_sched["max_runs"])

        action = str(plan.get("action") or "NONE").upper()
        if action == "NONE":
            return None

        # -----------------------------------------------------------------
        # ACTION 0: VIEW_SCHEDULES (inspect active & recurring automations)
        # -----------------------------------------------------------------
        if action == "VIEW_SCHEDULES":
            scheds = scheduler.list_scheduled_tasks(db, workspace_id, limit=15)
            if not scheds:
                return AgentResponse(
                    message="You don't have any scheduled WhatsApp tasks or reminders yet. Tell me something like *\"Negotiate with +919822001122 at 11 a.m. asking 1 Cr floor 90L\"* or *\"Follow up daily with Vikrant\"* and I'll handle it!",
                    actions_taken=["viewed_schedules"],
                    metadata={"whatsapp_action": "VIEW_SCHEDULES", "count": 0},
                )
            lines = [f"**Scheduled Tasks & Self-Reminders ({len(scheds)}):**"]
            for s in scheds[:8]:
                lines.append(
                    f"- **{s['title']}** -> `{s['customer_phone']}` · mode `{s['schedule_mode']}` · status `{s['status']}` · runs `{s['run_count']}/{s['max_runs'] or '∞'}` · next `{s['next_run_at']}`"
                )
            ctx_data.pop("pending_wa_order", None)
            return AgentResponse(
                message="\n".join(lines),
                actions_taken=["viewed_schedules"],
                metadata={"whatsapp_action": "VIEW_SCHEDULES", "count": len(scheds)},
            )

        # -----------------------------------------------------------------
        # ACTION 1: CHECK_WHATSAPP (inspect connected number, chats, deals, reports, schedules)
        # -----------------------------------------------------------------
        if action == "CHECK_WHATSAPP":
            lines: list[str] = []
            if is_connected and conn:
                transport_label = (
                    "Personal WhatsApp (Linked Device)"
                    if bridge.is_bridge_connection(conn)
                    else "Official Meta Cloud API"
                )
                lines.append(
                    f"**Connected WhatsApp:** `{conn.display_phone_number or conn.phone_number_id}` ({transport_label})"
                )
            else:
                lines.append(
                    "**WhatsApp Status:** Not connected yet. Link your number in **Connectors -> WhatsApp** first."
                )

            if all_deals:
                lines.append(f"\n**Active Deals ({len(all_deals)}):**")
                for d in all_deals[:6]:
                    offer_str = _format_money(d.get("current_offer"), d.get("currency", "INR"))
                    counter_str = _format_money(d.get("counter_offer"), d.get("currency", "INR"))
                    lines.append(
                        f"- **{d['title']}** ({d.get('customer_name') or d['customer_phone']}): "
                        f"status `{d['status']}` · buyer offer {offer_str} · AI counter {counter_str}"
                    )
            else:
                lines.append("\n**Deals:** No active WhatsApp deals yet.")

            cust_reports = reports.list_customer_reports(db, workspace_id, limit=5)
            if cust_reports:
                lines.append(f"\n**Customer Intelligence Reports ({len(cust_reports)}):**")
                for rep in cust_reports[:5]:
                    comm = rep.get("communication_profile") or {}
                    lines.append(
                        f"- **{rep['customer_name']}** (`{rep['interest_level']}` · `{rep['sentiment']}` · {comm.get('language', 'Auto')}): "
                        f"{rep['detected_intent']} — *Next:* {rep['next_recommended_action']}"
                    )

            pending_scheds = scheduler.list_scheduled_tasks(db, workspace_id, status_filter="scheduled", limit=5)
            if pending_scheds:
                lines.append(f"\n**Upcoming Scheduled Tasks ({len(pending_scheds)}):**")
                for ps in pending_scheds[:4]:
                    lines.append(f"- **{ps['title']}** (`{ps['customer_phone']}` · {ps['schedule_mode']} · {ps['next_run_at']})")

            if convs_data:
                lines.append(f"\n**Recent WhatsApp Threads ({len(convs_data)}):**")
                for c in convs_data[:5]:
                    cname = c.get("customer_name") or c.get("customer_phone")
                    lines.append(
                        f"- **{cname}** (`{c.get('handler_type')}`): {c.get('last_message_preview') or 'No messages yet'}"
                    )

            ctx_data.pop("pending_wa_order", None)
            return AgentResponse(
                message="\n".join(lines),
                actions_taken=["checked_whatsapp_status_and_deals"],
                suggestions=[
                    "Negotiate with +919822001122 at 11 a.m. asking 1.2 Cr, target 1.12 Cr, floor 1.05 Cr",
                    "Show my scheduled tasks",
                ],
                metadata={"whatsapp_action": "CHECK_WHATSAPP", "connected": is_connected},
            )

        # Resolve target client phone / name for outbound actions
        target_phone, target_name = _resolve_customer_by_name_or_phone(
            db,
            workspace_id,
            phone=plan.get("customer_phone"),
            name=plan.get("customer_name"),
        )

        # Require WhatsApp connection before sending or starting negotiations
        if not is_connected or conn is None:
            ctx_data["pending_wa_order"] = {
                **plan,
                "customer_phone": target_phone or plan.get("customer_phone"),
                "customer_name": target_name or plan.get("customer_name"),
            }
            return AgentResponse(
                message=(
                    "Your WhatsApp number isn't connected in this workspace yet, so I cannot send messages out from your number right now.\n\n"
                    "Go to **Connectors -> WhatsApp**, link your number (via **QR / 8-Digit Code** or **Meta API**), "
                    "and then just tell me **\"go ahead\"** — I've saved this client task for you!"
                ),
                actions_taken=["whatsapp_not_connected"],
                suggestions=["Check my WhatsApp status"],
                metadata={"whatsapp_action": action, "connected": False},
            )

        # -----------------------------------------------------------------
        # ACTION 2: UPDATE_DEAL (adjust target/floor/close on active deal)
        # -----------------------------------------------------------------
        if action == "UPDATE_DEAL":
            matched_deal = None
            for d in all_deals:
                if target_phone and _clean_digits(target_phone) == _clean_digits(d.get("customer_phone")):
                    matched_deal = d
                    break
                if target_name and target_name.lower() in (d.get("customer_name") or "").lower():
                    matched_deal = d
                    break
            if not matched_deal and len(all_deals) == 1:
                matched_deal = all_deals[0]

            if not matched_deal:
                return AgentResponse(
                    message="Which client's deal would you like me to update? Share their name or phone number.",
                    actions_taken=["deal_update_needs_target"],
                    metadata={"whatsapp_action": "UPDATE_DEAL"},
                )

            patch: dict[str, Any] = {}
            for field in ("asking_price", "target_price", "floor_price", "terms"):
                if plan.get(field) is not None:
                    patch[field] = plan[field]
            if re.search(r"\b(close|won|paused?|stop)\b", message_text, re.IGNORECASE):
                patch["status"] = "closed_won" if "won" in message_text.lower() else "paused"

            updated = deals.update_deal(db, workspace_id, matched_deal["id"], patch) or matched_deal
            ctx_data.pop("pending_wa_order", None)
            return AgentResponse(
                message=(
                    f"Updated deal **{updated['title']}** ({updated.get('customer_name') or updated['customer_phone']}):\n"
                    f"- Asking: {_format_money(updated['asking_price'], updated['currency'])}\n"
                    f"- Target: {_format_money(updated['target_price'], updated['currency'])}\n"
                    f"- Secret Floor: {_format_money(updated['floor_price'], updated['currency'])}\n"
                    f"- Status: `{updated['status']}`"
                ),
                actions_taken=["updated_whatsapp_deal"],
                metadata={"whatsapp_action": "UPDATE_DEAL", "deal_id": updated["id"]},
            )

        # -----------------------------------------------------------------
        # ACTION 3: NEGOTIATE_DEAL (Create deal & message client from connected WhatsApp)
        # -----------------------------------------------------------------
        if action == "NEGOTIATE_DEAL":
            if not target_phone:
                ctx_data["pending_wa_order"] = plan
                return AgentResponse(
                    message=(
                        "Sure — I can negotiate this deal directly from your connected WhatsApp number "
                        f"`{conn.display_phone_number or conn.phone_number_id}`.\n\n"
                        "Please share the **client's WhatsApp number** (with country code, e.g. `+919822001122`)."
                    ),
                    actions_taken=["requested_client_phone"],
                    metadata={"whatsapp_action": "NEGOTIATE_DEAL", "pending": True},
                )

            asking = plan.get("asking_price")
            floor = plan.get("floor_price")
            target = plan.get("target_price")

            if asking is None and floor is None and target is None:
                ctx_data["pending_wa_order"] = {**plan, "customer_phone": target_phone, "customer_name": target_name}
                return AgentResponse(
                    message=(
                        f"Got the client number `{target_phone}`. Before I message them on WhatsApp, "
                        "what are your **asking price** and confidential **minimum/floor price**? "
                        "*(For example: asking 1.20 Cr, target 1.12 Cr, floor 1.05 Cr)*"
                    ),
                    actions_taken=["requested_deal_prices"],
                    metadata={"whatsapp_action": "NEGOTIATE_DEAL", "pending": True},
                )

            if asking is None and target is not None:
                asking = int(round(target * 1.08))
            if asking is None and floor is not None:
                asking = int(round(floor * 1.15))
            if floor is None and asking is not None:
                floor = target if target is not None else int(round(asking * 0.90))
            if target is None and asking is not None and floor is not None:
                target = int(round((asking + floor) / 2))

            # Ensure floor <= target <= asking sanity
            floor = min(int(floor), int(asking))
            target = max(int(floor), min(int(target), int(asking)))
            deal_title = (plan.get("deal_title") or "Property Deal Inquiry").strip()

            neg_agent = _find_negotiation_agent(db, workspace_id, conn)
            # Only bind an agent that explicitly permits negotiation (else use default Closer path)
            chosen_agent_id = (
                neg_agent.id
                if neg_agent and "negotiation" in (neg_agent.capabilities or [])
                else None
            )

            created = deals.create_deal(
                db,
                workspace_id,
                {
                    "title": deal_title,
                    "customer_name": target_name or "",
                    "customer_phone": _clean_digits(target_phone),
                    "currency": "INR",
                    "asking_price": int(asking),
                    "target_price": int(target),
                    "floor_price": int(floor),
                    "terms": plan.get("terms") or "",
                    "agent_id": chosen_agent_id,
                },
            )

            sched_expr = str(plan.get("schedule_time_text") or "").strip()
            sched_parsed = scheduler.parse_schedule_expression(sched_expr) if sched_expr else None
            has_explicit_clock_or_delay = bool(
                sched_expr
                and re.search(r"\b(\d{1,2}(?::\d{2})?\s*(?:a\.?\s*m\.?|p\.?\s*m\.?|baje)|in\s+\d+|after\s+\d+|tomorrow|kal|@\s*\d{1,2}:\d{2})\b", sched_expr, re.IGNORECASE)
            )
            agent_label = neg_agent.name if chosen_agent_id and neg_agent else "PONDO Deal Closer AI"

            if sched_parsed and has_explicit_clock_or_delay:
                sched_mode = plan.get("recurrence") or sched_parsed["schedule_mode"]
                interval_mins = plan.get("interval_minutes") or sched_parsed["interval_minutes"]
                max_runs = plan.get("max_runs") or sched_parsed["max_runs"]
                sched_rec = scheduler.create_scheduled_task(
                    db,
                    workspace_id=workspace_id,
                    customer_phone=target_phone,
                    customer_name=target_name or "",
                    title=f"Negotiate: {deal_title}",
                    instructions=plan.get("message_to_send") or f"Negotiate {deal_title} within asking/target/floor limits.",
                    task_type="NEGOTIATE_DEAL",
                    created_by="owner",
                    next_run_at=sched_parsed["next_run_utc"],
                    schedule_mode=sched_mode,
                    interval_minutes=interval_mins,
                    run_at_time_str=sched_parsed["run_at_time_str"],
                    max_runs=max_runs,
                    stop_on_customer_reply=(sched_mode == "once"),
                    deal_id=created["id"],
                    deal_payload={
                        "deal_title": deal_title,
                        "asking_price": int(asking),
                        "target_price": int(target),
                        "floor_price": int(floor),
                        "terms": plan.get("terms") or "",
                        "currency": "INR",
                    },
                    agent_id=chosen_agent_id,
                )
                ctx_data.pop("pending_wa_order", None)
                repeat_note = (
                    f" (`{sched_mode}`, up to {max_runs} follow-up runs unless replied/closed)"
                    if sched_mode != "once"
                    else ""
                )
                return AgentResponse(
                    message=(
                        f"Negotiation scheduled. Personal WhatsApp requires approval for each message. Scheduled for **{sched_parsed['next_run_display']}**{repeat_note}.\n\n"
                        f"- **Client:** {target_name + ' · ' if target_name else ''}`{target_phone}`\n"
                        f"- **Deal:** {created['title']} (`{created['id']}`)\n"
                        f"- **Asking:** {_format_money(asking)} · **Target:** {_format_money(target)} · **Confidential Floor:** {_format_money(floor)}\n"
                        f"- **Assigned AI:** {agent_label}\n"
                        f"- **Schedule ID:** `{sched_rec['id']}`\n\n"
                        "You can view, pause, or trigger it immediately inside **Automations** or **WhatsApp Inbox -> Deals**."
                    ),
                    actions_taken=["created_whatsapp_deal", "scheduled_whatsapp_negotiation"],
                    suggestions=[
                        "Show my scheduled tasks",
                        f"Check how {target_name or target_phone}'s deal is going",
                    ],
                    metadata={
                        "whatsapp_action": "SCHEDULED_NEGOTIATE_DEAL",
                        "deal_id": created["id"],
                        "schedule_id": sched_rec["id"],
                        "conversation_id": sched_rec.get("conversation_id"),
                        "next_run_at": sched_rec["next_run_at"],
                    },
                )

            use_tpl = bool(plan.get("use_template")) and not bridge.is_bridge_connection(conn)
            launch = deals.start_deal_negotiation(
                db,
                workspace_id=workspace_id,
                deal_id=created["id"],
                use_template=use_tpl,
                custom_opening=plan.get("message_to_send"),
            )
            if launch.get("review_id"):
                return awaiting_review(launch["review_id"])
            extra_sched_id = None
            if sched_parsed:
                sched_mode = plan.get("recurrence") or sched_parsed["schedule_mode"]
                if sched_mode != "once":
                    sched_rec = scheduler.create_scheduled_task(
                        db,
                        workspace_id=workspace_id,
                        customer_phone=target_phone,
                        customer_name=target_name or "",
                        title=f"Follow up: {deal_title}",
                        instructions=f"Gentle follow-up on {deal_title} negotiation if customer hasn't closed.",
                        task_type="FOLLOW_UP",
                        created_by="owner",
                        next_run_at=sched_parsed["next_run_utc"],
                        schedule_mode=sched_mode,
                        interval_minutes=plan.get("interval_minutes") or sched_parsed["interval_minutes"],
                        run_at_time_str=sched_parsed["run_at_time_str"],
                        max_runs=plan.get("max_runs") or sched_parsed["max_runs"],
                        stop_on_customer_reply=True,
                        deal_id=created["id"],
                        agent_id=chosen_agent_id,
                        conversation_id=launch["conversation_id"],
                    )
                    extra_sched_id = sched_rec["id"]
            ctx_data.pop("pending_wa_order", None)

            return AgentResponse(
                message=(
                    f"Done! I've started an active WhatsApp negotiation using your connected number **`{conn.display_phone_number or conn.phone_number_id}`**.\n\n"
                    f"- **Client:** {target_name + ' · ' if target_name else ''}`{target_phone}`\n"
                    f"- **Deal:** {created['title']} (`{created['id']}`)\n"
                    f"- **Asking:** {_format_money(asking)} · **Target:** {_format_money(target)} · **Confidential Floor:** {_format_money(floor)}\n"
                    f"- **Assigned AI:** {agent_label}\n"
                    + (f"- **Auto Follow-up Reminder:** `{extra_sched_id}`\n" if extra_sched_id else "")
                    + f"- **Opening WhatsApp Message Sent:**\n  > {launch.get('opening_message') or 'Outreach sent successfully'}\n\n"
                    "Whenever the client replies on WhatsApp, I will adapt to their language and negotiate within your target and floor limits without ever revealing your minimum price."
                ),
                actions_taken=["created_whatsapp_deal", "sent_whatsapp_outreach"]
                + (["scheduled_recurring_followup"] if extra_sched_id else []),
                suggestions=[
                    f"Check how {target_name or target_phone}'s deal is going",
                    "Check my WhatsApp messages",
                ],
                metadata={
                    "whatsapp_action": "NEGOTIATE_DEAL",
                    "deal_id": created["id"],
                    "schedule_id": extra_sched_id,
                    "conversation_id": launch["conversation_id"],
                    "message_id": launch["message_id"],
                    "from_number": conn.display_phone_number,
                    "to_phone": target_phone,
                },
            )

        # -----------------------------------------------------------------
        # ACTION 3B: CUSTOM_TASK (Start any conversational task on client's single WhatsApp thread)
        # -----------------------------------------------------------------
        if action == "CUSTOM_TASK":
            task_goal = (plan.get("task_goal") or plan.get("message_to_send") or "").strip()
            if not target_phone:
                ctx_data["pending_wa_order"] = {**plan, "action": "CUSTOM_TASK", "task_goal": task_goal}
                return AgentResponse(
                    message=(
                        plan.get("clarification_question")
                        or f"Sure! I can handle that using your connected WhatsApp number `{conn.display_phone_number or conn.phone_number_id}`. "
                        "Just share the client's WhatsApp number (or name if we've chatted before) so I can reach out."
                    ),
                    actions_taken=["requested_client_phone"],
                    metadata={"whatsapp_action": "CUSTOM_TASK", "pending": True},
                )

            if not task_goal:
                ctx_data["pending_wa_order"] = {
                    **plan,
                    "action": "CUSTOM_TASK",
                    "customer_phone": target_phone,
                    "customer_name": target_name,
                }
                return AgentResponse(
                    message=(
                        plan.get("clarification_question")
                        or f"Got `{target_phone}`. What exact goal or question should I work on with them on WhatsApp?"
                    ),
                    actions_taken=["requested_task_goal"],
                    metadata={"whatsapp_action": "CUSTOM_TASK", "pending": True},
                )

            digits = _clean_digits(target_phone)
            customer = inbox.get_or_create_customer(
                db, workspace_id=workspace_id, phone=digits, name=target_name or ""
            )
            conv = inbox.get_or_create_conversation(
                db,
                workspace_id=workspace_id,
                connection_id=conn.id,
                customer_id=customer.id,
                agent_id=conn.agent_id, reopen=False,
            )
            if reviews.stopped(db, customer) or conv.status in ("closed", "paused", "human_handling") or conv.handler_type == "human":
                raise ValueError("This contact opted out or the thread is paused.")
            conv.subject = f"TASK: {task_goal[:220]}"
            conv.handler_type = "ai"
            conv.status = "active"
            customer.notes = (
                f"{customer.notes.strip()}\n[Active Task]: {task_goal}".strip()
                if customer.notes
                else f"[Active Task]: {task_goal}"
            )
            db.commit()

            sched_expr = str(plan.get("schedule_time_text") or "").strip()
            sched_parsed = scheduler.parse_schedule_expression(sched_expr) if sched_expr else None
            has_explicit_clock_or_delay = bool(
                sched_expr
                and re.search(r"\b(\d{1,2}(?::\d{2})?\s*(?:a\.?\s*m\.?|p\.?\s*m\.?|baje)|in\s+\d+|after\s+\d+|tomorrow|kal|@\s*\d{1,2}:\d{2})\b", sched_expr, re.IGNORECASE)
            )

            # Deferred scheduled task (e.g., "Remind/ask Vikrant tomorrow at 11 a.m."): schedule without sending now
            if sched_parsed and has_explicit_clock_or_delay:
                sched_mode = plan.get("recurrence") or sched_parsed["schedule_mode"]
                interval_mins = plan.get("interval_minutes") or sched_parsed["interval_minutes"]
                max_runs = plan.get("max_runs") or sched_parsed["max_runs"]
                sched_rec = scheduler.create_scheduled_task(
                    db,
                    workspace_id=workspace_id,
                    customer_phone=digits,
                    customer_name=target_name or "",
                    title=task_goal[:120],
                    instructions=task_goal,
                    task_type="CUSTOM_TASK",
                    created_by="owner",
                    next_run_at=sched_parsed["next_run_utc"],
                    schedule_mode=sched_mode,
                    interval_minutes=interval_mins,
                    run_at_time_str=sched_parsed["run_at_time_str"],
                    max_runs=max_runs,
                    stop_on_customer_reply=(sched_mode == "once"),
                    agent_id=conn.agent_id,
                    conversation_id=conv.id,
                    customer_id=customer.id,
                )
                ctx_data.pop("pending_wa_order", None)
                return AgentResponse(
                    message=(
                        f"Scheduled! I've added this task to **`{target_phone}`**'s single WhatsApp thread (`{conv.id}`) for review before personal WhatsApp sending at **{sched_parsed['next_run_display']}** (`{sched_rec['schedule_mode']}`).\n\n"
                        f"- **Task:** {task_goal}\n"
                        f"- **Schedule ID:** `{sched_rec['id']}`\n\n"
                        "PONDO will adapt to their language & replies, update your Customer Report automatically, and pause respectfully if they decline."
                    ),
                    actions_taken=["scheduled_whatsapp_custom_task"],
                    suggestions=["Show my scheduled tasks"],
                    metadata={
                        "whatsapp_action": "SCHEDULED_CUSTOM_TASK",
                        "conversation_id": conv.id,
                        "schedule_id": sched_rec["id"],
                        "next_run_at": sched_rec["next_run_at"],
                    },
                )

            opening_text = (plan.get("message_to_send") or "").strip()
            if not opening_text:
                if gemini_provider.is_configured():
                    try:
                        opening_text = gemini_provider.generate_response(
                            (
                                f"Write a friendly, concise, natural WhatsApp opening message to {target_name or 'the client'} "
                                f"to start this task: {task_goal}\n"
                                "Match the language style of the task (English if English, Hinglish if Hinglish, Hindi if Hindi). "
                                "Sound warm and respectful, never pushy or robotic, and ask a clear opening question to make progress."
                            ),
                            {"instructions": "Keep it polite, natural, and conversational (2 short sentences)."},
                        )
                    except Exception:
                        opening_text = ""
                if not opening_text:
                    opening_text = (
                        f"Hi {target_name or 'there'}! Reaching out to coordinate quickly on: {task_goal}. "
                        "Let me know what works best for you!"
                    )

            proposal = reviews.review_outreach(db, conn, customer, conv, opening_text, message_text + " " + task_goal)
            if proposal:
                return awaiting_review(proposal.id)
            resp = bridge.dispatch_whatsapp_text(conn, to_phone=digits, message=opening_text)
            msg_id = bridge.accepted_id(resp)
            out_msg = WhatsAppMessage(
                id=msg_id,
                workspace_id=workspace_id,
                connection_id=conn.id,
                conversation_id=conv.id,
                direction="outbound",
                from_phone=conn.display_phone_number or conn.phone_number_id,
                to_phone=digits,
                message_type="text",
                body=opening_text,
                status="sent",
                extra_data={**resp, "sender_type": "ai", "triggered_from": "web_chat_task"},
                created_at=utcnow(),
            )
            db.add(out_msg)
            db.commit()
            db.refresh(out_msg)
            inbox.update_conversation_on_message(db, conv, out_msg)
            reports.refresh_customer_report(db, workspace_id, customer.id, use_llm=False)

            sched_note = ""
            sched_id = None
            if sched_parsed:
                sched_mode = plan.get("recurrence") or sched_parsed["schedule_mode"]
                if sched_mode != "once":
                    sched_rec = scheduler.create_scheduled_task(
                        db,
                        workspace_id=workspace_id,
                        customer_phone=digits,
                        customer_name=target_name or "",
                        title=f"Follow up: {task_goal[:110]}",
                        instructions=task_goal,
                        task_type="FOLLOW_UP",
                        created_by="owner",
                        next_run_at=sched_parsed["next_run_utc"],
                        schedule_mode=sched_mode,
                        interval_minutes=plan.get("interval_minutes") or sched_parsed["interval_minutes"],
                        run_at_time_str=sched_parsed["run_at_time_str"],
                        max_runs=plan.get("max_runs") or sched_parsed["max_runs"],
                        stop_on_customer_reply=True,
                        agent_id=conn.agent_id,
                        conversation_id=conv.id,
                        customer_id=customer.id,
                    )
                    sched_id = sched_rec["id"]
                    sched_note = f"\n- **Auto Follow-up Reminder:** `{sched_mode}` next `{sched_parsed['next_run_display']}` (`{sched_id}`)"

            ctx_data.pop("pending_wa_order", None)

            return AgentResponse(
                message=(
                    f"On it! I've messaged **`{target_phone}`** from your connected number **`{conn.display_phone_number or conn.phone_number_id}`** inside their single WhatsApp conversation (`{conv.id}`):\n\n"
                    f"> {opening_text}{sched_note}\n\n"
                    "I will stay on top of their replies in their natural language, adapt my communication, keep your Customer Report updated, and pause respectfully if they decline."
                ),
                actions_taken=["started_whatsapp_custom_task"] + (["scheduled_recurring_followup"] if sched_id else []),
                suggestions=[f"Check how {target_name or target_phone}'s chat is going"],
                metadata={
                    "whatsapp_action": "CUSTOM_TASK",
                    "conversation_id": conv.id,
                    "message_id": msg_id,
                    "schedule_id": sched_id,
                },
            )

        # -----------------------------------------------------------------
        # ACTION 4: SEND_WHATSAPP_MESSAGE (Send direct WhatsApp text via connected number)
        # -----------------------------------------------------------------
        if action == "SEND_WHATSAPP_MESSAGE":
            if not target_phone:
                ctx_data["pending_wa_order"] = plan
                return AgentResponse(
                    message="Which client number (or existing WhatsApp contact name) should I send this message to?",
                    actions_taken=["requested_client_phone"],
                    metadata={"whatsapp_action": "SEND_WHATSAPP_MESSAGE", "pending": True},
                )

            body = (plan.get("message_to_send") or "").strip()
            if not body:
                ctx_data["pending_wa_order"] = {**plan, "customer_phone": target_phone, "customer_name": target_name}
                return AgentResponse(
                    message=f"What exact message should I send to `{target_phone}` on WhatsApp? Reply with “say” followed by the message.",
                    actions_taken=["requested_message_body"],
                    metadata={"whatsapp_action": "SEND_WHATSAPP_MESSAGE", "pending": True},
                )

            digits = _clean_digits(target_phone)
            customer = inbox.get_or_create_customer(
                db, workspace_id=workspace_id, phone=digits, name=target_name or ""
            )
            conv = inbox.get_or_create_conversation(
                db,
                workspace_id=workspace_id,
                connection_id=conn.id,
                customer_id=customer.id,
                agent_id=conn.agent_id, reopen=False,
            )
            proposal = reviews.review_outreach(db, conn, customer, conv, body, message_text)
            if proposal:
                return awaiting_review(proposal.id)
            resp = bridge.dispatch_whatsapp_text(conn, to_phone=digits, message=body)
            msg_id = bridge.accepted_id(resp)
            out_msg = WhatsAppMessage(
                id=msg_id,
                workspace_id=workspace_id,
                connection_id=conn.id,
                conversation_id=conv.id,
                direction="outbound",
                from_phone=conn.display_phone_number or conn.phone_number_id,
                to_phone=digits,
                message_type="text",
                body=body,
                status="sent",
                extra_data={**resp, "sender_type": "ai", "triggered_from": "web_chat"},
                created_at=utcnow(),
            )
            db.add(out_msg)
            db.commit()
            db.refresh(out_msg)
            inbox.update_conversation_on_message(db, conv, out_msg)
            reports.refresh_customer_report(db, workspace_id, customer.id, use_llm=False)
            ctx_data.pop("pending_wa_order", None)

            return AgentResponse(
                message=(
                    f"Sent on WhatsApp from **`{conn.display_phone_number or conn.phone_number_id}`** to **`{target_phone}`**!\n\n"
                    f"> {body}\n\n"
                    f"*(Synced inside WhatsApp Inbox · Message ID `{msg_id}`)*"
                ),
                actions_taken=["sent_whatsapp_message"],
                suggestions=["Check my WhatsApp messages"],
                metadata={
                    "whatsapp_action": "SEND_WHATSAPP_MESSAGE",
                    "conversation_id": conv.id,
                    "message_id": msg_id,
                },
            )

        return None
    except Exception as exc:
        ctx_data.pop("pending_wa_order", None)
        logger.exception("WhatsApp commander execution failed: %s", exc)
        return AgentResponse(
            message=f"I tried running that WhatsApp action but hit an error: {exc}",
            actions_taken=["whatsapp_command_error"],
            metadata={"whatsapp_action": "ERROR", "error": str(exc)},
        )
    finally:
        db.close()
