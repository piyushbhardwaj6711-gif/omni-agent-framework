"""Authenticated preview, enqueue, monitoring and export endpoints."""
import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from connectors.dependencies import ConnectorActor, require_connector_permission
from db.base import get_db, utcnow
from db.models import WhatsAppConnection
from db.whatsapp import Batch, CampaignReminder, FollowUp, ImportedContact, Recipient, SendSlot
from . import bridge, imports, queue, sheets

router = APIRouter(prefix="/whatsapp/batches")
READ = Depends(require_connector_permission("conversations:read"))
WRITE = Depends(require_connector_permission("batches:start"))
EXPORT = Depends(require_connector_permission("batches:export"))


class Goal(BaseModel):
    goal: str = Field(min_length=3, max_length=500)


class Enqueue(BaseModel):
    reminder_hours: Optional[Literal[4, 12, 24, 48, 72]] = None
    goal: Optional[str] = Field(None, max_length=500)
    pattern: str = Field(max_length=4096)
    template: Optional[str] = Field(None, pattern=r"^[a-zA-Z0-9_]{1,128}$")
    language: str = Field("en_US", pattern=r"^[a-zA-Z_]{2,16}$")
    consent: bool


def find(db, actor, batch_id):
    batch = db.scalar(select(Batch).where(Batch.id == batch_id, Batch.workspace_id == actor.workspace_id))
    if not batch or batch.state == "removed":
        raise HTTPException(404, "Batch not found.")
    return batch


def describe(batch):
    return dict(id=batch.id, filename=batch.filename, goal=batch.goal, reminder_hours=batch.reminder_hours, state=batch.state, created_at=batch.created_at,
                phone_column=batch.phone_column, local_india=batch.local_india, reason=batch.reason)


def _import(db, workspace, data, filename, phone_column, local_india):
    try:
        headers, column, records = sheets.parse(data, filename, phone_column, local_india)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    batch = Batch(id=uuid.uuid4().hex, workspace_id=workspace, filename=filename,
                  headers=headers, phone_column=column, local_india=local_india)
    db.add(batch)
    db.flush()
    db.execute(insert(Recipient), [dict(batch_id=batch.id, **row) for row in records])
    db.commit()
    return describe(batch)


@router.post("/preview", status_code=201)
async def preview(request: Request, filename: str = Query(min_length=1, max_length=180),
                  phone_column: str = Query("", max_length=100), local_india: bool = False,
                  actor: ConnectorActor = WRITE, db: Session = Depends(get_db)):
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > sheets.MAX_BYTES:
            raise HTTPException(413, "Choose a spreadsheet of 5 MB or less.")
        data.extend(chunk)
    return await run_in_threadpool(_import, db, actor.workspace_id, bytes(data), filename, phone_column, local_india)


@router.get("")
def batches(actor: ConnectorActor = READ, db: Session = Depends(get_db)):
    query = select(Batch).where(Batch.workspace_id == actor.workspace_id, Batch.state != "removed").order_by(Batch.created_at.desc())
    return [describe(b) for b in db.scalars(query.limit(100))]


