"""Application service for lead management and tracking."""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from config.settings import settings
from db.base import open_session
from db.models import SalesLead
from datetime import datetime, timezone
from typing import Any, Optional

from core.events import event_bus
from core.types import LeadId, LeadStatus, LeadTemperature, TenantId

from domains.real_estate.models import Lead, NextBestAction
from domains.real_estate.services import NextBestActionService


class LeadService:
    """Manages lead lifecycle, scoring, and next-best-action generation."""

    def __init__(self) -> None:
        self._nba_service = NextBestActionService()

    @staticmethod
    @contextmanager
    def _session(existing):
        if existing is not None:
            yield existing
            return
        db = open_session()
        if db is None:
            raise RuntimeError("Lead storage is unavailable")
        with db, db.begin():
            yield db

    def create_lead(self, tenant_id, customer_data, *, key=None, db=None, publish=True) -> Lead:
        # A retried first interaction must link to the same workspace lead.
        suffix = uuid.uuid5(uuid.NAMESPACE_URL, f"pondo/{tenant_id}/{key}") if key else uuid.uuid4()
        lid = LeadId(f"lead-{suffix.hex}")
        lead = Lead.model_validate({**customer_data, "id": lid, "tenant_id": tenant_id,
                                    "customer_name": customer_data.get("customer_name") or "Anonymous Lead"})
        with self._session(db) as session:
            if session is not None:
                try:
                    with session.begin_nested():
                        session.add(SalesLead(id=lid, workspace_id=tenant_id, phone=lead.phone, score=lead.score, temperature=lead.temperature.value, details=lead.model_dump(mode="json")))
                        session.flush()
                except IntegrityError:
                    if not key or not self.get_lead(lid, tenant_id=tenant_id, db=session):
                        raise
                    return self.update_lead(lid, customer_data, tenant_id=tenant_id, db=session, publish=publish)
        if publish:
            event_bus.publish("LEAD_CREATED", {"lead_id": str(lid), "tenant_id": tenant_id})
        return lead

    def get_lead(self, lead_id, *, tenant_id, db=None) -> Optional[Lead]:
        with self._session(db) as session:
            if session is not None:
                row = session.scalar(select(SalesLead).filter_by(id=lead_id, workspace_id=tenant_id))
                if row:
                    return Lead.model_validate(row.details)
            return None

    def update_lead(self, lead_id, updates, *, tenant_id, db=None, publish=True) -> Optional[Lead]:
        with self._session(db) as session:
            row = None
            if session is not None:
                # Serialize concurrent modifications, including notes from the dashboard.
                session.execute(update(SalesLead).filter_by(id=lead_id, workspace_id=tenant_id)
                                .values(workspace_id=tenant_id))
                row = session.scalar(select(SalesLead).filter_by(id=lead_id, workspace_id=tenant_id)
                                     .execution_options(populate_existing=True))
            lead = Lead.model_validate(row.details) if row else None
            if not lead or lead.tenant_id != tenant_id:
                return None
            data = lead.model_dump()
            for k, v in updates.items():
                if k == "notes_append" and isinstance(v, str):
                    data["notes"].append(v)
                elif k == "status" and lead.status in (LeadStatus.WON, LeadStatus.LOST, LeadStatus.NEGOTIATION):
                    continue
                elif k in data and k not in ("id", "tenant_id", "created_at", "source") and v is not None:
                    data[k] = v
            data["updated_at"] = datetime.now(timezone.utc)
            lead = Lead.model_validate(data)
            if row:
                row.details = lead.model_dump(mode="json")
                row.phone, row.score, row.temperature = lead.phone, lead.score, lead.temperature.value
        if publish:
            event_bus.publish("LEAD_UPDATED", {"lead_id": str(lead_id), "tenant_id": tenant_id})
        return lead

    def list_leads(self, tenant_id: TenantId) -> list[Lead]:
        leads = []
        with self._session(None) as session:
            if session is not None:
                leads.extend(Lead.model_validate(r.details) for r in session.scalars(
                    select(SalesLead).filter_by(workspace_id=tenant_id)))
        return leads

    def get_next_best_actions(self, lead: Lead, context: dict[str, Any] | None = None) -> list[NextBestAction]:
        return self._nba_service.recommend(lead, context)


# Singleton instance
lead_service = LeadService()
