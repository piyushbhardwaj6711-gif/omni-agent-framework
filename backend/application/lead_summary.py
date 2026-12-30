"""Read operator guidance from current tenant facts and holds, never cached model advice."""
from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from config.settings import settings
from core.types import LeadStatus
from db.base import open_session
from db.models import Workspace, WhatsAppConnection, WhatsAppCustomer, WhatsAppConversation
from db.whatsapp import ContactStop
from connectors.whatsapp.phones import stored_phone
from connectors.whatsapp.reviews import suppression_key


def phone_key(value):
    try:
        return stored_phone(value)
    except ValueError:
        return None


def restrictions(db, wid, contacts):
    """One set of tenant reads for a list of normalized phones, including erased contacts."""
    ws = db.get(Workspace, wid)
    conn = db.scalar(select(WhatsAppConnection).filter_by(workspace_id=wid))
    global_holds = []
    if not ws or ws.tenant_restricted:
        global_holds.append("Workspace restricted")
    if ws and ws.ai_kill_switch:
        global_holds.append("Emergency stop")
    if conn and conn.automation_paused:
        global_holds.append("Automation paused")
    if not conn or conn.status != "connected":
        global_holds.append("WhatsApp offline")
    stops = set(db.scalars(select(ContactStop.phone).where(ContactStop.workspace_id == wid)))
    result = {}
    for phone in contacts:
        holds = global_holds.copy()
        if not phone:
            holds.append("No verified phone")
        elif phone in stops or ((settings.encryption_key or settings.jwt_secret)
                               and suppression_key(wid, phone) in stops):
            holds.append("Opted out")
        result[phone] = holds
    # Avoid loading a workspace's entire chat memory to review one lead.
    phones = [alias for key in contacts if key for alias in (key, key.lstrip("+"))]
    query = select(WhatsAppCustomer.phone, WhatsAppCustomer.extra_data,
        WhatsAppCustomer.unknown_delivery_id, WhatsAppConversation.status).outerjoin(
            WhatsAppConversation, (WhatsAppConversation.customer_id == WhatsAppCustomer.id)
            & (WhatsAppConversation.workspace_id == wid)).where(WhatsAppCustomer.workspace_id == wid)
    rows = (row for i in range(0, len(phones), 500)
            for row in db.execute(query.where(WhatsAppCustomer.phone.in_(phones[i:i+500]))))
    data = {}
    for raw, extra, unknown, status in rows:
        phone = phone_key(raw)
        if not phone or phone not in result:
            continue
        data[phone] = extra or {}
        for flag, reason in (((data[phone].get("contact_memory") or {}).get("contact_permission"), "Opted out"),
                             (unknown, "UNKNOWN delivery"), (status == "human_handling", "Human handoff"),
                             (status == "paused", "Chat paused"), (status == "closed", "Chat closed")):
            if flag and reason not in result[phone]:
                result[phone].append(reason)
    return result, data


def summarize(lead, extra, holds):
    stated = extra.get("stated_sales_preferences") or {}
    dates = extra.get("sales_preference_dates") or {}
    memory = extra.get("contact_memory") or {}
    cutoff = datetime.now(timezone.utc) - timedelta(days=settings.knowledge_review_days)
    confirmed, unknown, conflicts, stale, sources = {}, [], [], [], {}
    for key, label, record in (("budget_max", "Budget (lakh)", lead.budget_max),
                              ("location", "Location", (lead.preferred_locations or [None])[0]),
                              ("bhk", "BHK", lead.bhk_preference), ("timeline", "Timeline", None)):
        value = stated.get(key)
        if value in (None, ""):
            unknown.append(label)
            continue
        stamp = dates.get(key)
        try:
            when = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            fresh = cutoff <= when <= datetime.now(timezone.utc)
        except (AttributeError, TypeError, ValueError):
            fresh = False
        sources[label] = stamp
        other = memory.get("preferred_budget_lakhs") if key == "budget_max" else None
        if any(v is not None and v != value for v in (record, other)):
            conflicts.append(label)
        elif not fresh:
            stale.append(label)
        else:
            confirmed[label] = value
    if "Opted out" in holds:
        action = "Do not contact. Keep this number suppressed."
    elif "UNKNOWN delivery" in holds:
        action = "Check provider history before any retry."
    elif holds:
        action = "Review restrictions in Inbox before taking action."
    elif conflicts or stale:
        action = "Review the latest customer statements before relying on these details."
    elif unknown:
        action = "Review the conversation for missing details before proposing an offer."
    else:
        action = "Compare confirmed preferences with verified offers."
    return dict(confirmed=confirmed, unknown=unknown, conflicts=conflicts, stale=stale,
                stated_at=sources, restrictions=holds, next_action=action, review_days=settings.knowledge_review_days)


def summaries(wid, leads):
    phones = {lead.id: phone_key(lead.phone) for lead in leads}
    with open_session() as db:
        reasons, data = restrictions(db, wid, set(phones.values()))
    output = {}
    for lead in leads:
        key = phones[lead.id]
        holds = reasons[key].copy()
        if lead.status in (LeadStatus.WON, LeadStatus.LOST):
            holds.append("Lead closed")
        output[lead.id] = summarize(lead, data.get(key, {}), holds)
    return output