@router.get("/{batch_id}")
def detail(batch_id: str, status: str = "", offset: int = Query(0, ge=0),
           limit: int = Query(50, ge=1, le=100), actor: ConnectorActor = READ, db: Session = Depends(get_db)):
    batch = find(db, actor, batch_id)
    counts = dict(db.execute(select(Recipient.state, func.count()).where(
        Recipient.batch_id == batch.id).group_by(Recipient.state)).all())
    if "sending" in counts:
        counts["pending"] = counts.get("pending", 0) + counts.pop("sending")
    query = select(Recipient).where(Recipient.batch_id == batch.id)
    saved = dict(db.execute(select(ImportedContact.created, func.count()).where(
        ImportedContact.batch_id == batch.id).group_by(ImportedContact.created)).all())
    unanswered = ("sent", "delivered", "read")
    if status == "no_reply":
        query = query.where(Recipient.state.in_(unanswered))
    elif status:
        query = query.where(Recipient.state.in_(["pending", "sending"] if status == "pending" else [status]))
    rows = list(db.scalars(query.order_by(Recipient.row_number).offset(offset).limit(limit)))
    reminders = {r.row_number: {"state": r.state, "due_at": r.due_at} for r in db.scalars(
        select(CampaignReminder).where(CampaignReminder.batch_id == batch.id,
            CampaignReminder.workspace_id == actor.workspace_id,
            CampaignReminder.row_number.in_([row.row_number for row in rows])))} if batch.reminder_hours else {}
    return {**describe(batch), "headers": batch.headers, "counts": counts,
            "created": saved.get(True, 0), "existing": saved.get(False, 0),
            "no_reply": sum(counts.get(key, 0) for key in unanswered),
            "personal": (batch.sender or "").startswith("bridge:"),
            "pattern": batch.pattern, "template": batch.template, "language": batch.language,
            "rows": [dict(row_number=r.row_number, phone=r.phone, fields=r.fields, error=r.error,
                          reminder=reminders.get(r.row_number),
                          no_reply=r.state in unanswered, status="pending" if r.state == "sending" else r.state,
                          message_id=r.message_id, updated_at=r.updated_at) for r in rows]}


@router.get("/{batch_id}/report")
def results(batch_id: str, selector: str = Query("", max_length=2000),
            actor: ConnectorActor = READ, db: Session = Depends(get_db)):
    from .bulk_results import report, SelectionError
    try:
        return report(db, find(db, actor, batch_id), selector)
    except SelectionError as exc:
        raise HTTPException(422, str(exc)) from exc


def _ready(db, batch):
    conn = db.scalar(select(WhatsAppConnection).where(WhatsAppConnection.workspace_id == batch.workspace_id))
    reason = queue.unavailable(db, batch.workspace_id, conn, batch.sender, bulk=True)
    if reason:
        raise HTTPException(400 if reason == queue.PERSONAL_BLOCK else 409, reason)
    return conn


class Mapping(BaseModel):
    phone_column: str = Field(max_length=100)
    local_india: bool = False


@router.post("/{batch_id}/mapping")
def remap(batch_id: str, payload: Mapping, actor: ConnectorActor = WRITE, db: Session = Depends(get_db)):
    batch = find(db, actor, batch_id)
    if payload.phone_column not in batch.headers:
        raise HTTPException(422, "Choose the column containing WhatsApp numbers.")
    if not db.execute(update(Batch).where(Batch.id == batch.id, Batch.state == "preview").values(
            phone_column=payload.phone_column, local_india=payload.local_india)).rowcount:
        raise HTTPException(409, "Only an unsaved preview can be remapped.")
    seen = {}
    rows = db.scalars(select(Recipient).where(Recipient.batch_id == batch_id).order_by(Recipient.row_number))
    for row in rows:
        row.phone, row.state, row.error = sheets.classify(
            row.fields, payload.phone_column, payload.local_india, seen, row.row_number)
    db.commit()
    db.refresh(batch)
    return describe(batch)


