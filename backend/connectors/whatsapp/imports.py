"""Atomic promotion of validated spreadsheet rows into workspace contact memory."""
import re
import uuid

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from db.models import WhatsAppCustomer as Customer
from db.whatsapp import Batch, ImportedContact, Recipient

COLUMNS = {"name", "city", "area", "location", "language", "preferences", "preference",
           "bhk", "budget", "budget_lakhs", "notes", "last_message", "requirements", "context"}


def context(fields):
    result = {}
    for label, value in fields.items():
        key = re.sub(r"[\s-]+", "_", label.lower().strip())
        if key in COLUMNS and value:
            result[key] = " ".join(str(value).split())[:300]
    from .sheets import contact_name
    name = contact_name(fields)
    if name:
        result["name"] = " ".join(name.split())[:180]
    return result


def preferences(data):
    facts = {}
    location = data.get("location") or data.get("area") or data.get("city")
    if location and re.fullmatch(r"[\w .,'-]{1,70}", location):
        facts["preferred_location"] = location
    bhk = re.fullmatch(r"([1-9])\s*(?:bhk)?", data.get("bhk", ""), re.I)
    if bhk:
        facts["preferred_bhk"] = int(bhk[1])
    price = re.fullmatch(r"₹?\s*(\d{1,6}(?:\.\d+)?)\s*(lakh[s]?|lac[s]?|l|cr(?:ore)?s?)?",
                         data.get("budget_lakhs") or data.get("budget", ""), re.I)
    if price and (price[2] or data.get("budget_lakhs")) and float(price[1]) > 0:
        facts["preferred_budget_lakhs"] = float(price[1]) * (100 if (price[2] or "").lower().startswith("cr") else 1)
    return facts


def save(db, batch):
    if not db.execute(update(Batch).where(Batch.id == batch.id, Batch.state == "preview")
                      .values(state="imported")).rowcount:
        db.refresh(batch)
        return
    last = 0
    try:
        while True:
            rows = list(db.scalars(select(Recipient).where(
                Recipient.batch_id == batch.id, Recipient.state == "valid", Recipient.row_number > last
            ).order_by(Recipient.row_number).limit(300)))
            if not rows:
                break
            last = rows[-1].row_number
            numbers = [v for r in rows for v in (r.phone, r.phone[1:])]
            known = {c.phone.lstrip("+"): c for c in db.scalars(select(Customer).where(
                Customer.workspace_id == batch.workspace_id, Customer.phone.in_(numbers)))}
            links = []
            for row in rows:
                phone = row.phone[1:]
                c = known.get(phone)
                created = c is None
                profile = context(row.fields)
                if created:
                    c = Customer(id="wcust-" + uuid.uuid4().hex, workspace_id=batch.workspace_id,
                                 phone=phone, name=f"WhatsApp {phone[-4:]}")
                    db.add(c)
                if profile.get("name") and (not c.name or c.name.startswith("WhatsApp ")):
                    c.name = profile["name"][:180]
                extra = c.extra_data or {}
                c.extra_data = {**extra, "import_context": {**extra.get("import_context", {}), **profile}}
                links.append(ImportedContact(batch_id=batch.id, row_number=row.row_number,
                                             customer_id=c.id, created=created))
            db.flush()
            db.add_all(links)
            db.flush()
        if not last:
            raise HTTPException(422, "No valid contacts. Check the phone column and country codes.")
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Another import updated these contacts. Retry to match existing records.") from exc
