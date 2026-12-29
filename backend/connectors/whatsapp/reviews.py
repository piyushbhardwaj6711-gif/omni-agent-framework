"""One durable, exact-message decision per personal WhatsApp outreach."""
import logging
import re
import uuid
from .restrictions import dispatch_attempt, workspace_block, contact_block
from datetime import timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, StrictBool
from sqlalchemy import case, select, update
from sqlalchemy.orm import Session

from ai import whatsapp_voice as voice
from connectors.dependencies import ConnectorActor, require_connector_permission
from db.base import get_db, utcnow
from db.models import (InboundTurn, WhatsAppConnection as Connection, WhatsAppConversation as Thread,
                       WhatsAppCustomer as Customer, WhatsAppDeal as Deal,
                       WhatsAppMessage as Message, WhatsAppScheduledTask as Task)
from db.whatsapp import Batch, CampaignReminder, ContactStop, FollowUp, Recipient
from . import bridge, imports, inbox, queue
from .client import WhatsAppApiError, accepted_id, actionable_error
from .phones import stored_phone

router = APIRouter(prefix="/whatsapp/reviews")
READ = Depends(require_connector_permission("conversations:read"))
WRITE = Depends(require_connector_permission("reviews:approve"))
log = logging.getLogger(__name__)


class Draft(BaseModel):
    batch_id: str
    row_number: int


class ConversationDraft(BaseModel):
    conversation_id: str
    body: Optional[str] = None


class Confirmation(BaseModel):
    confirm: StrictBool
    phone: str
    body: str


def describe(item):
    return {"is_update": item.source_key.startswith("reply:"), **{k: getattr(item, k) for k in (
        "id", "phone", "body", "state", "reason", "task_id", "batch_id", "row_number",
        "created_at", "decided_at", "message_id", "reviewer_id", "conversation_id")}}


def lock_contact(db, customer):
    # A write obtains a row lock on SQL Server/Postgres and a writer lock on SQLite.
    db.execute(update(Customer).where(Customer.id == customer.id, Customer.workspace_id == customer.workspace_id)
               .values(last_seen_at=Customer.last_seen_at))
    db.refresh(customer)


def suppression_key(wid,phone):
    """Retain a keyed suppression token after erasure, never the erased number."""
    from config.settings import settings
    import hmac,base64
    key=settings.encryption_key or settings.jwt_secret
    if not key:
        raise RuntimeError("Configure a durable suppression key before erasure.")
    token=hmac.digest(key.encode(),("suppression/"+wid+"/"+phone).encode(),"sha256")
    return "#"+base64.urlsafe_b64encode(token).decode()[:15]


def suppressed(db,wid,phone):
    from config.settings import settings
    direct = db.get(ContactStop, (wid, phone))
    if direct or not (settings.encryption_key or settings.jwt_secret):
        return direct
    return db.get(ContactStop, (wid, suppression_key(wid, phone)))


def stopped(db, customer):
    return bool(suppressed(db,customer.workspace_id,stored_phone(customer.phone)) or
                (customer.extra_data or {}).get("contact_memory", {}).get("contact_permission"))


def latest(db, thread, direction=None):
    # Old databases may already contain duplicate threads for one phone.
    threads = select(Thread.id).where(Thread.workspace_id == thread.workspace_id,
                                      Thread.customer_id == thread.customer_id)
    q = select(Message).where(Message.workspace_id == thread.workspace_id, Message.conversation_id.in_(threads))
    if direction:
        q = q.where(Message.direction == direction)
    return db.scalar(q.order_by(Message.created_at.desc(), Message.id.desc()).limit(1))


