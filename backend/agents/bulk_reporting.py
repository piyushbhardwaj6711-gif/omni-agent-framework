"""Answer operator requests from delivery records before any send or model routing."""
import re

from sqlalchemy import func, select

from agents.base import AgentResponse
from auth.permissions import has_permission
from connectors.whatsapp.bulk_results import report, SelectionError, SENT
from db.base import open_session
from db.whatsapp import Batch, Recipient, ImportedContact, ContactStop


_HINT = ("Ask for one contact by full name or number, a group like “Bulk report rows 2, 5”, "
         "or “Bulk report overall”. Use “List campaigns” to switch sheets.")
_PROMPTS = ["Bulk report overall", "Bulk report no reply", "Bulk report replied", "List campaigns"]
_SCOPE = re.compile(r"\b(?:bulk(?:\s+(?:whatsapp|messag(?:es|ing)|send|campaign))?|campaign|batch)"
                    r"(?:\s+(?:ka|ki|ke|ke kya))?\s+(?:reports?|results?|updates?|status|performance|summary)\b"
                    r"|\b(?:reports?|results?|updates?|status|summary) (?:of|for|on) (?:my |the |latest )?"
                    r"(?:bulk(?: messages?)?|campaign|batch)\b", re.I)


def _answer(text, **meta):
    return AgentResponse(message=text, suggestions=_PROMPTS.copy(),
                         actions_taken=["checked_bulk_results"], metadata={"bulk_report": meta})


def _format(result, label):
    n = result["accepted"]
    rate = f' ({result["reply_rate"]:g}%)' if n else ""
    counts = result["counts"]
    lines = [f'{label} · {result["selected"]} rows',
             f'{n} accepted by WhatsApp · {result["replied"]} verified replies{rate} · '
             f'{result["no_reply"]} without a linked reply · {result["opted_out"]} opted out']
    other = [f"{count} {state}" for state, count in sorted(counts.items()) if state not in SENT]
    if other:
        lines.append(" · ".join(other))
    if result["uncertain"]:
        lines.append(f'{result["uncertain"]} replies lack unique evidence and are excluded from the rate.')
    lines.append(f'Current CRM records show {result["qualified"]} qualified and {result["won"]} won. '
                 'Replies include opt-outs. These records do not establish sales caused by this campaign.')
    if result.get("reminders"):
        lines.append("Reminders · " + " · ".join(f"{count} {state}" for state, count in sorted(result["reminders"].items())))
    for row in result["contacts"][:10]:
        name = row["name"] or ("…" + row["phone"][-4:] if row["phone"] else "Missing number")
        state = row["status"]
        if state == "replied" and not row["replied"]:
            state = "reply attribution uncertain"
        if row["opted_out"]:
            state += " · opted out"
        if row.get("reminder"):
            state += " · reminder " + row["reminder"]
        if row["lead_status"]:
            state += " · CRM " + row["lead_status"]
        if row["first_reply"]:
            state += f' · first reply “{row["first_reply"]}”'
            if row.get("latest_contact_message"):
                state += f' · latest in chat “{row["latest_contact_message"]}”'
        elif row["error"]:
            state += " · " + row["error"]
        lines.append(f'Row {row["row_number"]} · {name} · {state}')
    if result["selected"] > 10:
        lines.append("Showing the first 10 rows. Totals include the entire selection.")
    return "\n".join(lines + [_HINT])


def _overview(db, workspace, batches):
    sent = select(Recipient.batch_id, Recipient.row_number, Recipient.phone).join(Batch).where(
        Batch.workspace_id == workspace, Batch.state != "removed", Recipient.state.in_(SENT), Recipient.message_id.is_not(None))
    messages = sent.subquery()
    total, people = db.execute(select(func.count(), func.count(func.distinct(messages.c.phone)))
                               .select_from(messages)).one()
    matched = select(messages.c.phone, ImportedContact.reply_id).select_from(messages).join(
        ImportedContact, (ImportedContact.batch_id == messages.c.batch_id)
        & (ImportedContact.row_number == messages.c.row_number)).where(
            ImportedContact.reply_id.is_not(None)).subquery()
    replies, respondents = db.execute(select(func.count(func.distinct(matched.c.reply_id)),
                                            func.count(func.distinct(matched.c.phone)))).one()
    opted_out = db.scalar(select(func.count()).select_from(ContactStop).where(
        ContactStop.workspace_id == workspace, ContactStop.phone.in_(select(messages.c.phone))))
    rate = f" ({100*respondents/people:.1f}%)" if people else ""
    lines = [f"All campaigns · {total} accepted messages to {people} distinct numbers · "
             f"{respondents} numbers replied{rate} · {people-respondents} without a linked reply · "
             f"{opted_out} currently opted out. The {replies} distinct linked replies include opt-outs. "
             "These are not confirmed sales.",
             "Recent sheets (use the short ID after “Bulk report” to select one)"]
    for b in db.scalars(batches.limit(10)):
        lines.append(f"{b.id[:8]} · {b.filename} · {b.state}")
    return _answer("\n".join(lines), scope="all", accepted=total, contacts=people, replies=replies,
                   respondents=respondents, opted_out=opted_out)


