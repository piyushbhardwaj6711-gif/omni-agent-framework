"""Durable inbound coalescing, scoped lead updates and broker alerts."""
import logging
from .restrictions import workspace_block
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import select,update
from db.base import utcnow, open_session
from db.models import (WhatsAppConnection as Connection, WhatsAppMessage as Message,
    WhatsAppConversation as Thread, Workspace, TurnLog, InboundTurn)
from config.settings import settings
from . import bridge,reviews

log = logging.getLogger(__name__)


def email(workspace, body):
    if not workspace.broker_alert_email:
        return False
    try:
        from auth.email import _smtp_config,_new_message,_deliver
        smtp = _smtp_config()
        message = _new_message(smtp, workspace.broker_alert_email, "PONDO needs your attention")
        message.set_content(body)
        _deliver(smtp,message)
        return True
    except Exception as exc:
        log.warning("Broker email unavailable workspace=%s cause=%s",workspace.id,type(exc).__name__)
        return False


def alert(db,conn,customer,reason,body):
    wid = conn.workspace_id
    ws = db.get(Workspace,wid)
    if not ws or not (ws.broker_alert_email or ws.broker_alert_phone):
        return
    from db.models import SalesLead
    lead = db.scalar(select(SalesLead).filter_by(workspace_id=wid,phone="+"+customer.phone.lstrip("+")))
    data = lead.details if lead else {}
    summary = "\n".join((f"{customer.name or 'Customer'} · +{customer.phone.lstrip('+')}",
        f"Score {data.get('score',0)} · {data.get('temperature','COLD')}",
        f"Budget {data.get('budget_max') or '—'} lakh · BHK {data.get('bhk_preference') or '—'} · {', '.join(data.get('preferred_locations') or []) or '—'}",
        f"{reason[:90]} · {' '.join(body.split())[:160]}"))
    if (ws.broker_alert_phone and ws.broker_alert_phone.lstrip("+") != customer.phone.lstrip("+")
            and conn.status=="connected" and not workspace_block(db, wid, conn)):
        if not reviews.suppressed(db, wid, ws.broker_alert_phone):
            try:
                bridge.dispatch_whatsapp_text(conn,to_phone=ws.broker_alert_phone,message=summary)
                return
            except Exception as exc:
                log.warning("Broker mobile unavailable workspace=%s cause=%s",wid,type(exc).__name__)
    if not email(ws,summary):
        log.warning("Broker notification pending in inbox workspace=%s",wid)


def heartbeat():
    with open_session() as db:
        for conn in db.scalars(select(Connection).where(Connection.waba_id=="wa_web_bridge")):
            ws = db.get(Workspace,conn.workspace_id)
            if not ws:
                continue
            try:
                healthy = bridge.get_session_status(ws.id).get("status")=="connected"
            except Exception:
                healthy = False
            if healthy:
                ws.bridge_down_since=ws.bridge_alert_at=None
            elif not ws.bridge_down_since:
                ws.bridge_down_since=utcnow()
            elif not ws.bridge_alert_at and utcnow()-ws.bridge_down_since >= timedelta(minutes=2):
                log.warning("WhatsApp demo bridge disconnected >120s workspace=%s",ws.id)
                if email(ws,"Your demo WhatsApp bridge is disconnected. Open Settings to reconnect."):
                    ws.bridge_alert_at=utcnow()
            db.commit()


def claim(db, customer, thread, current, token, *, debounce=True):
    """Lease a burst. A newer inbound can supersede a slow worker under the contact lock."""
    import time
    wid=thread.workspace_id
    db.commit()
    if debounce and settings.whatsapp_debounce_seconds:
        time.sleep(settings.whatsapp_debounce_seconds)  # synchronous FastAPI worker, no open transaction
    reviews.lock_contact(db,customer)
    db.refresh(thread)
    last=reviews.latest(db,thread,"inbound")
    if not last or last.id != current.id:
        db.rollback()
        return []
    pending=select(InboundTurn).filter_by(workspace_id=wid,conversation_id=thread.id,pending=True)
    turns=list(db.scalars(pending.execution_options(populate_existing=True)))
    head = next((t for t in turns if t.message_id == current.id), None)
    now = utcnow()
    if not head or (head.lease_token and head.lease_until and head.lease_until > now):
        db.rollback()
        return []
    bubbles=list(db.scalars(select(Message).filter_by(workspace_id=wid,conversation_id=thread.id,
        direction="inbound").where(Message.id.in_([r.message_id for r in turns])).order_by(Message.created_at,Message.id)))
    for item in turns:
        item.lease_token = token
        item.lease_until = now + timedelta(minutes=5)
    db.commit()
    return bubbles


