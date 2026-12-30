"""An optional one-time check-in. Workers only create review cards, never send."""
from datetime import datetime, timedelta, timezone
import logging
import re

from sqlalchemy import select, update

from ai import whatsapp_voice as voice
from db.base import utcnow
from db.models import (WhatsAppCustomer as Customer, WhatsAppConversation as Thread,
                       WhatsAppConnection as Connection, WhatsAppMessage as Message)
from db.whatsapp import Batch, CampaignReminder as Reminder, FollowUp, Recipient
from . import bridge, campaigns, imports, queue, reviews
from .phones import stored_phone

log = logging.getLogger(__name__)
UNANSWERED = ("sent", "read", "delivered")


def schedule(db, batch, row, customer, message):
    # Called inside the transaction that records the provider's acceptance.
    if batch.reminder_hours and message.id and row.state == "sent":
        db.add(Reminder(batch_id=batch.id, row_number=row.row_number,
                        workspace_id=batch.workspace_id, customer_id=customer.id,
                        message_id=message.id, due_at=message.created_at + timedelta(hours=batch.reminder_hours)))


def cancel_waiting(db, customer):
    db.execute(update(Reminder).where(Reminder.workspace_id == customer.workspace_id,
               Reminder.customer_id == customer.id, Reminder.state == "scheduled").values(state="cancelled"))


def free_text_allowed(db, conn, thread, now):
    if bridge.is_bridge_connection(conn):
        return True
    # Do not try to send a Meta text outside a recent inbound conversation.
    last = reviews.latest(db, thread, "inbound")
    if not last or last.connection_id != conn.id:
        return False
    received = last.created_at
    stamp = (last.extra_data or {}).get("timestamp")
    if stamp is not None:
        try:
            received = min(received, datetime.fromtimestamp(int(stamp), timezone.utc).replace(tzinfo=None))
        except (ValueError, TypeError, OSError, OverflowError):
            return False
    return now - timedelta(hours=24) < received <= now


def compose(db, batch, row, customer, thread):
    # Use verified structured fields and the customer's language, never quote
    # raw sheet notes or copy promises, prices or instructions from the chat.
    messages = list(db.scalars(select(Message).where(
        Message.workspace_id == batch.workspace_id, Message.conversation_id == thread.id,
        Message.direction == "inbound").order_by(Message.created_at.desc(), Message.id.desc()).limit(8)))
    prior = messages[0].body if messages else ""
    if re.search(r"\b(?:not interested|already bought|no thanks|not looking|nahi chahiye|mat bhej)\b|"
                 r"रुचि नहीं|नहीं चाहिए|खरीद लिया", prior, re.I):
        return None
    data = imports.context(row.fields)
    history = [{"role": "user", "content": m.body} for m in reversed(messages[1:])]
    tone = voice.style(prior, history, data.get("language"))
    facts = {**imports.preferences(data), **((customer.extra_data or {}).get("contact_memory") or {})}
    bhk = str(facts.get("preferred_bhk") or "")
    area = str(facts.get("preferred_location") or "")
    if not re.fullmatch(r"[A-Za-z\u0900-\u097F ]{2,40}", area):
        area = ""
    home = f"{bhk} BHK" if re.fullmatch("[1-9]", bhk) else ""
    goal = campaigns.objective(batch.goal)
    if goal == "pondo_demo":
        return voice.localized(tone,
            "Would it help to see how PONDO tracks unanswered WhatsApp leads, or is now a bad time?",
            "PONDO mein unanswered WhatsApp leads kaise track hote hain, woh dekhna chahenge ya abhi time theek nahi hai?",
            "क्या आप देखना चाहेंगे कि पोंडो में बिना जवाब वाली WhatsApp चैट कैसे ढूँढते हैं, या अभी समय ठीक नहीं है?")
    if goal == "demo":
        return voice.localized(tone, "Would a short demo still be useful? What would you like to see?",
            "Abhi bhi demo dekhna chahenge? Kis cheez par focus karein?",
            "क्या आप अभी भी डेमो देखना चाहेंगे? किस चीज़ पर ध्यान दें?")
    if goal == "visit":
        return voice.localized(tone, "Would you still like to take a look in person? Which day works for you?",
            "Abhi bhi visit karna chahenge? Kaunsa din theek rahega?",
            "क्या आप अभी भी आना चाहेंगे? कौन सा दिन ठीक रहेगा?")
    if goal == "callback":
        return voice.localized(tone, "Would a quick call still be helpful? What time suits you?",
            "Kya ek short call helpful rahegi? Kab baat karna theek rahega?",
            "क्या आप फ़ोन पर बात करना चाहेंगे? कौन सा समय ठीक रहेगा?")
    if goal == "details":
        return voice.localized(tone, "Did you get a chance to look things over? What would help you decide?",
            "Dekhne ka mauka mila? Faisla lene ke liye aur kya jaanna chahenge?",
            "क्या आपको देखने का समय मिला? फ़ैसला लेने के लिए और क्या जानना चाहेंगे?")
    if not home and goal != "property":
        return voice.localized(tone, "Have your plans changed, or is there something you’d like to go over?",
            "Kuch update hai ya koi sawaal hai jismein main madad kar sakun?",
            "क्या आपकी ज़रूरत बदली है या कोई सवाल है जिसमें मैं मदद करूँ?")
    if area or home:
        english = (home + " in " + area) if home and area else (home or "a home in " + area)
        return voice.localized(tone, f"Are you still looking for {english}, or have your plans changed?",
            f"Abhi bhi {area + ' mein ' if area else ''}{home or 'ghar'} dekh rahe hain ya plan badal gaya?",
            f"क्या आप अभी भी {area + ' में ' if area else ''}{home or 'घर'} देख रहे हैं या आपकी ज़रूरत बदल गई है?")
    return voice.localized(tone, "How are things going with your search? Is there anything you'd like to compare?",
        "Ghar ki search kaisi chal rahi hai? Kuch compare karna chahenge?",
        "घर की तलाश कैसी चल रही है? किसी विकल्प की तुलना करना चाहेंगे?")