def _finish(db, item, state, reason):
    from .scheduler import _compute_next_run

    item.state, item.reason = state, reason
    item.decided_at = item.decided_at or utcnow()
    db.execute(update(CampaignReminder).where(
        CampaignReminder.workspace_id == item.workspace_id, CampaignReminder.review_id == item.id,
        CampaignReminder.state == "review").values(state=state))
    if item.batch_id:
        row = db.get(Recipient, (item.batch_id, item.row_number))
        batch = db.get(Batch, item.batch_id)
        if batch and batch.workspace_id == item.workspace_id and row and row.phone == item.phone and row.state == "review":
            row.state, row.error, row.message_id = state, reason, item.message_id
    if item.task_id:
        task = db.get(Task, item.task_id)
        if (task and task.workspace_id == item.workspace_id and task.customer_id == item.customer_id
                and task.status == "awaiting_review"):
            task.last_result = reason or "Approved and sent."
            if state == "sent":
                task.run_count += 1
                task.last_message_id, task.last_run_at = item.message_id, utcnow()
                next_run = _compute_next_run(task, task.last_run_at)
                task.status = "scheduled" if next_run else "completed"
                if next_run:
                    task.next_run_at = next_run
            else:
                task.status = state if state in ("failed", "uncertain") else "cancelled"
    if item.deal_id:
        deal = db.scalar(select(Deal).filter_by(id=item.deal_id, workspace_id=item.workspace_id))
        if deal and stored_phone(deal.customer_phone) == item.phone:
            if state == "sent" and deal.status == "pending":
                deal.customer_id, deal.conversation_id = item.customer_id, item.conversation_id
                deal.connection_id, deal.status = item.connection_id, "negotiating"
            elif state != "sent" and deal.status == "pending":
                deal.status = "paused"
                deal.last_note = reason or "Opening message was not approved."


def reconcile_interrupted(db):
    """Quarantine abandoned reservations, never replay them. Lock in dispatch order."""
    from .restrictions import mark_unknown
    cutoff = utcnow() - timedelta(minutes=10)
    for model, field, state, clock in (
        (FollowUp, "state", "sending", FollowUp.decided_at),
        (Task, "status", "running", Task.updated_at),
        (InboundTurn, "dispatch_state", "dispatching", InboundTurn.created_at),
    ):
        expired = clock < cutoff
        if model is InboundTurn:
            expired = ((InboundTurn.lease_until.is_(None) & expired)
                       | (InboundTurn.lease_until < utcnow()))
        stale = select(model).where(getattr(model, field) == state, expired)
        for item in list(db.scalars(stale.limit(100))):
            cid = getattr(item, "customer_id", None)
            if model is InboundTurn:
                cid = db.scalar(select(Thread.customer_id).filter_by(
                    workspace_id=item.workspace_id, id=item.conversation_id))
            customer = db.scalar(select(Customer).filter_by(workspace_id=item.workspace_id, id=cid))
            if customer:
                lock_contact(db, customer)
            if not db.scalar(stale.filter_by(id=item.id).execution_options(populate_existing=True)):
                db.rollback()
                continue
            if customer and not customer.unknown_delivery_id:
                mark_unknown(customer, model.__tablename__ + ":" + item.id, "interrupted")
            if model is FollowUp:
                _finish(db, item, "uncertain", queue.UNCERTAIN)
            elif model is Task:
                item.status, item.last_error = "uncertain", queue.UNCERTAIN
            else:
                item.dispatch_state = "uncertain"
            db.commit()


def cancel_open(db, customer, reason):
    for item in db.scalars(select(FollowUp).where(
            FollowUp.workspace_id == customer.workspace_id, FollowUp.customer_id == customer.id,
            FollowUp.state.in_(("pending", "sending"))).execution_options(populate_existing=True)):
        _finish(db, item, "cancelled", reason)


