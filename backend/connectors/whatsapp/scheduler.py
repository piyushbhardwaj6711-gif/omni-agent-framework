"""Autonomous Task Scheduler, Recurring Follow-ups, and AI Self-Reminder Engine."""

from __future__ import annotations

import asyncio
import logging
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session

from db.base import open_session, utcnow
from db.models import (
    WhatsAppConnection,
    WhatsAppConversation,
    WhatsAppCustomer,
    WhatsAppDeal,
    WhatsAppMessage,
    WhatsAppScheduledTask,
)

logger = logging.getLogger(__name__)

DEFAULT_TIMEZONE = "Asia/Kolkata"

try:
    from zoneinfo import ZoneInfo

    def _resolve_tz(tz_name: str):
        try:
            return ZoneInfo(tz_name or DEFAULT_TIMEZONE)
        except Exception:
            return timezone(timedelta(hours=5, minutes=30))
except Exception:
    def _resolve_tz(tz_name: str):
        return timezone(timedelta(hours=5, minutes=30))


_RECURRENCE_HOURS_RE = re.compile(
    r"(?:every|har)\s+(\d+)\s*(?:hours?|hrs?|ghante|ghanta)", re.IGNORECASE
)
_RECURRENCE_MINS_RE = re.compile(
    r"(?:every|har)\s+(\d+)\s*(?:minutes?|mins?|min)", re.IGNORECASE
)
_RECURRENCE_DAYS_RE = re.compile(
    r"(?:every|har)\s+(\d+)\s*(?:days?|din)", re.IGNORECASE
)
_DAILY_RE = re.compile(
    r"\b(daily|every\s*day|rozana|roz|har\s*roz|each\s*day)\b", re.IGNORECASE
)
_WEEKLY_RE = re.compile(r"\b(weekly|every\s*week|har\s*hafte)\b", re.IGNORECASE)
_AGAIN_RE = re.compile(
    r"\b(again\s*,?\s*again|again\s+and\s+again|repeatedly|keep\s+reminding|follow\s*up\s+until|bar\s+bar)\b",
    re.IGNORECASE,
)

_REL_HOURS_RE = re.compile(
    r"(?:in|after)\s+(\d+)\s*(?:hours?|hrs?)|(\d+)\s*(?:ghante|ghanta)\s*(?:baad|mein)",
    re.IGNORECASE,
)
_REL_MINS_RE = re.compile(
    r"(?:in|after)\s+(\d+)\s*(?:minutes?|mins?)|(\d+)\s*(?:minute|min)\s*(?:baad|mein)",
    re.IGNORECASE,
)

_CLOCK_RE = re.compile(
    r"(?:\b(?:at|on|around|subah|dopahar|shaam|raat|by|for)\s*)?"
    r"\b(\d{1,2})(?::(\d{2}))?\s*(a\.?\s*m\.?|p\.?\s*m\.?|am|pm|baje)\b",
    re.IGNORECASE,
)
_RAILWAY_TIME_RE = re.compile(r"\b(?:at|around|@)\s*([01]?\d|2[0-3]):([0-5]\d)\b", re.IGNORECASE)
_TOMORROW_RE = re.compile(r"\b(tomorrow|tmrw|kal|next\s+day)\b", re.IGNORECASE)
_REPEAT_COUNT_RE = re.compile(r"\b(\d+)\s*(?:times|baar)\b", re.IGNORECASE)