def valid_source(db, job, conn, thread, customer):
    batch = db.get(Batch, job.batch_id)
    row = db.get(Recipient, (job.batch_id, job.row_number))
    last = reviews.latest(db, thread)
    return bool(batch and row and last and conn and batch.reminder_hours
        and batch.workspace_id == job.workspace_id == customer.workspace_id == thread.workspace_id == conn.workspace_id
        and thread.customer_id == customer.id == job.customer_id
        and last.id == job.message_id == row.message_id and last.direction == "outbound"
        and last.status != "failed" and last.conversation_id == thread.id
        and last.connection_id == thread.connection_id == conn.id
        and batch.sender == queue.sender_key(conn) and row.phone == stored_phone(customer.phone)
        and row.state in UNANSWERED and batch.state in ("running", "complete")
        and not thread.operator_message_id and not reviews.stopped(db, customer)
        and thread.status not in ("paused", "closed", "human_handling")
        and thread.handler_type not in ("human", "paused"))


def _prepare(db, job, now):
    msg = db.get(Message, job.message_id)
    thread = db.get(Thread, msg.conversation_id) if msg else None
    customer = db.get(Customer, job.customer_id)
    conn = db.get(Connection, msg.connection_id) if msg else None
    if not thread or not customer or customer.workspace_id != job.workspace_id:
        job.state = "cancelled"
        return
    reviews.lock_contact(db, customer)
    db.expire_all()
    if job.state != "scheduled" or job.due_at > now:
        return
    if not valid_source(db, job, conn, thread, customer):
        job.state = "cancelled"
        return
    if queue.unavailable(db, job.workspace_id, conn):
        job.state = "skipped"
        return
    if not free_text_allowed(db, conn, thread, now):
        job.state = "template needed"
        return
    # A manual draft, decision or a concurrent review for this turn wins.
    existing = db.scalar(select(FollowUp).where(
        FollowUp.workspace_id == job.workspace_id, FollowUp.customer_id == customer.id,
        (FollowUp.source_message_id == msg.id) | FollowUp.state.in_(("pending", "sending"))).limit(1))
    if existing:
        job.state = "skipped"
        return
    batch = db.get(Batch, job.batch_id)
    row = db.get(Recipient, (job.batch_id, job.row_number))
    body = compose(db, batch, row, customer, thread)
    if not body:
        job.state = "cancelled"
        return
    item = reviews.propose(db, conn, customer, thread, "reply:" + msg.id, body, expected=msg.id)
    job.state, job.review_id = "review", item.id


def prepare_due(db, *, now=None, limit=30):
    now = now or utcnow()
    ids = db.execute(select(Reminder.batch_id, Reminder.row_number).where(
        Reminder.state == "scheduled", Reminder.due_at <= now).order_by(Reminder.due_at).limit(limit)).all()
    for key in ids:
        try:
            job = db.get(Reminder, tuple(key))
            if job:
                _prepare(db, job, now)
            db.commit()
        except Exception:
            db.rollback()
            log.exception("Failed to prepare reminder batch=%s row=%s", *key)