def answer(workspace, text, context, role):
    q = " ".join(text.split()).strip(" .?!")
    scope = _SCOPE.search(q)
    previous = context.get("report_batch_id")
    overview = bool(re.fullmatch(r"(?:list|show)(?: my| all)? (?:campaigns|batches)|"
                                 r"(?:overall )?(?:report|results) (?:for|across) all campaigns", q, re.I))
    if re.fullmatch(r"how (?:did|is) (?:my |the |our )?(?:bulk (?:messages?|campaign)|campaign|batch) (?:do|doing|perform|performing)", q, re.I):
        selector = ""
    elif scope:
        selector = q[scope.end():].lstrip(" :-")
        if not selector:
            before = q[:scope.start()].strip()
            selector = before if before.lower() in ("no reply", "replied", "failed") else ""
    elif overview or re.fullmatch(r"(?:show (?:me )?)?(?:my )?overall (?:report|results)", q, re.I):
        selector = ""
    elif previous and re.fullmatch(r"(?:what.s the update|what is the update|overall|any updates|how did it go)", q, re.I):
        selector = ""
    elif previous and re.match(r"^(?:what about |how about |report for |rows? |group |who (?:replied|hasn.t replied)|no reply$)", q, re.I):
        selector = re.sub(r"^(?:what about |how about |report for )", "", q, flags=re.I)
    else:
        return None
    if not has_permission(role or "", "conversations:read"):
        return _answer("You need permission to read conversations to view these reports.")
    selector = re.sub(r"^(?:for|of|on)\s+", "", selector, flags=re.I)
    selector = {"who replied":"replied", "who hasn't replied":"no reply", "who hasn’t replied":"no reply",
                "kya hai":"", "dikhao":""}.get(selector.casefold(), selector)
    db = open_session()
    if db is None:
        return _answer("Campaign records are unavailable. Please try again later.")
    with db:
        batches = select(Batch).where(Batch.workspace_id == workspace, Batch.state != "removed").order_by(Batch.created_at.desc(), Batch.id)
        if overview or selector.casefold() in ("all campaigns", "all batches"):
            return _overview(db, workspace, batches)
        prefix = re.match(r"^(?:batch\s+)?([0-9a-f]{8}|[0-9a-f]{32})(?:\s+|$)", selector, re.I)
        if prefix:
            found = db.scalars(batches.where(Batch.id.startswith(prefix[1].lower())).limit(2)).all()
            if len(found) != 1:
                return _answer("I couldn’t identify that sheet. Ask for “List campaigns”.")
            batch = found[0]
            selector = re.sub(r"^for\s+", "", selector[prefix.end():], flags=re.I)
        elif previous and not re.search(r"\blatest\b", q, re.I):
            batch = db.scalar(batches.where(Batch.id == previous))
        else:
            batch = db.scalar(batches.where(Batch.started_at.is_not(None)).order_by(None)
                              .order_by(Batch.started_at.desc(), Batch.id).limit(1))
            if batch is None:
                batch = db.scalar(batches.limit(1))
            selector = re.sub(r"^latest\b\s*", "", selector, flags=re.I)
        if batch is None:
            return _answer("I couldn’t find a campaign in this workspace.")
        context["report_batch_id"] = batch.id
        try:
            result = report(db, batch, selector)
        except SelectionError as exc:
            return _answer(f"{exc} {_HINT}", batch_id=batch.id)
        label = f"{batch.filename} · {batch.id[:8]}"
        return _answer(_format(result, label), **{k:v for k,v in result.items() if k != "contacts"})
