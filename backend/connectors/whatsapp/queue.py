"""SQL-backed WhatsApp batch delivery. One leased send per workspace at a time."""
import asyncio
import logging
import uuid
from .restrictions import dispatch_attempt, workspace_block, contact_block
from datetime import timedelta

from sqlalchemy import select, update

from db.base import open_session, utcnow
from db.models import WhatsAppConnection, WhatsAppMessage
from db.whatsapp import Batch, Recipient, SendSlot
from . import bridge, delivery, inbox, sheets
from .client import WhatsAppApiError, accepted_id, actionable_error

log = logging.getLogger(__name__)
INTERVAL = 3
LEASE = timedelta(minutes=5)
UNCERTAIN = "UNKNOWN: Delivery was interrupted. Check the WhatsApp chat before sending again."


def sender_key(conn):
    if not conn:
        return None
    if bridge.is_bridge_connection(conn):
        phone = (conn.display_phone_number or "").strip()
        return f"bridge:{phone}" if phone else None
    phone_number_id = (conn.phone_number_id or "").strip()
    return f"meta:{phone_number_id}" if phone_number_id else None


PERSONAL_BLOCK = "Personal WhatsApp is for disposable demo SIMs only. Bulk messaging is blocked to protect your number. Connect Meta Cloud API."


def unavailable(db, workspace, conn, sender=None, *, bulk=False):
    if not conn or conn.status != "connected":
        return "Reconnect WhatsApp in Connectors, then resume this batch."
    if bulk and bridge.is_bridge_connection(conn):
        return PERSONAL_BLOCK
    current_key = sender_key(conn)
    if current_key is None:
        return "Personal WhatsApp number is not synced yet. Reconnect in Connectors."
    if sender and current_key != sender:
        return "The linked sender changed. Reconnect the original WhatsApp number."
    return workspace_block(db, workspace, conn)


def _claim(db):
    now = utcnow()
    candidate = db.execute(select(Batch.id, Batch.workspace_id)
        .join(SendSlot, SendSlot.workspace_id == Batch.workspace_id)
        .where(Batch.state == "running", SendSlot.available_at <= now)
        .order_by(SendSlot.available_at, Batch.started_at, Batch.id).limit(1)).first()
    if not candidate:
        return None
    batch_id, workspace = candidate
    owner = uuid.uuid4().hex
    if not db.execute(update(SendSlot).where(
            SendSlot.workspace_id == workspace, SendSlot.available_at <= now
    ).values(available_at=now + LEASE, owner=owner)).rowcount:
        db.rollback()
        return None
    batch = db.get(Batch, batch_id)
    if not batch or batch.state != "running":
        db.rollback()
        return None
    # A crashed worker may have posted before dying. Never replay unknown sends.
    from .restrictions import mark_unknown
    from . import reviews
    from db.models import WhatsAppCustomer
    stale = select(Recipient).where(Recipient.batch_id == batch_id, Recipient.state == "sending",
        Recipient.claimed_at <= now - LEASE)
    for abandoned in list(db.scalars(stale)):
        customer = db.scalar(select(WhatsAppCustomer).where(WhatsAppCustomer.workspace_id == workspace,
            WhatsAppCustomer.phone.in_((abandoned.phone, abandoned.phone.lstrip("+")))))
        if customer:
            reviews.lock_contact(db, customer)
        db.refresh(abandoned)
        if abandoned.state == "sending":
            abandoned.state, abandoned.error = "failed", UNCERTAIN
            if customer:
                mark_unknown(customer, f"batch:{batch_id}:{abandoned.row_number}", "interrupted")
    db.flush()
    row = db.scalar(select(Recipient).where(Recipient.batch_id == batch_id, Recipient.state == "pending")
                    .order_by(Recipient.row_number).limit(1))
    if row is None:
        batch.state = "complete"
        db.execute(update(SendSlot).where(SendSlot.owner == owner).values(owner=None, available_at=now))
        db.commit()
        return None
    row.state, row.claimed_at = "sending", now
    db.commit()
    return batch, row, owner


def _release(db, batch, row, owner, delay):
    # A late worker must never unlock somebody else's lease.
    db.execute(update(SendSlot).where(SendSlot.workspace_id == batch.workspace_id,
        SendSlot.owner == owner).values(owner=None, available_at=utcnow()+timedelta(seconds=delay)))
    if row.state != "pending" and not db.scalar(select(Recipient.row_number).where(
            Recipient.batch_id == batch.id, Recipient.state == "pending").limit(1)):
        batch.state = "complete"
    db.commit()