def on_inbound(db, conn, customer, message):
    """Run under the contact lock, in the transaction recording the inbound message."""
    phone = stored_phone(customer.phone)
    wid = conn.workspace_id
    stop = voice.is_opt_out(message.body) or stopped(db, customer)
    reason = "Contact opted out." if stop else "Customer replied. Review the latest conversation."
    if stop and not suppressed(db,wid,phone):
        db.add(ContactStop(workspace_id=wid, phone=phone, message_id=message.id))
    from . import reminders
    reminders.cancel_waiting(db, customer)
    cancel_open(db, customer, reason)
    if stop:
        db.execute(update(Task).where(
            Task.workspace_id == wid,
            Task.status.in_(("scheduled", "paused", "running", "awaiting_review")),
            Task.customer_phone.in_((phone, phone[1:])),
        ).values(status="cancelled", last_result=reason))
        batches = select(Batch.id).where(Batch.workspace_id == wid, Batch.state.in_(("running", "paused")))
        db.execute(update(Recipient).where(Recipient.batch_id.in_(batches), Recipient.phone == phone,
            Recipient.state.in_(("pending", "sending"))).values(state="cancelled", error=reason)
            .execution_options(synchronize_session=False))
        db.execute(update(Deal).where(Deal.workspace_id == wid, Deal.customer_id == customer.id,
            Deal.status.in_(("negotiating", "pending"))).values(status="paused"))
    elif bridge.is_bridge_connection(conn):
        db.execute(update(Task).where(
            Task.workspace_id == wid,
            Task.status.in_(("scheduled", "paused", "running", "awaiting_review")),
            Task.customer_phone.in_((phone, phone[1:])),
            Task.stop_on_customer_reply.is_(True),
        ).values(status="cancelled", last_result=reason))
        batches = select(Batch.id).where(Batch.workspace_id == wid, Batch.state.in_(("running", "paused")))
        db.execute(update(Recipient).where(Recipient.batch_id.in_(batches), Recipient.phone == phone,
            Recipient.state.in_(("pending", "sending"))).values(state="cancelled", error=reason)
            .execution_options(synchronize_session=False))
    return stop


def unblock_contact_stop(db, workspace_id: str, phone: str, *, actor_user_id: Optional[str], reason: str) -> bool:
    """Audited explicit re-opt-in to lift an accidental ContactStop suppression."""
    norm = stored_phone(phone)
    stop_row = suppressed(db,workspace_id,norm)
    removed = False
    if stop_row is not None:
        db.delete(stop_row)
        removed = True
    customers = list(db.scalars(select(Customer).where(Customer.workspace_id == workspace_id)))
    for cust in customers:
        try:
            if stored_phone(cust.phone) != norm:
                continue
        except ValueError:
            continue
        extra = dict(cust.extra_data or {})
        cm = dict(extra.get("contact_memory") or {})
        if cm.pop("contact_permission", None):
            extra["contact_memory"] = cm
            cust.extra_data = extra
            removed = True
    if removed:
        from db.models import AuthAuditLog
        db.add(AuthAuditLog(
            id=f"aud-{uuid.uuid4().hex[:12]}",
            workspace_id=workspace_id,
            user_id=actor_user_id,
            event="whatsapp_contact_re_opted_in",
            detail={"phone": norm, "reason": (reason or "")[:300]},
            created_at=utcnow(),
        ))
        db.commit()
    return removed


def suggest(db, customer, thread):
    extra = customer.extra_data or {}
    data = extra.get("import_context", {})
    facts = {**imports.preferences(data), **(extra.get("contact_memory") or {})}
    prior = latest(db, thread, "inbound")
    tone = voice.style(prior.body if prior else "")
    if not prior:
        lang = data.get("language", "").lower()
        tone["language_code"] = {"hindi": "hi_devanagari", "hi": "hi_devanagari"}.get(lang, lang)
    known = voice.preference(facts)
    if known:
        return voice.localized(tone, f"Are you still looking for {known}, or have your plans changed?",
            f"Abhi bhi {known} dekh rahe hain ya plans badal gaye?",
            f"क्या आप अभी भी {known} देख रहे हैं या आपकी ज़रूरत बदल गई है?")
    return voice.localized(tone, "Did you get a chance to look at my last message? Happy to clarify anything.",
        "Pichhla message dekhne ka mauka mila? Koi sawaal ho toh bataiye.",
        "क्या आपको मेरा पिछला संदेश देखने का समय मिला? कोई सवाल हो तो बताइए।")