@router.delete("/{batch_id}")
def remove_upload(batch_id: str, actor: ConnectorActor = WRITE, db: Session = Depends(get_db)):
    """Remove the stored sheet. Never erase contact history, opt-outs or approval evidence."""
    batch = find(db, actor, batch_id)
    original = batch.state
    if original == "running":
        raise HTTPException(409, "Pause sending before removing this file.")
    if not db.execute(update(Batch).where(Batch.id == batch_id, Batch.workspace_id == actor.workspace_id,
            Batch.state == original).values(state="removed")).rowcount:
        raise HTTPException(409, "The campaign changed. Refresh before removing it.")
    jobs = select(CampaignReminder.review_id).where(CampaignReminder.batch_id == batch_id,
        CampaignReminder.workspace_id == actor.workspace_id, CampaignReminder.review_id.is_not(None))
    sources = select(Recipient.message_id).where(Recipient.batch_id == batch_id, Recipient.message_id.is_not(None))
    linked = ((FollowUp.batch_id == batch_id) | FollowUp.id.in_(jobs) |
              FollowUp.source_message_id.in_(sources))
    if (db.scalar(select(Recipient.row_number).filter_by(batch_id=batch_id,state="sending").limit(1))
            or db.scalar(select(FollowUp.id).where(FollowUp.workspace_id == actor.workspace_id,
                linked, FollowUp.state == "sending").limit(1))):
        raise HTTPException(409, "A message is in progress. Wait for its status before removing this file.")
    db.execute(update(FollowUp).where(FollowUp.workspace_id == actor.workspace_id, linked,
        FollowUp.state == "pending").values(state="cancelled", reason="Upload removed.", decided_at=utcnow()))
    db.execute(delete(CampaignReminder).where(CampaignReminder.batch_id == batch_id))
    if original in ("preview", "imported"):
        db.execute(delete(ImportedContact).where(ImportedContact.batch_id == batch_id))
        db.execute(delete(Recipient).where(Recipient.batch_id == batch_id))
        db.delete(batch)
    else:
        # Keep delivery IDs for receipts and the conversation's sales objective.
        # Strip the sheet, private notes and all unsent rows.
        from .campaigns import objective
        batch.filename, batch.headers, batch.pattern, batch.goal = "", [], None, objective(batch.goal)
        batch.phone_column, batch.reason, batch.reminder_hours = "", None, None
        unsent = select(Recipient.row_number).where(Recipient.batch_id == batch_id, Recipient.message_id.is_(None))
        db.execute(delete(ImportedContact).where(ImportedContact.batch_id == batch_id,
                   ImportedContact.row_number.in_(unsent)))
        db.execute(delete(Recipient).where(Recipient.batch_id == batch_id, Recipient.message_id.is_(None)))
        db.execute(update(Recipient).where(Recipient.batch_id == batch_id).values(fields={}))
    db.commit()
    return {"removed": True}


@router.post("/{batch_id}/goal")
def save_goal(batch_id: str, payload: Goal, actor: ConnectorActor = WRITE, db: Session = Depends(get_db)):
    batch = find(db, actor, batch_id)
    if len(payload.goal.strip()) < 3:
        raise HTTPException(422, "Describe what you want this campaign to achieve.")
    changed = db.execute(update(Batch).where(Batch.id == batch.id, Batch.state.in_(("preview", "imported")))
                         .values(goal=payload.goal.strip()))
    if not changed.rowcount:
        raise HTTPException(409, "This campaign has already started.")
    db.commit()
    db.refresh(batch)
    return describe(batch)


@router.post("/{batch_id}/import")
def save_contacts(batch_id: str, actor: ConnectorActor = WRITE, db: Session = Depends(get_db)):
    batch = find(db, actor, batch_id)
    imports.save(db, batch)
    db.commit()
    return describe(batch)