def run_one(db):
    claim = _claim(db)
    if not claim:
        return False
    batch, row, owner = claim
    wid = batch.workspace_id
    delay = INTERVAL
    try:
        conn = db.scalar(select(WhatsAppConnection).where(WhatsAppConnection.workspace_id == wid))
        reason = unavailable(db, wid, conn, batch.sender, bulk=True)
        if reason:
            batch.state, batch.reason, row.state = "paused", reason, "pending"
        else:
            fields = row.fields
            name = sheets.contact_name(fields)
            customer = inbox.get_or_create_customer(db, wid, row.phone, name[:180])
            from . import reviews
            if block := contact_block(db, customer):
                row.state, row.error = "cancelled", block
                _release(db, batch, row, owner, 0)
                return True
            conversation = inbox.get_or_create_conversation(db, wid, conn.id, customer.id, conn.agent_id, reopen=False)
            text, values = sheets.render(batch.pattern, fields, bool(batch.template))
            # Customer resolution, thread creation and rendering may span commits.
            # Re-read the reservation under the inbound STOP lock immediately before
            # either adapter runs. Keep this transaction through message persistence.
            reviews.lock_contact(db, customer)
            db.expire_all()
            slot = db.get(SendSlot, wid)
            if not slot or slot.owner != owner:
                db.rollback()
                return False
            if row.state != "sending":
                _release(db, batch, row, owner, 0)
                return True
            reason = unavailable(db, wid, conn, batch.sender, bulk=True)
            if block := contact_block(db, customer):
                row.state, row.error = "cancelled", block
            elif batch.state != "running" or reason:
                row.state = "pending"
                if reason:
                    batch.state, batch.reason = "paused", reason
            elif conversation.status in ("paused", "closed", "human_handling") or conversation.handler_type in ("paused", "human"):
                row.state, row.error = "cancelled", "Conversation is paused or handled by a human."
            if row.state != "sending":
                _release(db, batch, row, owner, 0)
                return True
            if bridge.is_bridge_connection(conn):
                try:
                    reviews.propose(db, conn, customer, conversation, f"batch:{batch.id}:{row.row_number}", text, row=row)
                except ValueError as exc:
                    row.state, row.error = "cancelled", str(exc)
                _release(db, batch, row, owner, 0)
                return True
            kind = "text"
            with dispatch_attempt(db, customer, f"batch:{batch.id}:{row.row_number}"):
                if batch.template:
                    params = [{"type": "text", "text": v} for v in values]
                    components = [{"type": "body", "parameters": params}] if params else None
                    result, kind = bridge.dispatch_whatsapp_template_or_text(
                        conn, to_phone=row.phone, template_name=batch.template, language_code=batch.language,
                        fallback_text=text, components=components)
                    text = f"[Template: {batch.template} ({batch.language})] " + ", ".join(values)
                else:
                    result = bridge.dispatch_whatsapp_text(conn, to_phone=row.phone, message=text)
                row.message_id, row.state, row.error = accepted_id(result), "sent", None
            msg = WhatsAppMessage(id=row.message_id, workspace_id=wid, connection_id=conn.id,
                conversation_id=conversation.id, direction="outbound", body=text, status="sent",
                from_phone=conn.display_phone_number or conn.phone_number_id, to_phone=row.phone,
                message_type=kind, extra_data={"sender_type": "human", "batch_id": batch.id},
                created_at=utcnow())
            from . import reminders
            reminders.schedule(db, batch, row, customer, msg)
            db.add(msg)
            inbox.update_conversation_on_message(db, conversation, msg, commit=False)
    except WhatsAppApiError as exc:
        log.warning("Batch send workspace=%s batch=%s row=%s code=%s status=%s trace=%s",
                    wid, batch.id, row.row_number, exc.code, exc.status, exc.fbtrace_id)
        reason = actionable_error(exc)
        if exc.code in (190, 401, 403, 409, 429, 130429, 131056) or exc.status in (401, 403, 429):
            batch.state, batch.reason, row.state = "paused", reason, "pending"
            delay = max(60, min(exc.retry_after, 86400)) if exc.status == 429 or exc.code in (429, 130429, 131056) else INTERVAL
        else:
            row.state, row.error = "failed", reason
            if exc.transient or exc.code in (0, 502):
                batch.state, batch.reason = "paused", "Provider unavailable. Check WhatsApp before resuming."
                delay = max(15, min(exc.retry_after, 86400))
    except Exception:
        db.rollback()
        log.exception("Batch send interrupted workspace=%s owner=%s", wid, owner)
        if row.state == "sending" and db.get(SendSlot, wid).owner == owner:
            row.state, row.error = "failed", UNCERTAIN
            batch.state, batch.reason = "paused", UNCERTAIN
    _release(db, batch, row, owner, delay)
    return True


def tick(maintenance=False):
    db = open_session()
    if db is None:
        return
    with db:
        if maintenance:
            from . import reminders, service, reviews
            reviews.reconcile_interrupted(db)
            service.recover_pending(db)
            delivery.reconcile(db)
            reminders.prepare_due(db)
        run_one(db)


async def worker():
    iteration = 0
    while True:
        try:
            await asyncio.to_thread(tick, iteration % 10 == 0)
        except Exception:
            log.exception("WhatsApp batch worker tick failed")
        iteration += 1
        await asyncio.sleep(1)