def finish(db, wid, token, state=None):
    """Consume only this lease. Caller commits atomically with its decision."""
    return db.execute(update(InboundTurn).filter_by(workspace_id=wid, pending=True,
        lease_token=token).where(InboundTurn.lease_until > utcnow()).values(pending=False, lease_token=None, lease_until=None,
                                  dispatch_state=state)).rowcount


def release(db, wid, token):
    # A verified replay can resume immediately. Space automatic retries apart.
    db.rollback()
    db.execute(update(InboundTurn).filter_by(workspace_id=wid, pending=True,
        lease_token=token).values(lease_token=None, lease_until=utcnow()+timedelta(minutes=1)))
    db.commit()


def sync_lead(db,customer,body,facts,slots=None):
    from application.lead_service import lead_service
    from domains.real_estate.services import LeadScoringService
    from connectors.whatsapp.memory import preference_text
    from ai.mock_provider import MockAIProvider
    parsed=MockAIProvider().extract_intent(preference_text(body),{})
    data=dict(customer.extra_data or {})
    stated=dict(data.get("stated_sales_preferences") or {})
    before=stated.copy()
    for k,key in (("location","location"),("budget_lakhs","budget_max"),("bhk","bhk"),("financing","financing")):
        if parsed.get(k) is not None:
            stated[key]=parsed[k]
    if slots and slots.get("locality"):
        stated["location"]=slots["locality"]
    if slots and slots.get("timeline"):
        stated["timeline"]=slots["timeline"]
    stated["preferred_locations"]=[stated["location"]] if stated.get("location") else []
    score=int(LeadScoringService().score_lead(stated,{"raw_text":preference_text(body)}).overall)
    temp=LeadScoringService.temperature_from_score(score)
    lead=lead_service.create_lead(customer.workspace_id,{
        "source":"whatsapp","customer_name":customer.name or "WhatsApp contact","phone":"+"+customer.phone.lstrip("+"),
        "score":score,"temperature":temp,"budget_max":stated.get("budget_max"),"bhk_preference":stated.get("bhk"),
        "preferred_locations":stated["preferred_locations"],"financing_needed":stated.get("financing")},
        key=f"whatsapp/{customer.id}",db=db,publish=False)
    # Only the date of a changed field counts. A new greeting cannot refresh an old budget.
    dates=dict(data.get("sales_preference_dates") or {})
    for key,value in stated.items():
        if key != "preferred_locations" and value != before.get(key):
            dates[key]=utcnow().isoformat()+"Z"
    data["sales_preference_dates"]=dates
    data["stated_sales_preferences"]=stated
    data["sales_context"]={**data.get("sales_context",{}),"lead_id":lead.id}
    customer.extra_data=data
    return temp.value


def log_turn(db,thread,msg,intent,burst,latency,output=None,engine=None):
    usage=(output or {}).get("usage") or {}
    db.add(TurnLog(id=uuid4().hex,workspace_id=thread.workspace_id,conversation_id=thread.id,
        message_id=msg.id,intent=intent[:80],burst_count=burst,latency_ms=latency,
        prompt_tokens=usage.get("promptTokenCount"),candidate_tokens=usage.get("candidatesTokenCount"),
        model=settings.gemini_model if engine=="gemini" else None))

def phone_takeover(db,conn,payload):
    from . import inbox
    from .phones import stored_phone
    wid = conn.workspace_id
    digits = stored_phone(payload.fromPhone)[1:]
    if db.scalar(select(Message.id).filter_by(workspace_id=wid,id=payload.messageId)):
        return {"status":"duplicate","processed":0}
    customer=inbox.get_or_create_customer(db,wid,digits,"")
    thread=inbox.get_or_create_conversation(db,wid,conn.id,customer.id,reopen=False)
    reviews.lock_contact(db,customer)
    db.refresh(thread)
    if db.scalar(select(Message.id).filter_by(workspace_id=wid,id=payload.messageId)):
        db.rollback()
        return {"status":"duplicate","processed":0}
    reviews.cancel_open(db,customer,"Broker took over on phone.")
    from .reminders import cancel_waiting
    cancel_waiting(db,customer)
    thread.handler_type,thread.status="human","human_handling"
    thread.operator_message_id=None
    row=Message(id=payload.messageId,workspace_id=wid,conversation_id=thread.id,
        connection_id=conn.id,from_phone=conn.display_phone_number or "",to_phone=digits,
        direction="outbound",message_type="text",status="sent",body=payload.text or "[Manual reply]",
        extra_data={"sender_type":"human"},created_at=utcnow())
    db.add(row)
    inbox.update_conversation_on_message(db,thread,row)
    return {"status":"paused","processed":1}