@router.post("/{batch_id}/start", status_code=202)
def start(batch_id: str, payload: Enqueue, actor: ConnectorActor = WRITE, db: Session = Depends(get_db)):
    batch = find(db, actor, batch_id)
    if batch.state not in ("preview", "imported"):
        return describe(batch)  # Replayed confirmation cannot create duplicate work.
    saved_goal = batch.goal
    goal = (payload.goal if payload.goal is not None else batch.goal or "").strip()
    if len(goal) < 3:
        raise HTTPException(422, "Set the campaign goal before starting outreach.")
    if saved_goal and goal != saved_goal:
        raise HTTPException(409, "Campaign goal changed. Refresh and review it before starting.")
    if not payload.consent:
        raise HTTPException(422, "Confirm that recipients opted in to WhatsApp messages.")
    conn = _ready(db, batch)
    if payload.template and bridge.is_bridge_connection(conn):
        raise HTTPException(422, "Approved templates require the Meta connector.")
    # Validate the complete sheet before enqueuing any contact.
    valid = select(Recipient.row_number, Recipient.fields).where(Recipient.batch_id == batch.id,
                                                                Recipient.state == "valid")
    count = 0
    with db.execute(valid.execution_options(yield_per=250)) as records:
        for line, fields in records:
            try:
                sheets.render(payload.pattern, fields, bool(payload.template))
            except ValueError as exc:
                raise HTTPException(422, f"Row {line} — {exc}") from exc
            count += 1
    if not count:
        raise HTTPException(422, "This sheet has no valid contacts.")
    imports.save(db, batch)
    if not db.get(SendSlot, batch.workspace_id):
        try:
            with db.begin_nested():
                db.add(SendSlot(workspace_id=batch.workspace_id))
                db.flush()
        except IntegrityError:
            if not db.get(SendSlot, batch.workspace_id):
                raise
    claimed = db.execute(update(Batch).where(Batch.id == batch.id, Batch.state == "imported",
                                             Batch.goal == saved_goal).values(
        state="running", goal=goal, reminder_hours=payload.reminder_hours, pattern=payload.pattern, template=payload.template, language=payload.language,
        started_at=utcnow(), sender=queue.sender_key(conn)))
    if claimed.rowcount:
        db.execute(update(Recipient).where(Recipient.batch_id == batch.id, Recipient.state == "valid")
                   .values(state="pending"))
    else:
        db.refresh(batch)
        if batch.state == "imported":
            raise HTTPException(409, "Campaign goal changed. Refresh and review it before starting.")
    db.commit()
    db.refresh(batch)
    return describe(batch)


@router.post("/{batch_id}/{action}")
def control(batch_id: str, action: str, actor: ConnectorActor = WRITE, db: Session = Depends(get_db)):
    batch = find(db, actor, batch_id)
    if action == "pause" and batch.state == "running":
        state, reason = "paused", "Paused by an operator. A send already in progress may finish."
    elif action == "resume" and batch.state == "paused":
        _ready(db, batch)
        state, reason = "running", None
    else:
        raise HTTPException(409, "Refresh this batch to check its current state.")
    # A concurrent removal must win over a stale resume, even across workers.
    changed = db.execute(update(Batch).where(
        Batch.id == batch_id, Batch.workspace_id == actor.workspace_id,
        Batch.state == batch.state).values(state=state, reason=reason))
    if not changed.rowcount:
        raise HTTPException(409, "Campaign changed. Refresh before continuing.")
    db.commit()
    return describe(batch)


@router.get("/{batch_id}/export")
def export(batch_id: str, actor: ConnectorActor = EXPORT, db: Session = Depends(get_db)):
    batch = find(db, actor, batch_id)
    headers = batch.headers
    bind = db.get_bind()

    def lines():
        yield "\ufeff" + sheets.csv_line([*headers, "E.164", "Status", "Error", "Message ID", "Updated UTC", "Response"])
        query = select(Recipient).where(Recipient.batch_id == batch_id).order_by(Recipient.row_number)
        # FastAPI may close request dependencies before the response is streamed.
        with Session(bind) as stream_db:
            for row in stream_db.scalars(query.execution_options(yield_per=250)):
                state = "pending" if row.state == "sending" else row.state
                yield sheets.csv_line([*(row.fields.get(h) for h in headers), row.phone, state.title(),
                                       row.error, row.message_id, row.updated_at.isoformat(),
                                       "No reply yet" if state in ("sent", "delivered", "read") else
                                       "Replied" if state == "replied" else ""])

    return StreamingResponse(lines(), media_type="text/csv",
        headers={
            "Content-Disposition": f'attachment; filename="whatsapp-{batch.id}.csv"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        })
