"""Owner-managed public answers. An expired or withdrawn answer stays blocked."""
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ai import grounding
from api.middleware import get_tenant_context
from ai.whatsapp_voice import style
from application.knowledge import decline, lookup
from application import knowledge_files, retrieval
from application.retrieval import normalize
from config.settings import settings
from core.types import TenantContext
from db.base import get_db, utcnow
from db.models import BusinessAnswer

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


def editor(ctx: TenantContext = Depends(get_tenant_context)):
    if not settings.auth_required or not ctx.user_id or "owner" not in ctx.roles:
        raise HTTPException(403, "An authenticated workspace owner must approve public answers.")
    return ctx


class Entry(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=3, max_length=240)
    answer: str = Field(min_length=1, max_length=800)
    locator: str = Field(default="", max_length=80)


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    source: str = Field(min_length=1, max_length=240)
    expires_at: datetime
    approved_for_customers: Literal[True]


class PublicAnswer(Entry, Approval):
    pass


class Publication(Approval):
    entries: list[Entry] = Field(min_length=1, max_length=knowledge_files.MAX_PASSAGES)


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=240)


@router.post("/preview")
async def preview(request: Request, filename: str, actor: TenantContext = Depends(editor)):
    data = bytearray()
    async for part in request.stream():
        if len(data) + len(part) > knowledge_files.MAX_BYTES:
            raise HTTPException(413, "Choose a file up to 5 MB.")
        data.extend(part)
    try:
        return await run_in_threadpool(knowledge_files.preview, bytes(data), filename)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def _publish(data, entries, actor, db, *, replace):
    if data.expires_at.tzinfo is None:
        raise HTTPException(422, "Include an expiry with a timezone.")
    expires = data.expires_at.astimezone(timezone.utc).replace(tzinfo=None)
    if expires <= utcnow():
        raise HTTPException(422, "Approval must expire in the future.")
    keys = set()
    for n, entry in enumerate(entries, 1):
        entry.question = normalize(entry.question)
        if not 3 <= len(entry.question) <= 240 or entry.question in keys:
            raise HTTPException(422, f"Answer {n} needs a distinct question of 3–240 characters.")
        keys.add(entry.question)
        if retrieval.unsafe(entry.question + " " + entry.answer) or any(
                rule.search(entry.answer) for rule in (
                    grounding.FALSE_IDENTITY_RE, grounding.UNSUPPORTED_ACTION_RE, grounding.UNVERIFIED_BOOKING_RE)):
            raise HTTPException(422, f"Answer {n} cannot include private instructions, personal actions, identity or bookings.")
    indexes = retrieval.index(entries)
    for entry, index in zip(entries, indexes):
        row = db.get(BusinessAnswer, (actor.tenant_id, entry.question))
        if row is None:
            row = BusinessAnswer(workspace_id=actor.tenant_id, question=entry.question)
            db.add(row)
        elif not replace and row.expires_at > utcnow():
            raise HTTPException(409, f"Already approved — {entry.question}. Edit the existing answer instead.")
        row.answer, row.source, row.expires_at = entry.answer, data.source, expires
        row.approved_by, row.approved_at, row.retrieval = actor.user_id, utcnow(), index
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Review the current answer before publishing again.") from exc
    return {"published": len(entries), "embedded": sum("vector" in i for i in indexes)}


@router.post("/faqs")
@router.post("/publish")
def publish_many(data: Publication, actor: TenantContext = Depends(editor), db: Session = Depends(get_db)):
    return _publish(data, data.entries, actor, db, replace=False)


@router.put("/answers")
def publish(data: PublicAnswer, actor: TenantContext = Depends(editor), db: Session = Depends(get_db)):
    result = _publish(data, [data], actor, db, replace=True)
    return {**result, "question": data.question, "published": True}


@router.post("/ask")
def ask(data: Question, actor: TenantContext = Depends(editor), db: Session = Depends(get_db)):
    tone = style(data.question)
    result = lookup(actor.tenant_id, data.question, tone, db=db)
    answer, evidence = result or decline(tone, "unverified")
    return {"answer": answer, "evidence": evidence}


@router.get("/answers")
def answers(actor: TenantContext = Depends(editor), db: Session = Depends(get_db)):
    rows = db.scalars(select(BusinessAnswer).filter_by(workspace_id=actor.tenant_id)
                      .order_by(BusinessAnswer.question))
    return [{"question": r.question, "answer": r.answer, "source": r.source,
             "locator": (r.retrieval or {}).get("locator", ""),
             "semantic": retrieval.enabled() and (r.retrieval or {}).get("model") == settings.rag_embedding_model,
             "expires_at": r.expires_at.isoformat() + "Z", "active": r.expires_at > utcnow()} for r in rows]


@router.delete("/answers")
def withdraw(question: str, actor: TenantContext = Depends(editor), db: Session = Depends(get_db)):
    row = db.get(BusinessAnswer, (actor.tenant_id, normalize(question)))
    if not row:
        raise HTTPException(404, "No matching answer.")
    row.expires_at = utcnow()
    db.commit()
    return {"withdrawn": True}


from application import inventory
from db.models import KnowledgeDoc as Doc, KnowledgeChunk as Chunk, WorkspaceProperty as Property


