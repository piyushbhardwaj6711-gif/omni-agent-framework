"""Endpoints for the Salesperson Intelligence Dashboard."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from api.middleware import get_tenant_context
from application.lead_service import lead_service
from auth.permissions import has_permission
from config.settings import settings
from core.observability import activity_logger
from core.types import LeadStatus, LeadTemperature, TenantContext
from db.base import open_session
from application.lead_summary import summaries
from sqlalchemy import select
from db.models import SalesLead, LeadOutcome, TurnLog, WhatsAppConversation, WhatsAppMessage
from db.base import utcnow
from sqlalchemy import func
from datetime import timedelta

router = APIRouter(prefix="/dashboard", tags=["dashboard"])


def _require_leads_read(tenant_ctx: TenantContext) -> None:
    if not settings.auth_required:
        return
    if not any(has_permission(role, "leads:read") and has_permission(role, "analytics:read")
               for role in (tenant_ctx.roles or [])):
        raise HTTPException(
            status_code=403,
            detail={"code": "permission_denied", "message": "Lead and analytics read permissions required."},
        )


@router.get("", summary="Get aggregated intelligence for salesperson dashboard")
def get_dashboard(
    tenant_ctx: TenantContext = Depends(get_tenant_context),
) -> dict[str, Any]:
    _require_leads_read(tenant_ctx)
    leads = lead_service.list_leads(tenant_ctx.tenant_id)

    info = summaries(tenant_ctx.tenant_id, leads)
    eligible = [lead for lead in leads if not info[lead.id]["restrictions"]]
    hot_leads = [l for l in eligible if l.temperature == LeadTemperature.HOT]
    warm_leads = [l for l in eligible if l.temperature == LeadTemperature.WARM]
    cold_leads = [l for l in eligible if l.temperature == LeadTemperature.COLD]

    sorted_leads = sorted(eligible, key=lambda l: l.score, reverse=True)

    next_actions: list[dict[str, Any]] = []
    for lead in sorted_leads[:5]:
        nbas = lead_service.get_next_best_actions(lead)
        for nba in nbas:
            next_actions.append(
                {
                    "lead_id": str(lead.id),
                    "customer_name": lead.customer_name,
                    "action": info[lead.id]["next_action"],
                    "priority": nba.priority.value,
                    "reason": "Based on recorded customer statements and missing details.",
                    "deadline": nba.deadline,
                }
            )

    wid=tenant_ctx.tenant_id
    now=utcnow()
    offset=timedelta(hours=5,minutes=30)
    today=(now+offset).replace(hour=0,minute=0,second=0,microsecond=0)-offset
    with open_session() as session:
        def count(model,*conditions):
            return session.scalar(select(func.count()).select_from(model).where(model.workspace_id==wid,*conditions))
        activities=list(session.scalars(select(TurnLog).filter_by(workspace_id=wid)
            .order_by(TurnLog.created_at.desc()).limit(10)))
        pending=count(WhatsAppConversation, WhatsAppConversation.status=="human_handling")
        visits=count(TurnLog,TurnLog.intent.in_(("SITE_VISIT","SITE_VISIT_REQUEST")))
        leads_today=count(SalesLead,SalesLead.created_at>=today)
        latest=select(LeadOutcome.outcome,func.row_number().over(partition_by=LeadOutcome.lead_id,
            order_by=(LeadOutcome.created_at.desc(),LeadOutcome.id.desc())).label("rn")).where(
            LeadOutcome.workspace_id==wid).subquery()
        outcomes=dict(session.execute(select(latest.c.outcome,func.count()).where(latest.c.rn==1)
            .group_by(latest.c.outcome)).all())
        # Cohort = chats whose first ever inbound falls within 30 days. Keep
        # the outbound predicate on the join so unanswered chats stay counted.
        msg = WhatsAppMessage
        first = select(msg.conversation_id, func.min(msg.created_at).label("start")).where(
            msg.workspace_id == wid, msg.direction == "inbound", msg.conversation_id.is_not(None)
        ).group_by(msg.conversation_id).subquery()
        responses = session.execute(select(first.c.start, func.min(msg.created_at)).outerjoin_from(
            first, msg, (msg.conversation_id == first.c.conversation_id) & (msg.workspace_id == wid)
            & (msg.direction == "outbound") & msg.status.in_(("sent", "delivered", "read"))
            & (msg.created_at >= first.c.start) & (msg.created_at <= now)
        ).where(first.c.start.between(now-timedelta(days=30), now)).group_by(first.c.conversation_id, first.c.start))
        durations, unanswered, overdue, timely = [], 0, 0, 0
        for start, end in responses:
            elapsed = ((end or now) - start).total_seconds()
            durations.append(elapsed * 1000)
            unanswered += int(end is None)
            overdue += int(end is None and elapsed >= 86400)
            timely += int(end is not None and elapsed <= 86400)
        performance = dict(days=30, target_hours=24, total=len(durations), answered=len(durations)-unanswered,
            unanswered=unanswered, overdue=overdue, within_target=timely,
            within_target_pct=round(100*timely/len(durations), 1) if durations else None)

    avg_score = round(sum(l.score for l in leads) / len(leads), 1) if leads else 0
    estimates = [l.conversion_probability for l in leads if l.conversion_probability is not None]
    avg_conv_prob = round(sum(estimates) / len(estimates) * 100, 1) if estimates else None

    return {
        "salesperson":None,"pending_handoffs":pending,"site_visits_requested":visits,
        "leads_today":leads_today,"outcomes":outcomes,
        "response_performance":performance,
        "synthetic":settings.environment == "test" or settings.allow_mock_whatsapp or not settings.auth_required,
        "avg_first_response_ms":round(sum(durations)/len(durations)) if durations else None,
        "total_leads": len(leads),
        "qualified_for_review": [str(l.id) for l in sorted_leads if l.status == LeadStatus.QUALIFIED],
        "hot_leads": len(hot_leads),
        "warm_leads": len(warm_leads),
        "cold_leads": len(cold_leads),
        "top_leads": [l.model_dump(mode="json") for l in sorted_leads],
        "next_actions": next_actions[:6],
        "recent_activities":[{"id":a.id,"actor":"WhatsApp","action":a.intent,
            "timestamp":a.created_at.isoformat()+"Z","details":{},"duration_ms":a.latency_ms} for a in activities],
        "metrics": {
            "avg_lead_score": avg_score,
            "avg_conversion_probability": f"{avg_conv_prob}%" if avg_conv_prob is not None else "—",
            "pipeline_value_cr": None,
            "active_site_visits": None,
        },
        "mode": settings.environment.upper(),
    }
