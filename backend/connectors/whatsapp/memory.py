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
    "contact_permission": r"(?<!can i )(?<!may i )(?<!if i )(?<!don't )(?<!do not )(?<!never )\b(?:unsubscribe|stop messaging|do not contact|don't contact|opt out)\b(?!(?:\s+later|\s+anytime|\?))|^stop[.! ]*$",
}
REQUEST = re.compile(r"\?|\b(?:please|send|share|show|book|call|visit|remind|can you|could you)\b|(?:कृपया|भेज|दिखा|याद)", re.I)
STOP_WORDS = set(
    "this what with when that about need from where have please would could remember still were your tell you request recall "
    "earlier told again want know does there here some much many just also very then than them they their "
    "mera meri mere aur wali wala baat yaad hai hain tha thi kya ko se ka ki ke mein par pe bhi aap mujhe main hum nahi"
    .split()
)
_FILLER_TERMS = set("still told earlier flat house home option options thing things detail details info".split())


def _short(text, length=180):
    return " ".join(text.split())[:length]


REQUIREMENT_RE = re.compile(
    r"\b(?:wheelchair|ramp|step[- ]free|accessible entrance|accessibility|lift|elevator|"
    r"pet[- ]friendly|pets?|dogs?|cats?|"
    r"covered\s+parking|parking|car\s+park|garage|"
    r"vastu|east[- ]facing|west[- ]facing|north[- ]facing|south[- ]facing|"
    r"ground\s+floor|lower\s+floor|higher\s+floor|top\s+floor|"
    r"balcony|terrace|garden|no\s+brokerage|metro|school|hospital|furnished|semi[- ]furnished)\b|"
    r"(?:व्हीलचेयर|रैंप|लिफ्ट|सुगम|पार्किंग|पालतू|कुत्ता|बिल्ली|वास्तु|बालकनी|ग्राउंड\s*फ्लोर|मेट्रो|स्कूल|अस्पताल|फर्निश्ड)",
    re.IGNORECASE,
)
_NEGATED_REQ_RE = re.compile(
    r"\b(?:don['’]?t\s+(?:need|want)|do\s+not\s+(?:need|want)|no\s+need\s+for|no\s+longer\s+need|skip|remove)\b|"
    r"(?:नहीं\s+चाहिए|मत\s+चाहिए|ज़रूरत\s+नहीं|जरूरत\s+नहीं|अब\s+नहीं)",
    re.I,
)
_REQ_GROUPS = (
    ("wheelchair", re.compile(r"\b(?:wheelchair|ramp|step[- ]free|accessible|accessibility)\b|व्हीलचेयर|रैंप|सुगम", re.I)),
    ("lift", re.compile(r"\b(?:lift|elevator)\b|लिफ्ट", re.I)),
    ("pet", re.compile(r"\b(?:pet[- ]friendly|pets?|dogs?|cats?)\b|पालतू|कुत्ता|बिल्ली", re.I)),
    ("parking", re.compile(r"\b(?:parking|car\s+park|garage)\b|पार्किंग", re.I)),
    ("vastu", re.compile(r"\b(?:vastu|facing)\b|वास्तु", re.I)),
    ("ground_floor", re.compile(r"\bground\s+floor\b|ग्राउंड\s*फ्लोर", re.I)),
    ("balcony", re.compile(r"\b(?:balcony|terrace|garden)\b|बालकनी", re.I)),
)


def extract_requirements(text: str) -> list[str]:
    if not text or "?" in text:
        return []
    found: list[str] = []
    for clause in re.split(r"[.!।\n]+", text):
        c = _short(clause, 160)
        if not c or _NEGATED_REQ_RE.search(c):
            continue
        if REQUIREMENT_RE.search(c):
            found.append(c)
    return found


def _negated_req_groups(text: str) -> list[re.Pattern[str]]:
    if not text or "?" in text:
        return []
    removed: list[re.Pattern[str]] = []
    for clause in re.split(r"[.!।\n]+", text):
        if _NEGATED_REQ_RE.search(clause):
            for _name, pat in _REQ_GROUPS:
                if pat.search(clause):
                    removed.append(pat)
    return removed


def preference_text(text):
    """Keep customer statements separate from questions about a property."""
    # Preserve declarations embedded in a question, but never infer a budget
    # from "if I stretch", a historical amount, or another person's quote.
    explicit = []
    for clause in re.split(r"[.!?？।;\n](?!\d)", text):
        if re.search(r"\b(?:if|suppose|assuming|hypothetically|maybe|agar|would|could i|what if|was|used to|earlier)\b|अगर|यदि|पहले", clause, re.I):
            continue
        match = re.search(
            r"(?:\b(?:my|our|mera|hamara|updated|revised|new) (?:new |revised |updated )?budget"
            r"|(?:change|revise|update|reduce|raise|set|lower) (?:my |our )?budget|मेरा (?:नया )?बजट)"
            r"\s*(?:(?:is|now|to|ab|hai|actually|of|has changed to|अब|है|:|=)\s*)*"
            r"(?:₹|rs\.?)?\s*\d+(?:\.\d+)?\s*(?:lakhs?|lacs?|crores?|cr|l|लाख|करोड़)(?!\w)",
            clause, re.I)
        if match and not re.search(r"\b(?:is|was|remember|confirm|did i say)\s*$", clause[:match.start()],re.I):
            explicit.append(match.group())
    text = re.sub(r"(?i)(?:^|(?<=[.!?।;]))\s*(?:what if|if |suppose |agar |assuming |hypothetically |अगर |यदि )[^!?।;\n]*", " ", text)
    # Split declarative corrections before a trailing question, even without a comma.
    text = re.sub(r"(?i)(?<=\w)\s+(?=(?:any (?:options|suggestions|matches)|what (?:can|do)|"
                  r"can you|could you|koi (?:options?|flat)|क्या कोई)\b)", ". ", text)
    parts = re.split(
        r"(?<=[?？!।])\s*|\n+|(?<!\d)\.\s+|[,;]\s*(?=(?:can|could|is|are|what|any|do|"
        r"which|how|show|have|will|kya|koi|क्या|कोई)\s)", text, flags=re.I)
    statement = ". ".join(p for p in parts if not re.search(
        r"[?？]|\b(?:how much|is there|is it|can you confirm|what (?:is|was)|"
        r"another builder|they quoted|my friend|my neighbour|other builder|kitne ka|kitni hai)\b"
        r"|(?:कितने का|कितनी है|क्या है)", p, re.I))
    return ". ".join([statement, *[v for v in explicit if v not in statement]])