@router.post("/upload", status_code=201)
async def upload(request: Request, filename: str, actor=Depends(editor), db:Session=Depends(get_db)):
    if not 0 < len(filename.strip()) <= 240:
        raise HTTPException(422,"Choose a file with a shorter name.")
    raw = bytearray()
    async for piece in request.stream():
        if len(raw)+len(piece)>15*1024*1024:
            raise HTTPException(413,"Choose a file under 15 MB.")
        raw.extend(piece)
    extracted = await run_in_threadpool(inventory.extract,filename,bytes(raw))
    return await run_in_threadpool(inventory.save,db,actor.tenant_id,filename,extracted)


def owned(db,model,key,actor):
    record = db.scalar(select(model).filter_by(id=key, workspace_id=actor.tenant_id).with_for_update())
    if not record:
        raise HTTPException(404,"Record not found.")
    return record


@router.get("/docs")
def docs(actor=Depends(editor),db:Session=Depends(get_db)):
    return [dict(id=d.id,filename=d.filename,status=d.status,
        passages=list(db.scalars(select(Chunk.content).filter_by(workspace_id=actor.tenant_id,
                                 doc_id=d.id).order_by(Chunk.created_at,Chunk.id))))
        for d in db.scalars(select(Doc).filter_by(workspace_id=actor.tenant_id).order_by(Doc.created_at.desc()))]


@router.delete("/docs/{key}")
def remove_doc(key:str,actor=Depends(editor),db:Session=Depends(get_db)):
    from sqlalchemy import delete
    record=owned(db,Doc,key,actor)
    for model in (Property,Chunk):
        db.execute(delete(model).filter_by(workspace_id=actor.tenant_id,doc_id=key))
    db.delete(record)
    db.commit()
    return {"removed":True}


@router.post("/docs/{key}/verify")
def verify_text(key:str,actor=Depends(editor),db:Session=Depends(get_db)):
    record=owned(db,Doc,key,actor)
    passages=list(db.scalars(select(Chunk).filter_by(workspace_id=actor.tenant_id,doc_id=key)))
    if not passages or any(retrieval.unsafe(p.content) for p in passages):
        raise HTTPException(422,"No safe passages to publish. Check for private or unsafe text.")
    if retrieval.enabled():
        for n in range(0,len(passages),32):
            group = passages[n:n+32]
            try:
                vectors=inventory.gemini_provider.embed_batch([p.content for p in group])
                for p,v in zip(group,vectors):
                    p.embedding=retrieval._unit(v)
            except Exception:
                break  # Publishing still supports local search.
    record.status,record.verified_by,record.verified_at="verified",actor.user_id,utcnow()
    db.commit()
    return {"verified":len(passages)}


@router.get("/properties")
def properties(actor=Depends(editor),db:Session=Depends(get_db)):
    return [inventory.listing(p) for p in db.scalars(select(Property).filter_by(workspace_id=actor.tenant_id)
                                                     .order_by(Property.created_at.desc()))]


@router.patch("/properties/{key}")
def change_listing(key:str,changes:dict,actor=Depends(editor),db:Session=Depends(get_db)):
    record=owned(db,Property,key,actor)
    try:
        values=inventory.Listing.model_validate({**inventory.Listing.model_validate(
            record,from_attributes=True).model_dump(),**changes})
    except ValueError:
        raise HTTPException(422,"Check the property fields and numeric values.") from None
    for field,value in values.model_dump().items():
        setattr(record,field,value)
    record.status,record.verified_by,record.verified_at="draft_extracted",None,None
    db.commit()
    return inventory.listing(record)


class VerifyIds(BaseModel):
    ids:list[str]=Field(min_length=1,max_length=250)


@router.post("/properties/verify")
def verify_listings(data:VerifyIds,actor=Depends(editor),db:Session=Depends(get_db)):
    for key in sorted(set(data.ids)):
        record=owned(db,Property,key,actor)
        if not record.price_lakhs or not record.city or not record.locality:
            raise HTTPException(422,"Check the city, locality and price in lakhs before verifying.")
        record.status,record.verified_by,record.verified_at="verified",actor.user_id,utcnow()
    db.commit()
    return {"verified":len(set(data.ids))}


from db.models import Workspace
from pydantic import EmailStr


class Alerts(BaseModel):
    phone:str=""
    email:EmailStr | Literal[""]=""


@router.get("/alerts")
def alerts(actor=Depends(editor),db:Session=Depends(get_db)):
    ws=db.get(Workspace,actor.tenant_id)
    return Alerts(phone=ws.broker_alert_phone or "", email=ws.broker_alert_email or "")


@router.put("/alerts")
def set_alerts(data:Alerts,actor=Depends(editor),db:Session=Depends(get_db)):
    from connectors.whatsapp.phones import e164
    ws=db.get(Workspace,actor.tenant_id)
    try:
        ws.broker_alert_phone=e164(data.phone) if data.phone.strip() else None
    except ValueError:
        raise HTTPException(422,"Enter a mobile number with country code.") from None
    ws.broker_alert_email=data.email or None
    db.commit()
    return alerts(actor,db)