def propose(db, conn, customer, thread, key, body, *, task=None, deal=None, row=None, expected=None):
    lock_contact(db, customer)
    db.refresh(thread)
    wid = conn.workspace_id
    existing = db.scalar(select(FollowUp).filter_by(workspace_id=wid, source_key=key))
    if existing:
        return existing
    last = latest(db, thread)
    if block := contact_block(db, customer):
        raise ValueError(block)
    if thread.status in ("paused", "closed", "human_handling") or thread.handler_type in ("human", "paused"):
        raise ValueError("Conversation is paused or handled by a human.")
    if not body.strip() or len(body.strip()) > 4096 or voice.FALSE_IDENTITY.search(body):
        raise ValueError("Check the proposed text, length and AI identity.")
    if expected and (not last or last.id != expected):
        raise ValueError("This conversation changed. Read the latest message first.")
    if row:
        db.refresh(row)
        if row.state != "sending":
            raise ValueError(row.error or "This row has been cancelled.")
        row.state = "review"
    if task:
        db.flush()
        db.refresh(task)
        inbound = latest(db, thread, "inbound")
        if task.status != "running" or (inbound and inbound.created_at > (task.last_run_at or task.created_at)):
            raise ValueError("The task was cancelled or the customer replied.")
        task.status, task.last_result = "awaiting_review", "Review this message in WhatsApp Inbox before sending."
        task.last_error = None
    item = FollowUp(id=uuid.uuid4().hex, workspace_id=wid, customer_id=customer.id,
        conversation_id=thread.id, connection_id=conn.id, sender=queue.sender_key(conn),
        phone=stored_phone(customer.phone), source_key=key, source_message_id=last.id if last else None,
        body=body.strip(), task_id=task.id if task else None, deal_id=deal.id if deal else None,
        batch_id=row.batch_id if row else None, row_number=row.row_number if row else None)
    db.add(item)
    db.flush()
    return item


def check_outreach(db, customer):
    lock_contact(db, customer)
    if block := contact_block(db, customer):
        raise ValueError(block)


def check_direct_send(db, conn, customer, thread, body, *, manual=False):
    """Manual and test endpoints are not alternate approval endpoints."""
    check_outreach(db, customer)
    db.refresh(conn)
    db.refresh(thread)
    if conn.status != "connected" or thread.connection_id != conn.id or conn.workspace_id != customer.workspace_id:
        raise ValueError("The WhatsApp connection changed. Reopen this conversation.")
    if block := workspace_block(db, customer.workspace_id, conn, manual=manual):
        raise ValueError(block)
    if not manual and (thread.handler_type == "human" or thread.status in ("paused", "closed", "human_handling")):
        raise ValueError("human_handoff: Automation is paused for this conversation.")
    prior = select(FollowUp).filter_by(workspace_id=customer.workspace_id, customer_id=customer.id)
    proposal = db.scalar(prior.order_by(FollowUp.created_at.desc()).limit(1))
    last = latest(db, thread)
    if proposal:
        if (proposal.state in ("pending", "sending") or not last or last.direction != "inbound"
                or last.created_at <= proposal.created_at
                or " ".join(body.casefold().split()) == " ".join(proposal.body.casefold().split())):
            raise ValueError("This contact has a reviewed or pending proposal. Use Review messages for follow-ups.")
    if bridge.is_bridge_connection(conn) and last and last.direction == "outbound":
        raise ValueError("Personal WhatsApp follow-ups require a separate proposal and approval.")