def _learn(facts, messages):
    facts = dict(facts)
    requests = list(facts.get("requests", []))
    requirements = list(facts.get("requirements", []))
    for msg in messages:
        if msg.direction != "inbound":
            continue
        note = f"{msg.created_at.date()} {_short(msg.body)}"
        statement = preference_text(msg.body)
        parsed = EXTRACTOR.extract_intent(statement, {})
        for neg_pat in _negated_req_groups(statement):
            requirements = [r for r in requirements if not neg_pat.search(r)]
            if facts.get("accessibility") and neg_pat.search(str(facts["accessibility"])):
                facts.pop("accessibility", None)
        for req_note in extract_requirements(statement):
            if req_note not in requirements:
                requirements.append(req_note)
            if re.search(r"\b(?:wheelchair|step[- ]free|accessible entrance|accessibility)\b|व्हीलचेयर|सुगम|रैंप", req_note, re.I):
                facts["accessibility"] = req_note
        for key in ("location", "bhk", "budget_lakhs"):
            value = parsed.get(key)
            if value and (not isinstance(value, float) or math.isfinite(value)):
                facts["preferred_" + key] = value
        for key, pattern in SIGNALS.items():
            if key == "budget" and not parsed.get("budget_lakhs"):
                continue
            if key == "contact_permission" and re.search(r"\b(?:don'?t\s+stop|do\s+not\s+stop|can\s+i\s+opt\s+out|later\?)\b", msg.body, re.I):
                continue
            if key in ("property", "location", "preference", "budget") and not statement:
                continue
            if re.search(pattern, msg.body, re.I if key != "location" else 0):
                facts[key] = note
        if REQUEST.search(msg.body) and note not in requests:
            requests.append(note)
    if requirements:
        facts["requirements"] = requirements[-10:]
    else:
        facts.pop("requirements", None)
    facts["requests"] = requests[-10:]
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

    raw_terms = [t for t in dict.fromkeys(re.findall(r"[A-Za-z0-9\u0900-\u097f]{3,}", current.body.lower())) if t not in STOP_WORDS]
    # Prioritize requirement words & rarer substantive keywords ahead of filler words
    priority_terms = [t for t in raw_terms if REQUIREMENT_RE.search(t) or t not in _FILLER_TERMS]
    filler_terms = [t for t in raw_terms if t not in priority_terms]
    terms = (priority_terms + filler_terms)[:8]
    matches = []
    if terms and (cursor or partial):
        older = query.where(Message.id.not_in([m.id for m in recent]), or_(*[
            Message.body.icontains(term[:60], autoescape=True) for term in terms]))
        matches = [dict(date=str(m.created_at.date()), direction=m.direction, text=_short(m.body, 300))
                   for m in db.scalars(older.order_by(Message.created_at.desc()).limit(4))]
    history = [{"role": "outbound" if m.direction == "outbound" else "user", "content": m.body} for m in recent]
    if recent and recent[-1].direction == "outbound" and recent[-1].conversation_id == conversation.id:
        reference = (recent[-1].extra_data or {}).get("knowledge_reference")
        if reference:
            history[-1]["knowledge_reference"] = reference
        # The most recent sent row can identify the subject, never the price.
        # A rendered template may not include the provider's actual wording.
        batch_id = (recent[-1].extra_data or {}).get("batch_id")
        if batch_id:
            history[-1]["campaign_opening"] = True
        if batch_id and recent[-1].message_type == "text":
            from db.whatsapp import Batch, ImportedContact, Recipient
            fields = db.scalar(select(Recipient.fields).join(Batch).join(ImportedContact,
                and_(ImportedContact.batch_id == Recipient.batch_id,
                     ImportedContact.row_number == Recipient.row_number)).where(
                Batch.workspace_id == wid, Batch.id == batch_id, ImportedContact.customer_id == cid,
                Recipient.message_id == recent[-1].id))
            if fields:
                names = {v.strip() for k,v in fields.items() if k.strip().casefold() in
                         ("project", "project_name", "project name") and isinstance(v, str) and v.strip()}
                if len(names) == 1:
                    history[-1]["campaign_project"] = names.pop()
    from .campaigns import current_goal, objective
    purpose = objective(current_goal(db, customer, conversation)) if "import_context" in (customer.extra_data or {}) else None
    db.commit()
    # Keep private spreadsheet notes and stale imported facts out of model inputs.
    return history, {"objective": purpose, "from_sheet": "import_context" in (customer.extra_data or {}),
                     "import_context": {"language": imported.get("language", "")}, "facts": facts, "summaries": summaries, "relevant_messages": matches}
