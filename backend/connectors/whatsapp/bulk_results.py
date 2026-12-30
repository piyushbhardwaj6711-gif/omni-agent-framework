"""Read-only, source-linked outreach results. No LLM or delivery calls."""
from collections import Counter
import re

from sqlalchemy import and_, func, select
from sqlalchemy.orm import aliased

from db.models import SalesLead, WhatsAppCustomer as Customer, WhatsAppMessage as Message, WhatsAppConversation as Thread
from db.whatsapp import Batch, CampaignReminder, ContactStop, ImportedContact as Link, Recipient as Row
from .imports import context
from .phones import e164

SENT = {"sent", "read", "delivered", "replied"}


class SelectionError(ValueError):
    pass


def _select(rows, selector):
    """Exact identities only. Reject the entire selection on any ambiguity."""
    query = selector.strip().casefold().rstrip("?.!")
    if query in ("", "overall", "everyone", "all", "all contacts", "whole batch"):
        return rows
    if query in ("no reply", "no replies", "unanswered", "not replied"):
        return [r for r in rows if r["no_reply"]]
    if query in ("replied", "failed", "read", "delivered", "sent", "pending", "review", "cancelled"):
        if query == "replied":
            return [r for r in rows if r["replied"]]
        return [r for r in rows if r["status"] == query]
    if query in ("opted out", "opt outs"):
        return [r for r in rows if r["opted_out"]]
    if query in ("one person", "a person", "group", "a group", "one contact"):
        raise SelectionError("Which contacts? Give the full names, numbers or sheet rows.")
    by_row = bool(re.match(r"^rows?\s+", query))
    query = re.sub(r"^(?:rows?|group|contacts?|people)\s+", "", query)
    parts = re.split(r"\s*(?:,|&|\band\b)\s*", query)
    if not 1 <= len(parts) <= 100:
        raise SelectionError("Choose up to 100 contacts, or ask for the overall report.")
    if any(not p for p in parts):
        raise SelectionError("Include a name or row number for each contact.")
    matches = {}
    for part in dict.fromkeys(parts):
        if by_row:
            found = [r for r in rows if str(r["row_number"]) == part]
        elif re.fullmatch(r"[+0-9 ()-]+", part):
            try:
                phone = e164(part)
            except ValueError as exc:
                raise SelectionError("Use a full WhatsApp number with its country code.") from exc
            found = [r for r in rows if r["phone"] == phone and r["status"] != "duplicate"]
        else:
            found = [r for r in rows if part and r["name"].casefold() == part and r["status"] != "duplicate"]
        if len(found) != 1:
            raise SelectionError("I couldn’t match every contact uniquely. Use a full number or the sheet row numbers.")
        matches[found[0]["row_number"]] = found[0]
    return list(matches.values())


def report(db, batch, selector=""):
    wid = batch.workspace_id
    sent, reply = aliased(Message), aliased(Message)
    # Older deployments sometimes credited one reply to multiple campaigns.
    # Do not count that reply in any individual campaign until resolved.
    ambiguous = select(Link.reply_id).join(Batch).where(
        Batch.workspace_id == wid, Link.reply_id.is_not(None)).group_by(Link.reply_id).having(func.count() > 1)
    query = (select(Row.row_number, Row.fields, Row.phone, Row.state, Row.error, Customer.name,
                    Customer.extra_data, ContactStop.phone, reply.body, reply.created_at, sent.id, Thread.id, CampaignReminder.state)
        .select_from(Row).where(Row.batch_id == batch.id)
        .outerjoin(CampaignReminder, and_(CampaignReminder.batch_id == Row.batch_id,
                   CampaignReminder.row_number == Row.row_number, CampaignReminder.workspace_id == wid))
        .outerjoin(Link, and_(Link.batch_id == Row.batch_id, Link.row_number == Row.row_number))
        .outerjoin(Customer, and_(Customer.id == Link.customer_id, Customer.workspace_id == wid))
        .outerjoin(ContactStop, and_(ContactStop.workspace_id == wid, ContactStop.phone == Row.phone))
        .outerjoin(sent, and_(sent.id == Row.message_id, sent.workspace_id == wid, sent.direction == "outbound"))
        .outerjoin(Thread, and_(Thread.id == sent.conversation_id, Thread.customer_id == Customer.id,
                                Thread.workspace_id == wid))
        .outerjoin(reply, and_(reply.id == Link.reply_id, reply.workspace_id == wid,
                               reply.connection_id == sent.connection_id, reply.conversation_id == Thread.id,
                               reply.direction == "inbound", reply.id.not_in(ambiguous)))
        .order_by(Row.row_number))
    rows = []
    for number, fields, phone, state, error, name, data, stop, body, date, mid, thread, reminder in db.execute(query):
        accepted = bool(mid and state in SENT)
        confirmed = accepted and state == "replied" and date is not None
        rows.append(dict(row_number=number, name=context(fields).get("name") or name or "",
            phone=phone, status="pending" if state == "sending" else state, error=error,
            reminder=reminder, accepted=accepted, replied=confirmed, no_reply=accepted and state != "replied",
            opted_out=bool(stop), first_reply=" ".join(body.split())[:240] if confirmed and body else None,
            replied_at=date if confirmed else None, thread=thread if confirmed else None,
            lead_id=((data or {}).get("sales_context") or {}).get("lead_id") if accepted else None))
    rows = _select(rows, selector)
    ids = list({r["lead_id"] for r in rows if r["lead_id"]})
    stages = {}
    for i in range(0, len(ids), 500):
        for lid, details in db.execute(select(SalesLead.id, SalesLead.details).where(
                SalesLead.workspace_id == wid, SalesLead.id.in_(ids[i:i+500]))):
            if details.get("source") == "whatsapp":
                stages[lid] = details.get("status")
    # Show current contact context separately from the first campaign reply.
    # Only fetch text for the visible selection, with no per-row database loop.
    visible = rows[:100]
    threads = {r["thread"] for r in visible if r["thread"]}
    latest = {}
    if threads:
        ordered = select(Message.conversation_id, Message.body, Message.created_at,
            func.row_number().over(partition_by=Message.conversation_id,
                order_by=(Message.created_at.desc(), Message.id.desc())).label("position")
        ).where(Message.workspace_id == wid, Message.direction == "inbound",
                Message.conversation_id.in_(threads)).subquery()
        latest = {m.conversation_id: m for m in db.execute(select(ordered).where(ordered.c.position == 1))}
    for r in visible:
        last = latest.get(r.pop("thread"))
        if last and last.created_at > r["replied_at"]:
            r.update(latest_contact_message=" ".join(last.body.split())[:240], latest_at=last.created_at)
        r["lead_status"] = stages.get(r.pop("lead_id"))
    totals = {k: sum(r[k] for r in rows) for k in ("accepted", "replied", "no_reply", "opted_out")}
    accepted, replied = totals["accepted"], totals["replied"]
    return dict(batch_id=batch.id, filename=batch.filename, selected=len(rows), **totals,
                uncertain=accepted-replied-totals["no_reply"],
                reply_rate=round(100*replied/accepted, 1) if accepted else None,
                reminders=dict(Counter(r["reminder"] for r in rows if r["reminder"])),
                counts=dict(Counter(r["status"] for r in rows)),
                qualified=sum(s == "QUALIFIED" for s in stages.values()),
                won=sum(s == "WON" for s in stages.values()),
                contacts=visible, truncated=len(rows)>100)