def review_outreach(db, conn, customer, thread, body, instruction="", deal=None):
    """Only an explicit first-contact command may bypass the follow-up workflow."""
    check_outreach(db, customer)
    db.refresh(thread)
    db.refresh(conn)
    reason = queue.unavailable(db, customer.workspace_id, conn)
    if reason:
        raise ValueError(reason)
    if thread.handler_type in ("human", "paused") or thread.status in ("closed", "paused", "human_handling"):
        raise ValueError("This conversation is paused or with a human.")
    if voice.FALSE_IDENTITY.search(body):
        raise ValueError("AI-generated outreach cannot claim to be human.")
    if not bridge.is_bridge_connection(conn):
        if db.scalar(select(FollowUp.id).where(
                FollowUp.workspace_id == conn.workspace_id,
                FollowUp.customer_id == customer.id,
                FollowUp.state.in_(("pending", "sending")),
        ).limit(1)):
            raise ValueError("Reconnect the original personal account to review this outreach.")
        return None
    last = latest(db, thread)
    prior = db.scalar(select(FollowUp.id).filter_by(workspace_id=conn.workspace_id,
        customer_id=customer.id).limit(1))
    if deal and db.scalar(select(Task.id).where(Task.workspace_id == conn.workspace_id,
            Task.deal_id == deal.id, Task.status.in_(("scheduled", "paused", "awaiting_review"))).limit(1)):
        raise ValueError("Use the existing schedule in Automations or review its pending message in WhatsApp Inbox.")
    follow_up_re = r"\b(?:follow[ -]?up|following up|remind\w*|again|checking in|check in|circle back|nudge|phir|dobara)\b"
    haystack = instruction if (last is None and prior is None) else (instruction + " " + body)
    if not (last or prior or re.search(follow_up_re, haystack, re.I)):
        return None
    key = uuid.uuid5(uuid.NAMESPACE_URL, str((customer.id, last.id if last else None, body, deal.id if deal else None)))
    item = propose(db, conn, customer, thread, "outreach:" + key.hex, body, deal=deal)
    if item.state != "pending":
        raise ValueError("This proposal has already been decided. Check the review history.")
    db.commit()
    return item


@router.get("/questions")
def questions(actor: ConnectorActor = READ, db: Session = Depends(get_db)):
    records = db.execute(select(Thread, Customer, Message)
        .join(Customer, Customer.id == Thread.customer_id)
        .join(Message, Message.id == Thread.operator_message_id)
        .where(Thread.workspace_id == actor.workspace_id, Customer.workspace_id == actor.workspace_id,
               Message.workspace_id == actor.workspace_id, Message.conversation_id == Thread.id,
               Message.direction == "inbound").order_by(Message.created_at.desc()).limit(100))
    pending = list(records)
    # Only include the preceding outbound turn from this exact workspace and chat.
    previous = {}
    if pending:
        from sqlalchemy import func
        asked = {t.id: m for t, _, m in pending}
        from sqlalchemy.orm import aliased
        request = aliased(Message)
        ranked = (select(Message.conversation_id, Message.body,
                  func.row_number().over(partition_by=Message.conversation_id,
                    order_by=(Message.created_at.desc(), Message.id.desc())).label("position"))
            .join(request, request.conversation_id == Message.conversation_id)
            .where(Message.workspace_id == actor.workspace_id, request.workspace_id == actor.workspace_id,
                   request.id.in_([m.id for m in asked.values()]), Message.direction == "outbound",
                   Message.status != "failed", Message.created_at <= request.created_at).subquery())
        previous = {r.conversation_id:r.body for r in db.execute(select(ranked).where(ranked.c.position == 1))}
    return [dict(conversation_id=thread.id, message_id=message.id, phone=customer.phone,
                 name=customer.name, request=message.body, previous=previous.get(thread.id), received_at=message.created_at)
            for thread, customer, message in pending]


@router.get("")
def reviews(actor: ConnectorActor = READ, db: Session = Depends(get_db), offset: int = 0):
    # Do not expose drafts created by older versions with foreign deal IDs.
    local_deals = select(Deal.id).where(Deal.workspace_id == actor.workspace_id)
    return [describe(r) for r in db.scalars(select(FollowUp).where(FollowUp.workspace_id == actor.workspace_id,
        FollowUp.deal_id.is_(None) | FollowUp.deal_id.in_(local_deals))
        .order_by(case((FollowUp.state == "pending", 0), else_=1), FollowUp.created_at.desc(), FollowUp.id).offset(max(0, offset)).limit(100))]