def parse_schedule_expression(
    text: str,
    *,
    now_utc: Optional[datetime] = None,
    tz_name: str = DEFAULT_TIMEZONE,
) -> Optional[dict[str, Any]]:
    """Parse human time/recurrence expressions like 'at 11 a.m.', 'daily at 10am', or 'again and again'."""
    if not text or not text.strip():
        return None

    tz = _resolve_tz(tz_name)
    base_utc = now_utc or datetime.now(timezone.utc)
    if base_utc.tzinfo is None:
        base_utc = base_utc.replace(tzinfo=timezone.utc)
    now_local = base_utc.astimezone(tz)

    lower = text.lower()
    schedule_mode = "once"
    interval_minutes: Optional[int] = None
    max_runs: Optional[int] = 1

    # 1. Detect recurrence pattern ("again, again, again", "daily", "every 2 hours")
    if m_h := _RECURRENCE_HOURS_RE.search(text):
        hrs = max(1, int(m_h.group(1)))
        schedule_mode = "interval"
        interval_minutes = hrs * 60
        max_runs = 6
    elif m_m := _RECURRENCE_MINS_RE.search(text):
        mins = max(5, int(m_m.group(1)))
        schedule_mode = "interval"
        interval_minutes = mins
        max_runs = 6
    elif m_d := _RECURRENCE_DAYS_RE.search(text):
        days = max(1, int(m_d.group(1)))
        schedule_mode = "daily"
        interval_minutes = days * 1440
        max_runs = 5
    elif _WEEKLY_RE.search(text):
        schedule_mode = "weekly"
        interval_minutes = 7 * 1440
        max_runs = 4
    elif _DAILY_RE.search(text) or _AGAIN_RE.search(text):
        schedule_mode = "daily"
        interval_minutes = 1440
        max_runs = 5

    if m_cnt := _REPEAT_COUNT_RE.search(text):
        cnt = max(1, min(30, int(m_cnt.group(1))))
        max_runs = cnt
        if schedule_mode == "once" and cnt > 1:
            schedule_mode = "daily"
            interval_minutes = 1440

    # 2. Extract next run timestamp
    target_local: Optional[datetime] = None
    run_at_time_str: Optional[str] = None

    if m_rm := _REL_MINS_RE.search(text):
        mins = int(m_rm.group(1) or m_rm.group(2))
        target_local = now_local + timedelta(minutes=max(1, mins))
        run_at_time_str = target_local.strftime("%H:%M")
    elif m_rh := _REL_HOURS_RE.search(text):
        hrs = int(m_rh.group(1) or m_rh.group(2))
        target_local = now_local + timedelta(hours=max(1, hrs))
        run_at_time_str = target_local.strftime("%H:%M")
    elif m_clk := _CLOCK_RE.search(text):
        hour = int(m_clk.group(1))
        minute = int(m_clk.group(2) or 0)
        ampm_raw = (m_clk.group(3) or "").lower().replace(".", "").replace(" ", "")
        if "pm" in ampm_raw and hour < 12:
            hour += 12
        elif "am" in ampm_raw and hour == 12:
            hour = 0
        elif "baje" in ampm_raw:
            if any(w in lower for w in ("shaam", "evening", "raat", "night", "dopahar", "afternoon")) and hour < 12:
                hour += 12
            elif hour < 7 and "subah" not in lower:
                hour += 12
        hour = min(23, max(0, hour))
        minute = min(59, max(0, minute))
        run_at_time_str = f"{hour:02d}:{minute:02d}"
        candidate = now_local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if _TOMORROW_RE.search(text):
            if candidate <= now_local:
                candidate += timedelta(days=1)
            elif candidate.date() == now_local.date():
                candidate += timedelta(days=1)
        elif candidate <= now_local:
            candidate += timedelta(days=1)
        target_local = candidate
    elif m_rail := _RAILWAY_TIME_RE.search(text):
        hour = int(m_rail.group(1))
        minute = int(m_rail.group(2))
        run_at_time_str = f"{hour:02d}:{minute:02d}"
        candidate = now_local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if _TOMORROW_RE.search(text) or candidate <= now_local:
            candidate += timedelta(days=1)
        target_local = candidate
    elif _TOMORROW_RE.search(text):
        candidate = (now_local + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
        run_at_time_str = "10:00"
        target_local = candidate
    elif schedule_mode != "once":
        mins_delta = interval_minutes or 1440
        target_local = now_local + timedelta(minutes=mins_delta)
        run_at_time_str = target_local.strftime("%H:%M")

    if target_local is None:
        return None

    next_run_utc = target_local.astimezone(timezone.utc).replace(tzinfo=None)
    return {
        "next_run_utc": next_run_utc,
        "next_run_local_iso": target_local.isoformat(),
        "next_run_display": target_local.strftime("%d %b %Y, %I:%M %p IST"),
        "run_at_time_str": run_at_time_str,
        "schedule_mode": schedule_mode,
        "interval_minutes": interval_minutes,
        "max_runs": max_runs,
        "timezone": tz_name or DEFAULT_TIMEZONE,
    }


def _task_to_dict(task: WhatsAppScheduledTask) -> dict[str, Any]:
    return {
        "id": task.id,
        "workspace_id": task.workspace_id,
        "connection_id": task.connection_id,
        "customer_id": task.customer_id,
        "conversation_id": task.conversation_id,
        "deal_id": task.deal_id,
        "agent_id": task.agent_id,
        "task_type": task.task_type,
        "created_by": task.created_by,
        "title": task.title,
        "instructions": task.instructions,
        "customer_phone": task.customer_phone,
        "customer_name": task.customer_name,
        "schedule_mode": task.schedule_mode,
        "interval_minutes": task.interval_minutes,
        "timezone": task.timezone,
        "run_at_time_str": task.run_at_time_str,
        "next_run_at": task.next_run_at.isoformat() if task.next_run_at else None,
        "run_count": task.run_count,
        "max_runs": task.max_runs,
        "stop_on_customer_reply": task.stop_on_customer_reply,
        "deal_payload": task.deal_payload or {},
        "status": task.status,
        "last_run_at": task.last_run_at.isoformat() if task.last_run_at else None,
        "last_message_id": task.last_message_id,
        "last_result": task.last_result,
        "last_error": task.last_error,
        "created_at": task.created_at.isoformat() if task.created_at else None,
        "updated_at": task.updated_at.isoformat() if task.updated_at else None,
    }


def create_scheduled_task(
    db: Session,
    *,
    workspace_id: str,
    customer_phone: str,
    title: str,
    instructions: str = "",
    customer_name: str = "",
    task_type: str = "FOLLOW_UP",
    created_by: str = "owner",
    next_run_at: datetime,
    schedule_mode: str = "once",
    interval_minutes: Optional[int] = None,
    timezone_name: str = DEFAULT_TIMEZONE,
    run_at_time_str: Optional[str] = None,
    max_runs: Optional[int] = 1,
    stop_on_customer_reply: bool = True,
    deal_id: Optional[str] = None,
    deal_payload: Optional[dict[str, Any]] = None,
    agent_id: Optional[str] = None,
    conversation_id: Optional[str] = None,
    customer_id: Optional[str] = None,
) -> dict[str, Any]:
    """Create and persist a scheduled task or self-reminder linked cleanly to a single customer thread."""
    from connectors.whatsapp import inbox

    canon_phone = inbox.normalize_phone_digits(customer_phone)
    conn = db.scalar(
        select(WhatsAppConnection).where(WhatsAppConnection.workspace_id == workspace_id)
    )

    if not customer_id and canon_phone:
        cust = inbox.get_or_create_customer(
            db,
            workspace_id=workspace_id,
            phone=canon_phone,
            name=customer_name,
        )
        customer_id = cust.id
        if not customer_name and cust.name:
            customer_name = cust.name

    if not conversation_id and conn and customer_id:
        conv = inbox.get_or_create_conversation(
            db,
            workspace_id=workspace_id,
            connection_id=conn.id,
            customer_id=customer_id,
            agent_id=agent_id or conn.agent_id,
        )
        conversation_id = conv.id

    run_utc = next_run_at
    if run_utc.tzinfo is not None:
        run_utc = run_utc.astimezone(timezone.utc).replace(tzinfo=None)

    if schedule_mode != "once" and interval_minutes is None:
        interval_minutes = 7 * 1440 if schedule_mode == "weekly" else 1440

    task = WhatsAppScheduledTask(
        id=f"wsched-{uuid.uuid4().hex[:12]}",
        workspace_id=workspace_id,
        connection_id=conn.id if conn else None,
        customer_id=customer_id,
        conversation_id=conversation_id,
        deal_id=deal_id,
        agent_id=agent_id or (conn.agent_id if conn else None),
        task_type=task_type,
        created_by=created_by,
        title=title[:200],
        instructions=instructions,
        customer_phone=canon_phone,
        customer_name=customer_name,
        schedule_mode=schedule_mode,
        interval_minutes=interval_minutes,
        timezone=timezone_name or DEFAULT_TIMEZONE,
        run_at_time_str=run_at_time_str,
        next_run_at=run_utc,
        run_count=0,
        max_runs=max_runs,
        stop_on_customer_reply=stop_on_customer_reply,
        deal_payload=deal_payload or {},
        status="scheduled",
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    db.add(task)
    db.commit()
    db.refresh(task)

    if customer_id:
        from connectors.whatsapp import reports
        reports.refresh_customer_report(db, workspace_id, customer_id, use_llm=False)

    return _task_to_dict(task)


def list_scheduled_tasks(
    db: Session,
    workspace_id: str,
    *,
    status_filter: Optional[str] = None,
    customer_id: Optional[str] = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    stmt = select(WhatsAppScheduledTask).where(WhatsAppScheduledTask.workspace_id == workspace_id)
    if status_filter:
        stmt = stmt.where(WhatsAppScheduledTask.status == status_filter)
    if customer_id:
        stmt = stmt.where(WhatsAppScheduledTask.customer_id == customer_id)
    stmt = stmt.order_by(asc(WhatsAppScheduledTask.next_run_at), desc(WhatsAppScheduledTask.created_at)).limit(limit)
    rows = list(db.scalars(stmt))
    return [_task_to_dict(r) for r in rows]


def update_task_status(
    db: Session, workspace_id: str, task_id: str, new_status: str
) -> Optional[dict[str, Any]]:
    task = db.scalar(
        select(WhatsAppScheduledTask).where(
            WhatsAppScheduledTask.id == task_id,
            WhatsAppScheduledTask.workspace_id == workspace_id,
        )
    )
    if task is None:
        return None
    task.status = new_status
    task.updated_at = utcnow()
    db.commit()
    db.refresh(task)
    return _task_to_dict(task)


def _compute_next_run(task: WhatsAppScheduledTask, executed_at_utc: datetime) -> Optional[datetime]:
    if task.schedule_mode == "once":
        return None
    if task.max_runs is not None and task.run_count >= task.max_runs:
        return None
    mins = task.interval_minutes or (7 * 1440 if task.schedule_mode == "weekly" else 1440)
    return executed_at_utc + timedelta(minutes=mins)


def _compose_followup_message(
    db: Session,
    task: WhatsAppScheduledTask,
    conv: WhatsAppConversation,
    customer: WhatsAppCustomer,
    deal: Optional[WhatsAppDeal],
) -> str:
    """Compose a warm, human-like adaptive follow-up message matching customer style."""
    from ai.gemini_provider import gemini_provider
    from connectors.whatsapp import reports

    msgs = list(
        db.scalars(
            select(WhatsAppMessage)
            .where(
                WhatsAppMessage.workspace_id == task.workspace_id,
                WhatsAppMessage.conversation_id == conv.id,
            )
            .order_by(desc(WhatsAppMessage.created_at))
            .limit(8)
        )
    )
    msgs.reverse()
    history_lines = "\n".join(
        f"{'Customer' if m.direction == 'inbound' else 'PONDO'}: {m.body}"
        for m in msgs
    )
    guidance = reports.get_communication_guidance_for_customer(customer)
    attempt_num = task.run_count + 1
    first_name = (customer.name or task.customer_name or "there").split()[0]

    if gemini_provider.is_configured():
        try:
            prompt = (
                f"Customer Name: {customer.name or task.customer_name or 'Valued Client'}\n"
                f"Communication Profile: {guidance or 'Natural, polite English/Hinglish'}\n"
                f"Task Title: {task.title}\n"
                f"Task Instructions: {task.instructions or task.title}\n"
                f"Follow-up Attempt Number: {attempt_num}\n"
                f"Deal Context: {f'{deal.title} (asking {deal.asking_price}, status {deal.status})' if deal else 'None'}\n\n"
                f"Recent WhatsApp Conversation:\n{history_lines or '(Fresh outreach)'}\n\n"
                "Write a warm, genuinely human, concise WhatsApp follow-up message (1-3 short sentences). "
                "NEVER reveal any floor/minimum price, NEVER sound automated/robotic/demanding, and leave an easy "
                "low-pressure opening for them to reply."
            )
            text = gemini_provider.generate_response(
                prompt,
                {
                    "instructions": (
                        "Act as a thoughtful, patient human assistant on WhatsApp. "
                        "Vary wording across attempts so follow-ups never look copy-pasted."
                    )
                },
            )
            if text and text.strip():
                return text.strip()
        except Exception as exc:
            logger.debug("Gemini scheduled message generation failed, using fallback: %s", exc)

    if attempt_num == 1:
        return (
            f"Hi {first_name}, hope you're doing well! Reaching out regarding {task.title} — "
            f"{task.instructions or 'wanted to check what works best for you.'} Let me know whenever convenient."
        )
    return (
        f"Hi {first_name}, just a gentle follow-up on {task.title} whenever you get a moment — "
        "happy to help or adjust timing if you're busy today!"
    )


def execute_single_task(
    db: Session, task_id: str, *, workspace_id: Optional[str] = None
) -> dict[str, Any]:
    """Execute one scheduled task immediately, respecting all customer safety & opt-out guards."""
    from connectors.whatsapp import bridge, deals, inbox, reports

    stmt = select(WhatsAppScheduledTask).where(WhatsAppScheduledTask.id == task_id)
    if workspace_id:
        stmt = stmt.where(WhatsAppScheduledTask.workspace_id == workspace_id)
    task = db.scalar(stmt)
    if task is None:
        raise ValueError("Scheduled task not found.")

    from core.kill_switch import is_kill_switch_active

    if is_kill_switch_active(db, task.workspace_id):
        task.status = "cancelled"
        task.last_error = "Blocked: AI Kill Switch is active"
        task.last_result = "Stopped because AI Kill Switch is currently active."
        task.updated_at = utcnow()
        db.commit()
        return _task_to_dict(task)

    conn = db.scalar(
        select(WhatsAppConnection).where(WhatsAppConnection.workspace_id == task.workspace_id)
    )
    if not conn or conn.status != "connected":
        task.last_run_at = utcnow()
        task.last_error = "WhatsApp is not connected."
        task.updated_at = utcnow()
        db.commit()
        return _task_to_dict(task)

    customer = inbox.get_or_create_customer(
        db,
        workspace_id=task.workspace_id,
        phone=task.customer_phone,
        name=task.customer_name,
    )
    conv = inbox.get_or_create_conversation(
        db,
        workspace_id=task.workspace_id,
        connection_id=conn.id,
        customer_id=customer.id,
        agent_id=task.agent_id or conn.agent_id,
    )
    task.customer_id = customer.id
    task.conversation_id = conv.id
    task.connection_id = conn.id

    # Guard 1: Respect paused / human-handled / closed threads — NEVER spam upset customers
    if conv.status in ("paused", "closed") or conv.handler_type in ("human", "paused"):
        task.status = "paused"
        task.last_result = f"Auto-paused because conversation is '{conv.status}' ({conv.handler_type})."
        task.updated_at = utcnow()
        db.commit()
        return _task_to_dict(task)

    deal: Optional[WhatsAppDeal] = db.get(WhatsAppDeal, task.deal_id) if task.deal_id else None
    if deal is None:
        deal = deals.get_deal_for_conversation(db, task.workspace_id, conv.id)
        if deal:
            task.deal_id = deal.id

    if deal and deal.status in ("agreed", "closed_won", "closed_lost", "paused"):
        task.status = "completed" if deal.status in ("agreed", "closed_won") else "paused"
        task.last_result = f"Stopped cleanly because deal status is '{deal.status}'."
        task.updated_at = utcnow()
        db.commit()
        return _task_to_dict(task)

    # Guard 2: If stop_on_customer_reply is True and customer replied AFTER this task was created/last ran, skip spam!
    if task.stop_on_customer_reply and task.task_type in ("FOLLOW_UP", "SELF_REMINDER"):
        ref_time = task.last_run_at or task.created_at
        latest_inbound = db.scalar(
            select(WhatsAppMessage)
            .where(
                WhatsAppMessage.workspace_id == task.workspace_id,
                WhatsAppMessage.conversation_id == conv.id,
                WhatsAppMessage.direction == "inbound",
                WhatsAppMessage.created_at > ref_time,
            )
            .limit(1)
        )
        if latest_inbound is not None:
            task.status = "completed"
            task.last_result = "Completed — customer already replied in thread."
            task.updated_at = utcnow()
            db.commit()
            return _task_to_dict(task)

    now_utc = utcnow()
    msg_id: Optional[str] = None

    try:
        # Case A: Scheduled Deal Negotiation that hasn't started yet
        if task.task_type == "NEGOTIATE_DEAL" and (deal is None or deal.status == "pending"):
            if deal is None and task.deal_payload:
                dp = task.deal_payload
                created_d = deals.create_deal(
                    db,
                    task.workspace_id,
                    {
                        "title": dp.get("deal_title") or task.title,
                        "customer_name": task.customer_name,
                        "customer_phone": customer.phone,
                        "currency": dp.get("currency", "INR"),
                        "asking_price": dp["asking_price"],
                        "target_price": dp.get("target_price"),
                        "floor_price": dp["floor_price"],
                        "terms": dp.get("terms", ""),
                        "agent_id": task.agent_id,
                    },
                )
                task.deal_id = created_d["id"]
                deal = db.get(WhatsAppDeal, task.deal_id)
            if deal:
                res = deals.start_deal_negotiation(
                    db,
                    workspace_id=task.workspace_id,
                    deal_id=deal.id,
                    custom_opening=task.instructions or None,
                )
                msg_id = res.get("message_id")
                task.last_result = f"Launched scheduled negotiation for '{deal.title}'."
        else:
            # Case B: Custom Task, Self-Reminder, or Recurring Follow-up
            if task.task_type == "CUSTOM_TASK" and not (conv.subject or "").startswith("TASK:"):
                conv.subject = f"TASK: {task.instructions or task.title}"[:250]
                db.commit()
            body_text = _compose_followup_message(db, task, conv, customer, deal)
            resp = bridge.dispatch_whatsapp_text(conn, to_phone=customer.phone, message=body_text)
            msg_id = resp.get("messages", [{}])[0].get("id") or f"wamid.sched_{uuid.uuid4().hex[:10]}"
            out_msg = WhatsAppMessage(
                id=msg_id,
                workspace_id=task.workspace_id,
                connection_id=conn.id,
                conversation_id=conv.id,
                direction="outbound",
                from_phone=conn.display_phone_number or conn.phone_number_id,
                to_phone=customer.phone,
                message_type="text",
                body=body_text,
                status="sent",
                extra_data={**resp, "sender_type": "ai", "scheduled_task_id": task.id},
                created_at=now_utc,
            )
            db.add(out_msg)
            db.commit()
            db.refresh(out_msg)
            inbox.update_conversation_on_message(db, conv, out_msg)
            task.last_result = f"Sent scheduled message: {body_text[:140]}"

        task.run_count += 1
        task.last_run_at = now_utc
        task.last_message_id = msg_id
        task.last_error = None
        next_dt = _compute_next_run(task, now_utc)
        if next_dt is None:
            task.status = "completed"
        else:
            task.next_run_at = next_dt
            task.status = "scheduled"
        task.updated_at = utcnow()
        db.commit()
        db.refresh(task)

        reports.refresh_customer_report(db, task.workspace_id, customer.id, use_llm=False)
        return _task_to_dict(task)
    except Exception as exc:
        task.last_run_at = now_utc
        task.last_error = str(exc)[:480]
        task.updated_at = utcnow()
        db.commit()
        db.refresh(task)
        return _task_to_dict(task)


def run_due_tasks(limit: int = 20, *, now_utc: Optional[datetime] = None) -> list[dict[str, Any]]:
    """Poll and execute any scheduled tasks whose next_run_at <= now."""
    db = open_session()
    if db is None:
        return []
    try:
        cutoff = now_utc or utcnow()
        if cutoff.tzinfo is not None:
            cutoff = cutoff.astimezone(timezone.utc).replace(tzinfo=None)

        due_ids = list(
            db.scalars(
                select(WhatsAppScheduledTask.id)
                .where(
                    WhatsAppScheduledTask.status == "scheduled",
                    WhatsAppScheduledTask.next_run_at <= cutoff,
                )
                .order_by(asc(WhatsAppScheduledTask.next_run_at))
                .limit(limit)
            )
        )
        results: list[dict[str, Any]] = []
        for tid in due_ids:
            try:
                results.append(execute_single_task(db, tid))
            except Exception as exc:
                logger.warning("Scheduled task %s execution failed: %s", tid, exc)
        return results
    finally:
        db.close()


_worker_task: Optional[asyncio.Task[None]] = None


async def _scheduler_loop(poll_seconds: float = 15.0) -> None:
    while True:
        try:
            await asyncio.sleep(poll_seconds)
            executed = await asyncio.to_thread(run_due_tasks, 20)
            if executed:
                logger.info("PONDO scheduler executed %d due WhatsApp task(s).", len(executed))
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.debug("PONDO scheduler loop error: %s", exc)


def start_background_scheduler(poll_seconds: float = 15.0) -> None:
    global _worker_task
    if _worker_task is None or _worker_task.done():
        _worker_task = asyncio.create_task(_scheduler_loop(poll_seconds))


async def stop_background_scheduler() -> None:
    global _worker_task
    if _worker_task is not None and not _worker_task.done():
        _worker_task.cancel()
        try:
            await _worker_task
        except asyncio.CancelledError:
            pass
    _worker_task = None
