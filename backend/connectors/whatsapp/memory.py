"""Contact memory with keyset checkpoints and bounded, extractive recall.

All raw messages stay in the inbox. Compaction does not call external models or
copy speculative model output into customer facts.
"""
import re
import math

from ai.mock_provider import MockAIProvider

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError

from db.models import (WhatsAppConversation as Thread, WhatsAppMessage as Message,
                       WhatsAppDeal as Deal, WhatsAppScheduledTask as Task)
from db.whatsapp import MemoryBlock as Block

EXTRACTOR = MockAIProvider()
WINDOW = 12
BLOCK_SIZE = 24
SIGNALS = {
    "budget": r"\bbudget\b|₹|\b(?:lakh|lac|crore|cr|price)\b",
    "property": r"\b(?:\d\s*bhk|apartment|villa|plot|flat|furnished|bedroom)\b",
    "location": r"\b(?:location|located|near|area|locality|neighbou?rhood|move to|in [A-Z][a-z]{2,})\b",
    "preference": r"\b(?:prefer|want|need|only|avoid|don't|looking for|pasand|chahiye)\b",
    "timing": r"\b(?:tomorrow|week|month|morning|evening|after|before|deadline|schedule)\b",
    "identity": r"\b(?:my name is|call me|my email|my number)\b|@",
    "contact_permission": r"\b(?:unsubscribe|stop messaging|do not contact|don't contact|opt out)\b|^stop[.! ]*$",
}
REQUEST = re.compile(r"\?|\b(?:please|send|share|show|book|call|visit|remind|can you|could you)\b", re.I)
STOP_WORDS = set("this what with when that about need from where have please would could remember still were your tell".split())


def _short(text, length=180):
    return " ".join(text.split())[:length]


def _learn(facts, messages):
    facts = dict(facts)
    requests = list(facts.get("requests", []))
    for msg in messages:
        if msg.direction != "inbound":
            continue
        note = f"{msg.created_at.date()} {_short(msg.body)}"
        parsed = EXTRACTOR.extract_intent(msg.body, {})
        for key in ("location", "bhk", "budget_lakhs"):
            value = parsed.get(key)
            if value and (not isinstance(value, float) or math.isfinite(value)):
                facts["preferred_" + key] = value
        for key, pattern in SIGNALS.items():
            if re.search(pattern, msg.body, re.I if key != "location" else 0):
                facts[key] = note
        if REQUEST.search(msg.body) and note not in requests:
            requests.append(note)
    facts["requests"] = requests[-4:]
    return facts


def _summary(messages):
    # Keep the latest substantive customer requests and the final response.
    customer = [m for m in messages if m.direction == "inbound"]
    requests = [m for m in customer if REQUEST.search(m.body)]
    selected = {m.id for m in requests[-3:] + customer[-2:] + messages[-1:]}
    return f"{messages[0].created_at.date()} to {messages[-1].created_at.date()} | " + " | ".join(
        ("Customer " if m.direction == "inbound" else "Team ") + _short(m.body, 120)
        for m in messages if m.id in selected
    )


def _after(cursor):
    return or_(Message.created_at > cursor.until_at,
               and_(Message.created_at == cursor.until_at, Message.id > cursor.until_id))


def load(db, customer, conversation, current):
    wid, cid = customer.workspace_id, customer.id
    threads = select(Thread.id).where(Thread.workspace_id == wid, Thread.customer_id == cid)
    query = select(Message).where(
        Message.workspace_id == wid,
        or_(Message.conversation_id.in_(threads),
            and_(Message.conversation_id.is_(None), Message.direction == "outbound",
                 Message.to_phone.in_([customer.phone, "+" + customer.phone]))),
        Message.id != current.id, Message.status != "failed")
    blocks = select(Block).where(Block.workspace_id == wid, Block.customer_id == cid).order_by(
        Block.until_at.desc(), Block.until_id.desc())
    cursor = db.scalar(blocks.limit(1))
    facts = cursor.facts if cursor else {}
    # Page through the unsummarized tail only, including pre-upgrade history.
    while True:
        pending = query.where(_after(cursor)) if cursor else query
        rows = list(db.scalars(pending.order_by(Message.created_at, Message.id).limit(BLOCK_SIZE + WINDOW)))
        if len(rows) < BLOCK_SIZE + WINDOW:
            break
        group = rows[:BLOCK_SIZE]
        facts = _learn(facts, group)
        cursor = Block(workspace_id=wid, customer_id=cid, until_at=group[-1].created_at,
                       until_id=group[-1].id, summary=_summary(group), facts=facts)
        try:
            with db.begin_nested():
                db.add(cursor)
                db.flush()
        except IntegrityError:
            cursor = db.scalar(blocks.limit(1))
            if not cursor:
                raise
            facts = cursor.facts

    recent, partial = rows[-WINDOW:], rows[:-WINDOW]
    # Preserve whole turns when importing legacy messages larger than WhatsApp text.
    while len(recent) > 1 and sum(len(m.body) for m in recent) > WINDOW * 4096:
        partial.append(recent.pop(0))
    facts = _learn(facts, rows + [current])
    from .imports import preferences
    imported = (customer.extra_data or {}).get("import_context", {})
    for key, value in preferences(imported).items():
        facts.setdefault(key, value)
    facts.update({
        "latest_outbound_status": db.scalar(select(Message.status).where(
            Message.workspace_id == wid, Message.conversation_id.in_(threads),
            Message.direction == "outbound").order_by(Message.created_at.desc(), Message.id.desc()).limit(1)),
        "name": customer.name, "thread_status": conversation.status,
        "deals": [{"title": d.title, "status": d.status} for d in db.scalars(select(Deal).where(
            Deal.workspace_id == wid, Deal.customer_id == cid, Deal.status.not_in(("paused", "pending"))).order_by(Deal.updated_at.desc()).limit(3))],
        "follow_ups": [{"status": t.status, "when": t.next_run_at.isoformat()} for t in db.scalars(
            select(Task).where(Task.workspace_id == wid, Task.customer_id == cid)
            .order_by(Task.updated_at.desc()).limit(3))],
    })
    if customer.email:
        facts["email"] = customer.email
    customer.extra_data = {**(customer.extra_data or {}), "contact_memory": facts}
    summaries = [b.summary for b in reversed(list(db.scalars(blocks.limit(3))))]
    if partial:
        summaries.append(_summary(partial))

    terms = [t for t in dict.fromkeys(re.findall(r"[^\W_]{3,}", current.body.lower())) if t not in STOP_WORDS][:6]
    matches = []
    if terms and (cursor or partial):
        older = query.where(Message.id.not_in([m.id for m in recent]), or_(*[
            Message.body.icontains(term[:60], autoescape=True) for term in terms]))
        matches = [dict(date=str(m.created_at.date()), direction=m.direction, text=_short(m.body, 300))
                   for m in db.scalars(older.order_by(Message.created_at.desc()).limit(4))]
    db.commit()
    history = [{"role": "outbound" if m.direction == "outbound" else "user", "content": m.body} for m in recent]
    return history, {"import_context": imported, "facts": facts, "summaries": summaries, "relevant_messages": matches}