@router.post("/draft")
def draft(request: Draft, actor: ConnectorActor = WRITE, db: Session = Depends(get_db)):
    batch = db.get(Batch, request.batch_id)
    if not batch or batch.state == "removed" or batch.workspace_id != actor.workspace_id:
        raise HTTPException(404, "Batch not found.")
    row = db.get(Recipient, (batch.id, request.row_number))
    if not row or row.state not in ("sent", "delivered", "read"):
        raise HTTPException(409, "Only unanswered messages can be followed up.")
    msg = db.get(Message, row.message_id)
    conn = db.get(Connection, msg.connection_id) if msg and msg.workspace_id == actor.workspace_id else None
    if not conn or not bridge.is_bridge_connection(conn) or batch.sender != queue.sender_key(conn):
        raise HTTPException(409, "Reconnect the original personal WhatsApp account.")
    thread = db.get(Thread, msg.conversation_id)
    if not thread or thread.workspace_id != actor.workspace_id:
        raise HTTPException(404, "Conversation not found.")
    customer = db.get(Customer, thread.customer_id)
    if not customer or customer.workspace_id != actor.workspace_id:
        raise HTTPException(404, "Customer not found.")
    try:
        item = propose(db, conn, customer, thread, "reply:" + msg.id, suggest(db, customer, thread), expected=msg.id)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    db.commit()
    return describe(item)


@router.post("/draft-conversation")
def draft_conversation(request: ConversationDraft, actor: ConnectorActor = WRITE, db: Session = Depends(get_db)):
    """Create a reviewable follow-up proposal for any personal WhatsApp conversation (no batch required)."""
    thread = db.scalar(select(Thread).where(Thread.id == request.conversation_id, Thread.workspace_id == actor.workspace_id))
    if not thread:
        raise HTTPException(404, "Conversation not found.")
    customer = db.scalar(select(Customer).where(Customer.id == thread.customer_id, Customer.workspace_id == actor.workspace_id))
    if not customer:
        raise HTTPException(404, "Customer not found.")
    conn = db.scalar(select(Connection).where(Connection.id == thread.connection_id, Connection.workspace_id == actor.workspace_id))
    if not conn or not bridge.is_bridge_connection(conn) or conn.status != "connected":
        raise HTTPException(409, "Connect your personal WhatsApp account first.")
    body = (request.body or "").strip() or suggest(db, customer, thread)
    last = latest(db, thread)
    key = uuid.uuid5(uuid.NAMESPACE_URL, f"conv:{thread.id}:{last.id if last else 'none'}:{body}")
    try:
        item = propose(db, conn, customer, thread, "manual:" + key.hex, body, expected=last.id if last else None)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    db.commit()
    return describe(item)


def _decide(db, actor, review_id, confirmation=None):
    if not actor.user_id:
        raise HTTPException(403, "Sign in as a workspace operator to review messages.")
    item = db.scalar(select(FollowUp).filter_by(id=review_id, workspace_id=actor.workspace_id))
    if not item:
        raise HTTPException(404, "Proposal not found.")
    if confirmation and (not confirmation.confirm or confirmation.phone != item.phone or confirmation.body != item.body):
        raise HTTPException(409, "Review the exact number and message before approving.")
    customer = db.scalar(select(Customer).where(Customer.id == item.customer_id, Customer.workspace_id == actor.workspace_id))
    if not customer:
        raise HTTPException(409, "Customer record is no longer available.")
    lock_contact(db, customer)
    if not db.execute(update(FollowUp).where(FollowUp.id == review_id, FollowUp.workspace_id == actor.workspace_id, FollowUp.state == "pending")
            .values(state="sending" if confirmation else "rejected", reviewer_id=actor.user_id,
                    decided_at=utcnow())).rowcount:
        raise HTTPException(409, "This proposal is no longer pending. Refresh the review list.")
    db.refresh(item)
    if not confirmation:
        _finish(db, item, "rejected", "Rejected by operator.")
    db.commit()
    return item


@router.post("/{review_id}/reject")
def reject(review_id: str, actor: ConnectorActor = WRITE, db: Session = Depends(get_db)):
    return describe(_decide(db, actor, review_id))


