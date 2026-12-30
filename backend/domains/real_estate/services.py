"""Domain services — property matching, lead scoring, and next-best-action."""

from __future__ import annotations

import re
from core.types import LeadStatus

from typing import Any, Optional

from core.types import LeadTemperature
from domains.real_estate.models import (
    ActionPriority,
    Lead,
    LeadScoreBreakdown,
    NextBestAction,
    Property,
)
from domains.real_estate.providers import ListingProvider, MockProvider, get_provider


# ---------------------------------------------------------------------------
# Property matching
# ---------------------------------------------------------------------------

class PropertyMatchingService:
    """Only verified rows belonging to the authenticated workspace."""
    uses_sample_inventory = False

    def search(self, city=None, location=None, bhk=None, budget_min=None, budget_max=None,
               limit=5, *, workspace_id=None, property_id=None, db=None):
        if not workspace_id:
            return []
        from db.base import open_session
        from db.models import WorkspaceProperty as P
        from sqlalchemy import select
        from domains.real_estate.models import Address
        from application.inventory import approved_properties
        query = approved_properties(str(workspace_id))
        if property_id:
            query = query.where(P.id == property_id)
        if city:
            query = query.where(P.city.ilike(city.strip().replace("%","").replace("_","")))
        if location:
            query = query.where(P.locality.icontains(location.strip(), autoescape=True))
        if bhk:
            query = query.where(P.bhk == bhk)
        if budget_min:
            query = query.where(P.price_lakhs >= budget_min)
        if budget_max:
            query = query.where(P.price_lakhs <= budget_max)
        from contextlib import nullcontext
        with (nullcontext(db) if db is not None else open_session()) as session:
            rows = session.scalars(query.order_by(P.price_lakhs, P.id).limit(limit))
            return [Property(id=r.id, project_id=r.doc_id, name=r.project_name, developer=r.developer or "",
                address=Address(city=r.city or "", area=r.locality or "", state=""),
                bhk=r.bhk, area_sqft=r.carpet_area_sqft, price_lakhs=r.price_lakhs, price_display=r.price_display,
                price_per_sqft=(r.price_lakhs*100000/r.carpet_area_sqft if r.price_lakhs and r.carpet_area_sqft else None),
                rera_id=r.rera_id or "", amenities=[r.highlights] if r.highlights else []) for r in rows]


class LeadScoringService:
    """Scores a lead on a 0-100 scale using weighted factors."""

    def score_lead(
        self,
        customer_profile: dict[str, Any],
        interaction_data: dict[str, Any],
    ) -> LeadScoreBreakdown:
        """Evaluate and return a detailed score breakdown."""

        # Award points for explicit information only. A negative answer
        # about borrowing also clarifies the buyer's plans.
        supplied_budget = bool(customer_profile.get("budget_max"))
        area = bool(customer_profile.get("preferred_locations"))
        size = bool(customer_profile.get("bhk"))
        financing = customer_profile.get("financing") is not None
        urgent = bool(re.search(r"\b(?:urgent|asap|immediately|this month|jaldi|turant)\b",
                                interaction_data.get("raw_text", ""), re.I))
        score = 25 * supplied_budget + 20 * area + 20 * size + 10 * financing + 15 * urgent
        if not (supplied_budget and area and size):
            score = min(score, 70)
        return LeadScoreBreakdown(
            budget_fit=100 * supplied_budget, location_match=100 * area, engagement=100 * size,
            financing_readiness=100 * financing, urgency=100 * urgent, overall=score,
        )

    @staticmethod
    def temperature_from_score(score: float) -> LeadTemperature:
        if score >= 75:
            return LeadTemperature.HOT
        if score >= 45:
            return LeadTemperature.WARM
        return LeadTemperature.COLD


# ---------------------------------------------------------------------------
# Next best action
# ---------------------------------------------------------------------------

class NextBestActionService:
    """Rule-based recommendation engine for salesperson actions."""

    def recommend(
        self,
        lead: Lead,
        context: dict[str, Any] | None = None,
    ) -> list[NextBestAction]:
        if lead.status in (LeadStatus.WON, LeadStatus.LOST):
            return []
        if not lead.budget_max:
            action, reason = "Ask about the buyer's budget", "No price limit recorded."
        elif not lead.preferred_locations:
            action, reason = "Ask which area works best", "Location is still unknown."
        elif not lead.bhk_preference:
            action, reason = "Ask how many bedrooms they need", "Home size is still unknown."
        else:
            action = "Verify matching listings and review the next reply"
            reason = (f"{lead.bhk_preference} BHK in {', '.join(lead.preferred_locations)}, "
                      f"up to ₹{lead.budget_max:g} lakh. Check consent before any outreach.")
        actions = [NextBestAction(action=action, reason=reason,
                   priority=ActionPriority.HIGH if lead.temperature == LeadTemperature.HOT else ActionPriority.MEDIUM)]
        return actions