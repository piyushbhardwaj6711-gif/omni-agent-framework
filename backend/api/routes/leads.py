"""Endpoints for lead intelligence and pipeline management."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from api.middleware import get_tenant_context
from application.lead_service import lead_service
from application.lead_summary import summaries
from auth.permissions import has_permission
from config.settings import settings
from core.observability import ActivityLog, activity_logger
from core.types import LeadId, TenantContext
from domains.real_estate.models import Lead

router = APIRouter(prefix="/leads", tags=["leads"])


class ExecuteActionRequest(BaseModel):
    action: str = Field(..., min_length=1, max_length=120)
    notes: str = Field(default="", max_length=2000)


def _require_role_perm(tenant_ctx: TenantContext, permission: str) -> None:
    if not settings.auth_required:
        return
    if not any(has_permission(role, permission) for role in (tenant_ctx.roles or [])):
        raise HTTPException(
            status_code=403,
            detail={"code": "permission_denied", "message": f"Permission '{permission}' required."},
        )


@router.get("", summary="List all leads for tenant")
def list_leads(tenant_ctx: TenantContext = Depends(get_tenant_context)) -> list[dict[str, Any]]:
    _require_role_perm(tenant_ctx, "leads:read")
    leads = lead_service.list_leads(tenant_ctx.tenant_id)
    # Sort with hottest leads first
    leads.sort(key=lambda x: x.score, reverse=True)
    info = summaries(tenant_ctx.tenant_id, leads)
    return [dict(l.model_dump(mode="json"), summary=info[l.id]) for l in leads]


@router.get("/{lead_id}", summary="Get lead intelligence details")
def get_lead(
    lead_id: str,
    tenant_ctx: TenantContext = Depends(get_tenant_context),
) -> dict[str, Any]:
    _require_role_perm(tenant_ctx, "leads:read")
    lead = lead_service.get_lead(LeadId(lead_id), tenant_id=tenant_ctx.tenant_id)
    if not lead or str(lead.tenant_id) != str(tenant_ctx.tenant_id):
        raise HTTPException(status_code=404, detail="Lead not found")

    info = summaries(tenant_ctx.tenant_id, [lead])[lead.id]
    nbas = [] if info["restrictions"] else lead_service.get_next_best_actions(lead)
    for nba in nbas:
        nba.action = info["next_action"]
        nba.reason = "Review the dated customer statements and missing details."
    return {
        "lead": dict(lead.model_dump(mode="json"), summary=info),
        "next_actions": [nba.model_dump(mode="json") for nba in nbas],
    }


@router.post("/{lead_id}/actions", summary="Execute action on lead")
def execute_lead_action(
    lead_id: str,
    payload: ExecuteActionRequest,
    tenant_ctx: TenantContext = Depends(get_tenant_context),
) -> dict[str, Any]:
    _require_role_perm(tenant_ctx, "leads:write")
    lead = lead_service.get_lead(LeadId(lead_id), tenant_id=tenant_ctx.tenant_id)
    if not lead or str(lead.tenant_id) != str(tenant_ctx.tenant_id):
        raise HTTPException(status_code=404, detail="Lead not found")

    updated = lead_service.update_lead(
        LeadId(lead_id),
        {"notes_append": f"Operator note: {payload.action}. Notes: {payload.notes}"},
        tenant_id=tenant_ctx.tenant_id,
    )

    activity_logger.log(
        ActivityLog(
            id=f"act-action-{uuid.uuid4().hex[:10]}",
            tenant_id=tenant_ctx.tenant_id,
            actor=str(tenant_ctx.user_id or "workspace_operator"),
            action=payload.action,
            details={"lead_id": lead_id, "notes": payload.notes},
        )
    )

    return {
        "success": True,
        "lead": updated.model_dump(mode="json") if updated else None,
        "message": f"Recorded '{payload.action}' as a note. No message was sent.",
    }


from typing import Literal
from sqlalchemy import select, delete, or_
from sqlalchemy.orm import Session
from db.base import get_db,utcnow
from db.models import (SalesLead,LeadOutcome,WhatsAppCustomer as Customer,WhatsAppConversation as Thread,
                       WhatsAppMessage as Message,WhatsAppDeal,WhatsAppScheduledTask,
                       TurnLog,InboundTurn,AgentExecution,ChatSession,AuthAuditLog)
from db.whatsapp import (Batch,Recipient,ImportedContact,MemoryBlock,ContactStop,
                         FollowUp,CampaignReminder,Receipt)


class Result(BaseModel):
    outcome:Literal["won","lost"]


def _owned(db,wid,key):
    lead=db.scalar(select(SalesLead).filter_by(workspace_id=wid,id=key).with_for_update())
    if lead is None:
        raise HTTPException(404,"Lead not found")
    return lead


@router.post("/{lead_id}/outcome")
def record_outcome(lead_id:str,payload:Result,tenant_ctx:TenantContext=Depends(get_tenant_context),
                   db:Session=Depends(get_db)):
    _require_role_perm(tenant_ctx,"leads:write")
    wid=str(tenant_ctx.tenant_id)
    lead=_owned(db,wid,lead_id)
    from core.types import LeadStatus
    status=LeadStatus.WON if payload.outcome=="won" else LeadStatus.LOST
    if lead.details.get("status")!=status.value:
        lead.details={**lead.details,"status":status.value,"updated_at":utcnow().isoformat()}
        db.add(LeadOutcome(id=uuid.uuid4().hex,workspace_id=wid,lead_id=lead_id,outcome=payload.outcome))
        db.commit()
    return {"outcome":payload.outcome}


@router.delete("/{lead_id}/erase")
def erase(lead_id:str,tenant_ctx:TenantContext=Depends(get_tenant_context),db:Session=Depends(get_db)):
    _require_role_perm(tenant_ctx,"leads:delete")
    wid=str(tenant_ctx.tenant_id)
    lead=_owned(db,wid,lead_id)
    phone=lead.phone or lead.details.get("phone")
    def purge(model,condition):
        db.execute(delete(model).where(model.workspace_id==wid,condition).execution_options(synchronize_session=False))
    ids={lead_id}
    if phone:
        from connectors.whatsapp.phones import stored_phone
        from connectors.whatsapp.reviews import suppression_key
        try:
            canonical=stored_phone(phone)
        except ValueError:
            raise HTTPException(409,"Check this lead's phone before erasing linked records.") from None
        phones=(canonical,canonical[1:])
        ids.update(db.scalars(select(SalesLead.id).where(SalesLead.workspace_id==wid,SalesLead.phone.in_(phones))))
        contacts=list(db.scalars(select(Customer.id).where(Customer.workspace_id==wid,
                             Customer.phone.in_(phones)).with_for_update()))
        threads=list(db.scalars(select(Thread.id).where(Thread.workspace_id==wid,Thread.customer_id.in_(contacts))))
        messages=list(db.scalars(select(Message.id).where(Message.workspace_id==wid,
            or_(Message.conversation_id.in_(threads),Message.from_phone.in_(phones),Message.to_phone.in_(phones)))))
        batches=select(Batch.id).filter_by(workspace_id=wid)
        if db.scalar(select(Recipient.row_number).where(Recipient.batch_id.in_(batches),
                     Recipient.phone.in_(phones),Recipient.state=="sending").limit(1)) or db.scalar(
                     select(FollowUp.id).where(FollowUp.workspace_id==wid,FollowUp.phone.in_(phones),
                     FollowUp.state=="sending").limit(1)):
            raise HTTPException(409,"A send is in progress. Retry erasure once delivery settles.")
        purge(CampaignReminder,CampaignReminder.customer_id.in_(contacts))
        purge(FollowUp,or_(FollowUp.customer_id.in_(contacts),FollowUp.phone.in_(phones)))
        db.execute(delete(ImportedContact).where(ImportedContact.batch_id.in_(batches),
            ImportedContact.customer_id.in_(contacts)).execution_options(synchronize_session=False))
        db.execute(delete(Recipient).where(Recipient.batch_id.in_(batches),Recipient.phone.in_(phones))
                   .execution_options(synchronize_session=False))
        purge(Receipt,Receipt.message_id.in_(messages))
        purge(MemoryBlock,MemoryBlock.customer_id.in_(contacts))
        for model in (WhatsAppScheduledTask,WhatsAppDeal):
            purge(model,or_(model.customer_id.in_(contacts),model.customer_phone.in_(phones)))
        for model in (TurnLog,InboundTurn,AgentExecution):
            purge(model,model.conversation_id.in_(threads))
        purge(Message,Message.id.in_(messages))
        purge(Thread,Thread.id.in_(threads))
        purge(Customer,Customer.id.in_(contacts))
        stop=db.get(ContactStop,(wid,canonical))
        if stop:
            stop.phone,stop.message_id=suppression_key(wid,canonical),"erased"
        import json
        for event in db.scalars(select(AuthAuditLog).filter_by(workspace_id=wid)):
            if any(value in json.dumps(event.detail) for value in [*contacts,*threads,*ids,canonical[1:]]):
                event.detail={"redacted":True}
        for chat in db.scalars(select(ChatSession).filter_by(workspace_id=wid)):
            if canonical[1:] in json.dumps([chat.messages_json,chat.context_json]):
                db.delete(chat)
        db.flush()
    purge(ChatSession,ChatSession.lead_id.in_(ids))
    purge(LeadOutcome,LeadOutcome.lead_id.in_(ids))
    purge(SalesLead,SalesLead.id.in_(ids))
    db.add(AuthAuditLog(id=uuid.uuid4().hex,workspace_id=wid,event="lead_erased",detail={"count":len(ids)}))
    db.commit()
    return {"erased":True}