def _send_reviewed(db, item):
    # Reservation is already durable. Never retry an interrupted provider call on restart.
    customer = db.scalar(select(Customer).filter_by(id=item.customer_id, workspace_id=item.workspace_id))
    if not customer:
        raise HTTPException(409, "Customer record is no longer available.")
    lock_contact(db, customer)
    db.expire_all()
    if item.state != "sending":
        raise HTTPException(409, "Proposal cancelled before dispatch.")
    conn = db.scalar(select(Connection).filter_by(id=item.connection_id, workspace_id=item.workspace_id))
    thread = db.scalar(select(Thread).filter_by(id=item.conversation_id, workspace_id=item.workspace_id))
    task = db.scalar(select(Task).filter_by(id=item.task_id, workspace_id=item.workspace_id)) if item.task_id else None
    deal = db.scalar(select(Deal).filter_by(id=item.deal_id, workspace_id=item.workspace_id)) if item.deal_id else None
    last = latest(db, thread) if thread else None
    reason = queue.unavailable(db, item.workspace_id, conn, item.sender, bulk=bool(item.batch_id))
    reason = reason or contact_block(db, customer)
    if not reason and item.batch_id:
        batch = db.get(Batch, item.batch_id)
        row = db.get(Recipient, (item.batch_id, item.row_number))
        if not batch or batch.workspace_id != item.workspace_id or batch.state in ("removed","paused") or not row or row.state != "review":
            reason = "Batch paused or recipient changed."
    from . import reminders
    job = db.scalar(select(CampaignReminder).filter_by(workspace_id=item.workspace_id, review_id=item.id))
    if not reason and job and (
            not thread or job.state != "review" or job.message_id != item.source_message_id
            or item.source_key != "reply:" + job.message_id
            or not reminders.valid_source(db, job, conn, thread, customer)
            or not reminders.free_text_allowed(db, conn, thread, utcnow())):
        reason = "This reminder is no longer eligible. Check the conversation and messaging window."
    if not reason and ((not job and not bridge.is_bridge_connection(conn)) or conn.workspace_id != item.workspace_id
            or not thread or thread.customer_id != customer.id or thread.connection_id != conn.id
            or thread.status in ("paused", "closed", "human_handling") or thread.handler_type in ("human", "paused")
            or stored_phone(customer.phone) != item.phone
            or (last.id if last else None) != item.source_message_id
            or (item.task_id and (not task or task.status != "awaiting_review" or task.customer_id != customer.id
                or task.sender_key != item.sender or task.connection_id != conn.id))
            or (item.deal_id and (not deal or deal.status not in ("pending", "negotiating")
                or stored_phone(deal.customer_phone) != item.phone or deal.customer_id not in (None, customer.id)))):
        reason = "Conversation, task or consent changed. Check the latest messages."
    if reason:
        _finish(db, item, "cancelled", reason)
        db.commit()
        raise HTTPException(409, reason)
    try:
        with dispatch_attempt(db, customer, "review:" + item.id):
            response = bridge.dispatch_whatsapp_text(conn, to_phone=item.phone, message=item.body)
            item.message_id = accepted_id(response)
    except Exception as exc:
        log.exception("Personal WhatsApp dispatch failed review=%s workspace=%s", item.id, item.workspace_id)
        reason = actionable_error(exc) if isinstance(exc, WhatsAppApiError) else queue.UNCERTAIN
        _finish(db, item, "failed", reason)
        db.commit()
        raise HTTPException(502, reason) from exc
    msg = Message(id=item.message_id, workspace_id=item.workspace_id, connection_id=conn.id,
        conversation_id=thread.id, direction="outbound", body=item.body, status="sent",
        from_phone=conn.display_phone_number or conn.phone_number_id, to_phone=item.phone, message_type="text",
        extra_data={"sender_type": "human", "review_id": item.id, "reviewer_id": item.reviewer_id,
                    "batch_id": item.batch_id, "task_id": item.task_id}, created_at=utcnow())
    db.add(msg)
    inbox.update_conversation_on_message(db, thread, msg, commit=False)
    _finish(db, item, "sent", None)
    if item.batch_id:
        reminders.schedule(db, batch, row, customer, msg)
    db.commit()
    return describe(item)


@router.post("/{review_id}/approve")
def approve(review_id: str, confirmation: Confirmation, actor: ConnectorActor = WRITE, db: Session = Depends(get_db)):
    return _send_reviewed(db, _decide(db, actor, review_id, confirmation))
