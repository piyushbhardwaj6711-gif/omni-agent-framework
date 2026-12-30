"""Per-customer AI Intelligence Reports and communication style profiling for PONDO AI."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Optional

from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from ai.gemini_provider import gemini_provider
from db.base import utcnow
from db.models import (
    AgentExecution,
    WhatsAppConversation,
    WhatsAppCustomer,
    WhatsAppDeal,
    WhatsAppMessage,
    WhatsAppScheduledTask,
)

logger = logging.getLogger(__name__)

_HINGLISH_WORDS_RE = re.compile(
    r"\b(hai|hain|ho|hoga|hogi|kya|kaise|kaisa|karo|karna|karenge|bhejo|bhej|"
    r"bhai|yaar|ji|aap|main|mein|hum|nahi|haan|han|kal|aaj|abhi|baad|subah|"
    r"shaam|raat|kitna|kitne|chahiye|dikhao|dekh|baat|thoda|zyada|kam|final|"
    r"ruko|band|mat|pareshan|paisa|lakh|crore|ghar|batao|bataiye|samjho)\b",
    re.IGNORECASE,
)

_FORMAL_WORDS_RE = re.compile(
    r"\b(kindly|please\s+share|regards|respected|madam|dear|sincerely|requesting|"
    r"confirm|schedule|appreciate|further|details)\b",
    re.IGNORECASE,
)

_CASUAL_WARM_RE = re.compile(
    r"\b(bhai|yaar|bro|buddy|boss|haan\s+ji|okie+|cool|great|thanks!|🙏|😊|👍)\b",
    re.IGNORECASE,
)

_HESITANT_RE = re.compile(
    r"\b(think\s+about|soch|not\s+sure|maybe|expensive|budget|mahanga|high|stretch|busy|later|baad\s+mein)\b",
    re.IGNORECASE,
)

_FRUSTRATED_RE = re.compile(
    r"\b(stop|annoying|frustrat\w*|spam|leave\s+me|mat\s+bhejo|band\s+kar|pareshan|not\s+interested|bakwas)\b",
    re.IGNORECASE,
)


def _detect_language_and_tone(inbound_texts: list[str]) -> dict[str, str]:
    joined = " ".join(inbound_texts).strip()
    if not joined:
        return {
            "language": "English / Hinglish (adaptive)",
            "language_code": "auto",
            "tone": "warm_professional",
            "verbosity": "moderate",
            "adaptation_guidance": (
                "No customer reply yet — open warmly in polite, natural English/Hinglish "
                "and mirror their style once they respond."
            ),
        }

    has_devanagari = any("\u0900" <= ch <= "\u097f" for ch in joined)
    hinglish_hits = len(_HINGLISH_WORDS_RE.findall(joined))
    formal_hits = len(_FORMAL_WORDS_RE.findall(joined))
    casual_hits = len(_CASUAL_WARM_RE.findall(joined))

    if has_devanagari:
        lang = "Hindi (Devanagari script)"
        lang_code = "hi_devanagari"
    elif hinglish_hits >= 1:
        lang = "Hinglish (Roman Hindi + English)"
        lang_code = "hinglish"
    else:
        lang = "English"
        lang_code = "en"

    avg_words = sum(len(t.split()) for t in inbound_texts) / max(1, len(inbound_texts))
    if avg_words <= 7:
        verbosity = "brief"
    elif avg_words <= 18:
        verbosity = "moderate"
    else:
        verbosity = "detailed"

    if _FRUSTRATED_RE.search(joined):
        tone = "sensitive_cautious"
    elif casual_hits >= 1 and formal_hits == 0:
        tone = "casual_warm"
    elif formal_hits >= 1 and casual_hits == 0:
        tone = "polite_formal"
    else:
        tone = "conversational"

    guidance_parts = [f"Mirror {lang} naturally."]
    if verbosity == "brief":
        guidance_parts.append("Keep replies crisp (1-3 short natural sentences, no wall of text).")
    elif verbosity == "detailed":
        guidance_parts.append("Give thoughtful, complete answers addressing every point clearly.")
    else:
        guidance_parts.append("Use friendly, medium-length human sentences.")

    if tone == "casual_warm":
        guidance_parts.append("Match their friendly, approachable warmth like a trusted human advisor.")
    elif tone == "polite_formal":
        guidance_parts.append("Stay courteous, articulate, and respectful without stiff corporate jargon.")
    elif tone == "sensitive_cautious":
        guidance_parts.append("Be extra gentle, empathetic, zero-pressure, and respectful of boundaries.")
    else:
        guidance_parts.append("Sound genuinely human, empathetic, and responsive to their intent.")

    return {
        "language": lang,
        "language_code": lang_code,
        "tone": tone,
        "verbosity": verbosity,
        "adaptation_guidance": " ".join(guidance_parts),
    }


def _infer_intent_and_interest(
    *,
    inbound_texts: list[str],
    conv: Optional[WhatsAppConversation],
    deals: list[WhatsAppDeal],
    executions: list[AgentExecution],
) -> tuple[str, str, str]:
    joined_lower = " ".join(inbound_texts).lower()

    if conv and conv.status in ("paused", "closed"):
        return "Conversation paused or closed", "paused", "neutral"
    if any(ex.intent == "CUSTOMER_DEESCALATED" for ex in executions[:3]):
        return "De-escalated / Paused", "paused", "frustrated"

    active_deal = deals[0] if deals else None
    if active_deal:
        if active_deal.status == "closed_won":
            return f"Deal closed ({active_deal.title})", "closed_won", "positive"
        if active_deal.status == "agreed":
            return f"Offer awaiting owner confirmation ({active_deal.title})", "hot", "positive"
        if active_deal.status in ("closed_lost", "cancelled"):
            return "Deal no longer active", "paused", "neutral"
        if active_deal.status == "paused":
            return f"Deal Paused ({active_deal.title})", "paused", "hesitant"
        if active_deal.status == "negotiating":
            if active_deal.current_offer and active_deal.current_offer >= active_deal.floor_price:
                return f"Active Negotiation — Qualified Offer ({active_deal.title})", "hot", "positive"
            sentiment = "hesitant" if _HESITANT_RE.search(joined_lower) else "neutral"
            return f"Price Negotiation ({active_deal.title})", "warm", sentiment

    if conv and (conv.subject or "").startswith("TASK:"):
        task_label = conv.subject[5:].strip()[:60]
        interest = "warm" if inbound_texts else "cold"
        sentiment = "hesitant" if _HESITANT_RE.search(joined_lower) else ("positive" if inbound_texts else "neutral")
        return f"Task: {task_label}", interest, sentiment

    latest = inbound_texts[-1].lower() if inbound_texts else ""
    if (re.search(r"\b(?:visit|tour|viewing)\b|विज़िट", latest)
            and re.search(r"\b(?:book|schedule|arrange|want|can i|can we|available|karna|karo|when)\b|बुक", latest)
            and not re.search(r"\b(?:cancel|no|not|don't|cannot|can't|nahi)\b|नहीं", latest)):
        return "Site Visit / Scheduling", "hot", "positive"
    if re.search(r"\b(emi|loan|bank|finance|down\s*payment)\b", joined_lower):
        return "Financing / EMI Guidance", "warm", "neutral"
    if re.search(r"\b(bhk|flat|villa|apartment|property|baner|kharadi|hinjewadi)\b", joined_lower):
        return "Property Discovery", "warm" if len(inbound_texts) >= 2 else "cold", "positive"

    if re.search(r"\b(?:demo|walkthrough)\b|डेमो", latest):
        return "Product demo inquiry", "warm", "neutral"
    if re.search(r"\b(?:pricing|price|cost|budget|fees?|discount)\b|कीमत|बजट|छूट", latest):
        return "Pricing inquiry", "warm", "neutral"
    sentiment = "hesitant" if _HESITANT_RE.search(joined_lower) else ("positive" if len(inbound_texts) >= 2 else "neutral")
    interest = "warm" if inbound_texts else "cold"
    return "General Conversation", interest, sentiment


def _extract_key_facts(
    customer: WhatsAppCustomer,
    inbound_texts: list[str],
    conv: Optional[WhatsAppConversation],
    deals: list[WhatsAppDeal],
    schedules: list[WhatsAppScheduledTask],
) -> list[str]:
    facts: list[str] = []
    if customer.notes and customer.notes.strip():
        facts.append(f"Owner Note: {customer.notes.strip()[:160]}")
    if conv and (conv.subject or "").startswith("TASK:"):
        facts.append(f"Assigned AI Task: {conv.subject[5:].strip()[:160]}")
    for d in deals[:2]:
        offer_str = f", Latest buyer offer: ₹{d.current_offer:,}" if d.current_offer else ""
        facts.append(
            f"Deal '{d.title}' ({d.status}): Asking ₹{d.asking_price:,}, Target ₹{d.target_price:,}{offer_str}"
        )
    # Extract numbers / budget / BHK / time mentions from customer messages
    joined = " | ".join(inbound_texts[-8:])
    for m in re.finditer(r"(\d+(?:\.\d+)?\s*(?:bhk|cr|crores?|lakh|lakhs|lac|k|am|pm|baje))", joined, re.IGNORECASE):
        token = m.group(1).strip()
        fact_entry = f"Mentioned by customer: '{token}'"
        if fact_entry not in facts:
            facts.append(fact_entry)
        if len(facts) >= 7:
            break
    pending_scheds = [s for s in schedules if s.status == "scheduled"]
    if pending_scheds:
        next_s = pending_scheds[0]
        facts.append(
            f"Next scheduled action: {next_s.title} at {next_s.next_run_at.isoformat()} UTC ({next_s.schedule_mode})"
        )
    return facts[:8]


def _default_dual_suggestions(
    *,
    interest: str,
    sentiment: str,
    conv: Optional[WhatsAppConversation],
    deals: list[WhatsAppDeal],
    schedules: list[WhatsAppScheduledTask],
    inbound_count: int,
    display_name: str,
) -> tuple[str, str]:
    """Return (owner_suggestion, pondo_suggestion) tailored to overall chat state."""
    if interest == "paused" or sentiment == "frustrated" or (conv and conv.status == "paused"):
        return (
            "Do not contact this customer. Review consent and the last inbound message.",
            "Stay completely paused on automated outreach and protect customer trust unless resumed manually.",
        )
    if conv and conv.status == "human_handling":
        return (
            f"Reply directly in WhatsApp Inbox to address {display_name}'s request, then hand back to AI when ready.",
            "Stand by quietly while you handle the thread personally, ready to resume when toggled back to AI.",
        )
    if deals and deals[0].status == "agreed":
        return ("Review the buyer's offer and confirm terms before marking this deal won.",
                "Keep the offer pending owner confirmation.")
    if deals and deals[0].status == "closed_won":
        return ("Review the closing record.", "Keep a record of the confirmed terms.")
    if deals and deals[0].status == "negotiating":
        offer_note = (
            f" (buyer offered ₹{deals[0].current_offer:,})"
            if deals[0].current_offer
            else ""
        )
        return (
            f"Keep an eye on '{deals[0].title}'{offer_note} — decide whether flexible payment terms or perks can close faster.",
            "Continue empathetic negotiation above your confidential floor price in their exact language and follow up gently if silent.",
        )
    if any(s.status == "scheduled" for s in schedules):
        return (
            "No manual push needed right now — review scheduled reminders in Automations if you want to adjust timing.",
            "Execute the upcoming scheduled follow-up on time and adapt to the customer's reply automatically.",
        )
    if inbound_count == 0:
        return (
            f"Double-check if {display_name} prefers a quick intro call or wait 12-24 hours for their WhatsApp reply.",
            "Wait politely for their first response, or trigger a gentle low-pressure check-in tomorrow.",
        )
    if interest == "hot":
        return (
            f"Prioritize {display_name} today — confirm availability, inventory lock, or direct callback slot.",
            "Confirm their preferred slot/next step in a natural 2-sentence reply and set an automatic self-reminder.",
        )
    return (
        f"Share any special offer, brochure, or flexible option you want highlighted to {display_name}.",
        "Keep conversing naturally in their language/tone and ask one easy question to move the goal forward.",
    )


def get_communication_guidance_for_customer(customer: Optional[WhatsAppCustomer]) -> str:
    """Return short prompt guidance derived from the saved customer communication report."""
    if not customer:
        return ""
    extra = customer.extra_data or {}
    report = extra.get("report")
    if not isinstance(report, dict):
        return ""
    comm = report.get("communication_profile") or {}
    intent = report.get("detected_intent") or ""
    guidance = comm.get("adaptation_guidance") or ""
    sentiment = report.get("sentiment") or ""
    parts = [p for p in [guidance, f"Detected Intent: {intent}" if intent else "", f"Current Sentiment: {sentiment}" if sentiment else ""] if p]
    return " | ".join(parts)


def refresh_customer_report(
    db: Session,
    workspace_id: str,
    customer_id: str,
    *,
    use_llm: bool = False,
) -> Optional[dict[str, Any]]:
    """Compute/refresh and persist a structured Customer Intelligence Report on WhatsAppCustomer."""
    customer = db.scalar(
        select(WhatsAppCustomer).where(
            WhatsAppCustomer.id == customer_id,
            WhatsAppCustomer.workspace_id == workspace_id,
        )
    )
    if customer is None:
        return None

    convs = list(
        db.scalars(
            select(WhatsAppConversation)
            .where(
                WhatsAppConversation.workspace_id == workspace_id,
                WhatsAppConversation.customer_id == customer_id,
            )
            .order_by(desc(WhatsAppConversation.updated_at))
        )
    )
    conv = convs[0] if convs else None

    msgs = []
    executions: list[AgentExecution] = []
    if conv is not None:
        msgs = list(
            db.scalars(
                select(WhatsAppMessage)
                .where(
                    WhatsAppMessage.workspace_id == workspace_id,
                    WhatsAppMessage.conversation_id == conv.id,
                )
                .order_by(WhatsAppMessage.created_at.desc(), WhatsAppMessage.id.desc())
                .limit(60)
            )
        )
        msgs.reverse()
        executions = list(
            db.scalars(
                select(AgentExecution)
                .where(
                    AgentExecution.workspace_id == workspace_id,
                    AgentExecution.conversation_id == conv.id,
                )
                .order_by(desc(AgentExecution.created_at))
                .limit(20)
            )
        )

    deals = list(
        db.scalars(
            select(WhatsAppDeal)
            .where(
                WhatsAppDeal.workspace_id == workspace_id,
                WhatsAppDeal.customer_phone == customer.phone,
            )
            .order_by(desc(WhatsAppDeal.updated_at))
        )
    )

    schedules = list(
        db.scalars(
            select(WhatsAppScheduledTask)
            .where(
                WhatsAppScheduledTask.workspace_id == workspace_id,
                WhatsAppScheduledTask.customer_id == customer.id,
            )
            .order_by(desc(WhatsAppScheduledTask.updated_at))
        )
    )

    inbound_msgs = [m for m in msgs if m.direction == "inbound"]
    inbound_texts = [m.body for m in inbound_msgs if (m.body or "").strip()]

    outbound_msgs = [m for m in msgs if m.direction == "outbound"]
    display_name = customer.name or customer.profile_name or f"+{customer.phone}"
    comm_profile = _detect_language_and_tone(inbound_texts)
    detected_intent, interest_level, sentiment = _infer_intent_and_interest(
        inbound_texts=inbound_texts,
        conv=conv,
        deals=deals,
        executions=executions,
    )
    key_facts = _extract_key_facts(customer, inbound_texts, conv, deals, schedules)
    owner_suggestion, pondo_suggestion = _default_dual_suggestions(
        interest=interest_level,
        sentiment=sentiment,
        conv=conv,
        deals=deals,
        schedules=schedules,
        inbound_count=len(inbound_msgs),
        display_name=display_name,
    )
    next_action = pondo_suggestion

    last_customer_reply = inbound_msgs[-1].body if inbound_msgs else None
    last_ai_message = outbound_msgs[-1].body if outbound_msgs else None
    conversation_highlights = [
        {
            "sender": "Customer" if m.direction == "inbound" else (
                "PONDO AI" if (m.extra_data or {}).get("sender_type") == "ai" else "Team"),
            "direction": m.direction,
            "text": (m.body or "")[:240],
            "created_at": m.created_at.isoformat() if m.created_at else None,
        }
        for m in msgs[-6:]
    ]

    summary = (
        f"Overall chat with {display_name} ({len(outbound_msgs)} outbound messages, {len(inbound_msgs)} customer replies): "
        f"PONDO AI has engaged around {detected_intent}, and the customer responds in {comm_profile['language']} "
        f"({comm_profile['tone'].replace('_', ' ')}, sentiment: {sentiment}, interest: {interest_level})."
    )

    if use_llm and gemini_provider.is_configured() and msgs and not deals and interest_level != "paused":
        try:
            def _mask_pii(raw_text: str) -> str:
                masked = re.sub(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b", "[email]", str(raw_text or ""))
                masked = re.sub(r"(?<!\d)(?:\+?\d[\d\s\-]{8,14}\d)(?!\d)", "[phone]", masked)
                return masked

            transcript = "\n".join(
                f"{'Customer' if m.direction == 'inbound' else 'PONDO'}: {_mask_pii(m.body)}"
                for m in msgs[-25:]
            )
            masked_phone_tail = f"***{str(customer.phone)[-4:]}" if customer.phone else "unknown"
            report_schema: dict[str, Any] = {
                "type": "OBJECT",
                "properties": {
                    "summary": {"type": "STRING"},
                    "detected_intent": {"type": "STRING"},
                    "interest_level": {"type": "STRING", "enum": ["hot", "warm", "cold", "paused", "closed_won"]},
                    "sentiment": {"type": "STRING", "enum": ["positive", "neutral", "hesitant", "frustrated"]},
                    "owner_suggestion": {"type": "STRING"},
                    "pondo_suggestion": {"type": "STRING"},
                },
                "required": ["summary", "detected_intent", "interest_level", "sentiment", "owner_suggestion", "pondo_suggestion"],
            }
            llm_raw = gemini_provider.generate_response(
                (
                    "Analyze the overall WhatsApp conversation between PONDO AI and this contact, "
                    "and produce a crisp JSON CRM intelligence report for the AI creator. "
                    "Only summarize facts explicitly present in the transcript below — never invent numbers, bookings, or promises.\n"
                    f"Customer: {display_name} ({masked_phone_tail})\n"
                    f"Active Deal: {deals[0].title if deals else 'None'} ({deals[0].status if deals else '-'})\n"
                    f"Notes: {_mask_pii(customer.notes or 'None')}\n\n"
                    f"Full Conversation Transcript (Customer + PONDO AI):\n{transcript}"
                ),
                {"instructions": "Output valid grounded JSON only covering both sides of the chat."},
                response_mime_type="application/json",
                response_schema=report_schema,
                temperature=0.0,
            )
            llm_data = json.loads(llm_raw.strip())
            if isinstance(llm_data, dict):
                from ai import grounding
                # Never let unverified LLM text overwrite deterministic key_facts or communication_guidance.
                cand_summary = str(llm_data.get("summary") or "").strip()
                if cand_summary:
                    ok_sum, _ = grounding.validate_ai_reply(
                        cand_summary,
                        verified_context=transcript,
                        allow_booking=False,
                        allow_schedule=False,
                        allow_handoff=True,
                        check_language=False,
                    )
                    if ok_sum:
                        summary = cand_summary
                # Pipeline stage and priority are computed from records, never a generated label.
                if llm_data.get("sentiment") in ("positive", "neutral", "hesitant", "frustrated"):
                    sentiment = llm_data["sentiment"]
                cand_owner = str(llm_data.get("owner_suggestion") or "").strip()
                if cand_owner:
                    ok_o, _ = grounding.validate_ai_reply(
                        cand_owner, verified_context=transcript, allow_booking=False,
                        allow_schedule=False, allow_handoff=True, check_language=False,
                    )
                    if ok_o:
                        owner_suggestion = cand_owner
                cand_pondo = str(llm_data.get("pondo_suggestion") or "").strip()
                if cand_pondo:
                    ok_p, _ = grounding.validate_ai_reply(
                        cand_pondo, verified_context=transcript, allow_booking=False,
                        allow_schedule=False, allow_handoff=True, check_language=False,
                    )
                    if ok_p:
                        pondo_suggestion = cand_pondo
                        next_action = pondo_suggestion
        except Exception as exc:
            logger.debug("Gemini deep report refresh skipped (using fast report): %s", exc)

    now_iso = utcnow().isoformat()
    report_payload: dict[str, Any] = {
        "customer_id": customer.id,
        "customer_name": display_name,
        "customer_phone": customer.phone,
        "summary": summary,
        "detected_intent": detected_intent,
        "interest_level": interest_level,
        "sentiment": sentiment,
        "communication_profile": comm_profile,
        "key_facts": key_facts,
        "owner_suggestion": owner_suggestion,
        "pondo_suggestion": pondo_suggestion,
        "next_recommended_action": next_action,
        "conversation_highlights": conversation_highlights,
        "last_customer_reply": last_customer_reply,
        "last_ai_message": last_ai_message,
        "outbound_messages": len(outbound_msgs),
        "conversation_id": conv.id if conv else None,
        "conversation_status": conv.status if conv else None,
        "handler_type": conv.handler_type if conv else None,
        "active_task": conv.subject[5:].strip() if conv and (conv.subject or "").startswith("TASK:") else None,
        "active_deal": {
            "id": deals[0].id,
            "title": deals[0].title,
            "status": deals[0].status,
            "asking_price": deals[0].asking_price,
            "target_price": deals[0].target_price,
            "current_offer": deals[0].current_offer,
            "currency": deals[0].currency,
        }
        if deals
        else None,
        "pending_schedules_count": sum(1 for s in schedules if s.status == "scheduled"),
        "total_messages": len(msgs),
        "inbound_messages": len(inbound_msgs),
        "last_message_preview": conv.last_message_preview if conv else "",
        "last_customer_message_at": (
            inbound_msgs[-1].created_at.isoformat() if inbound_msgs and inbound_msgs[-1].created_at else None
        ),
        "updated_at": now_iso,
    }

    from .reviews import lock_contact
    lock_contact(db, customer)
    extra = dict(customer.extra_data or {})
    extra["report"] = report_payload
    customer.extra_data = extra
    customer.last_seen_at = utcnow()
    db.commit()
    db.refresh(customer)
    return _current_advice(db, customer, report_payload)


def _current_advice(db, customer, report, holds=None):
    from application.lead_summary import restrictions, phone_key
    phone = phone_key(customer.phone)
    if holds is None:
        holds, _ = restrictions(db, customer.workspace_id, {phone})
    reasons = holds[phone]
    if not reasons:
        return report
    advice = "Do not contact." if "Opted out" in reasons else "Review restrictions in Inbox."
    message = ", ".join(reasons) + ". " + advice
    return dict(report, owner_suggestion=message, pondo_suggestion=message,
                next_recommended_action=message, restrictions=reasons)


def get_customer_report(db: Session, workspace_id: str, customer_id: str) -> Optional[dict[str, Any]]:
    """Fetch persisted customer report, generating it on demand if missing."""
    customer = db.scalar(
        select(WhatsAppCustomer).where(
            WhatsAppCustomer.id == customer_id,
            WhatsAppCustomer.workspace_id == workspace_id,
        )
    )
    if customer is None:
        return None
    report = (customer.extra_data or {}).get("report")
    if isinstance(report, dict) and report.get("summary"):
        return _current_advice(db, customer, report)
    return refresh_customer_report(db, workspace_id, customer_id, use_llm=False)


def list_customer_reports(db: Session, workspace_id: str, limit: int = 100) -> list[dict[str, Any]]:
    """Return all Customer Intelligence Reports for the workspace ordered by most recently active."""
    customers = list(
        db.scalars(
            select(WhatsAppCustomer)
            .where(WhatsAppCustomer.workspace_id == workspace_id)
            .order_by(desc(WhatsAppCustomer.last_seen_at))
            .limit(limit)
        )
    )
    from application.lead_summary import restrictions, phone_key
    holds, _ = restrictions(db, workspace_id, {phone_key(cust.phone) for cust in customers})
    reports: list[dict[str, Any]] = []
    for cust in customers:
        rep = (cust.extra_data or {}).get("report")
        if not isinstance(rep, dict) or not rep.get("summary"):
            rep = refresh_customer_report(db, workspace_id, cust.id, use_llm=False)
        if rep:
            reports.append(_current_advice(db, cust, rep, holds))
    return reports
