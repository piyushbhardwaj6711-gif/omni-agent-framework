"""Shared web and WhatsApp grounding against the workspace's live approvals."""
import re

from sqlalchemy import select

from ai import whatsapp_voice as voice
from ai.gemini_limits import knowledge_scope
from application.answer_language import render
from application.retrieval import contextual_question, eligible, fingerprint, normalize, rank, terms, unsafe
from db.base import open_session, utcnow
from db.models import BusinessAnswer


def decline(tone, reason):
    tone = tone or {"language_code": "en"}
    meta = {"method": reason, "expired": reason == "expired"}
    if reason == "ambiguous":
        return voice.localized(tone,
            "Which project or option do you mean? That’ll help me check the right details.",
            "Aap kis project ya option ki baat kar rahe hain?",
            "आप किस प्रोजेक्ट या विकल्प की बात कर रहे हैं?"), meta
    return voice.localized(tone,
        "I don’t have a verified answer for that yet. Would you like to check with the team?",
        "Ye detail abhi confirm nahi hai. Kya aap team se check karna chahenge?",
        "इस जानकारी की अभी पुष्टि नहीं है। क्या आप टीम से पूछना चाहेंगे?"), meta


def _answer(session, item, method, tone, version=None, *, release=False):
    version = version or (item.answer, item.approved_at)
    if release:
        # A standalone web lookup has no writes. Give the connection back
        # during provider waits. Never close a caller's WhatsApp transaction.
        session.close()
    text, rendering, language = render(version[0], tone or {}, approval=(item.question, version[1].isoformat()))
    # Both selection and translation can take time. Check again before releasing
    # any text, even on an exact FAQ match.
    fresh = session.get(BusinessAnswer, (item.workspace_id, item.question), populate_existing=True)
    if not fresh or fresh.expires_at <= utcnow() or (fresh.answer, fresh.approved_at) != version:
        return decline(tone, "expired")
    return text, {"source": fresh.source, "question": fresh.question, "method": method,
                  "language": language, "rendering": rendering,
                  "reference": fingerprint(fresh.question, fresh.answer),
                  "locator": (fresh.retrieval or {}).get("locator", ""),
                  "approved_at": fresh.approved_at.isoformat() + "Z"}


_PERSONAL_BOOKING = re.compile(
    r"\b(?:my|our|mera|meri|hamara|hamari)\s+(?:unit|apartment|flat|home|booking|reservation)"
    r".{0,35}\b(?:booked|reserved|confirmed|status|pakka|confirm|book)\b|"
    r"\b(?:confirm|status of)\s+(?:my|our)\s+(?:booking|reservation)\b|"
    r"(?:मेरा|मेरी|हमारी)\s*(?:फ्लैट|यूनिट|बुकिंग).{0,30}(?:बुक|पक्की|कन्फर्म|स्थिति)"
)


@knowledge_scope
def lookup(workspace, question, tone, *, db=None, history=(), previous_reference=None):
    key = normalize(question)
    if not key or len(key) > 240 or not eligible(key) or voice.IDENTITY.search(key) or voice.is_opt_out(key):
        return None
    if _PERSONAL_BOOKING.search(key):
        # Neither an FAQ nor a generated answer can verify a customer-specific transaction.
        return voice.localized(tone or {"language_code": "en"},
            "I can’t verify your booking here. Please check the confirmation with the sales team.",
            "Main yahan aapki booking verify nahi kar sakta. Sales team se confirmation check kar lijiye.",
            "मैं यहाँ आपकी बुकिंग की पुष्टि नहीं कर सकता। कृपया सेल्स टीम से पुष्टि करें।"), {"method": "unverified"}
    session = db if db is not None else open_session()
    if session is None:
        return None
    try:
        item = session.get(BusinessAnswer, (workspace, key), populate_existing=True)
        if item and item.workspace_id == workspace and item.question == key:
            if item.expires_at <= utcnow():
                return decline(tone, "expired")
            return _answer(session, item, "exact", tone, release=db is None)
        # Do not steal discovery, preferences, objections or action requests.
        if not ("?" in question or "？" in question or re.search(
                r"\b(what|which|where|when|how|does|is|do|are|can|could|tell|share|kya|kab|kitn\w*|kahan)\b|क्या|कब|कित|कहाँ", key)
                or (len(key.split()) <= 3 and not re.search(r"\d|budget|want|need|prefer", key))):
            return None
        if not terms(key):
            return None
        rows = session.scalars(select(BusinessAnswer).filter_by(workspace_id=workspace)
                               .where(BusinessAnswer.expires_at > utcnow())
                               .execution_options(populate_existing=True)).all()
        if not rows:
            # Prevent a paraphrase of a withdrawn FAQ from reverting to free generation.
            archived = session.scalars(select(BusinessAnswer.question).filter_by(workspace_id=workspace))
            if any(set(terms(key)) & set(terms(old)) for old in archived):
                return decline(tone, "expired")
            return None
        rows = [row for row in rows if not unsafe(row.question + " " + row.answer)]
        # Resolve a short answer to our own immediately preceding clarification.
        # Re-retrieve live evidence, never treat a prior user statement as evidence.
        if len(history) >= 2 and str(history[-1].get("role")).casefold() != "user" and len(key.split()) <= 3:
            previous = history[-2].get("content") or ""
            if (history[-1].get("content") in {
                    decline({"language_code": language}, "ambiguous")[0]
                    for language in ("en", "hinglish", "hi_devanagari")}
                    and eligible(previous) and len(previous) <= 240
                    and any(set(terms(key)) <= set(terms(row.question)) for row in rows)):
                question = previous + " " + question
        if db is None:
            session.close()
        search = contextual_question(question, history, rows, previous_reference)
        best, method = rank(search, rows)
        if method == "skip":
            return None
        if best is None:
            return decline(tone, method)
        # Reject a withdrawal or edit made while waiting on the model.
        version = best.answer, best.approved_at
        fresh = session.get(BusinessAnswer, (workspace, best.question), populate_existing=True)
        if not fresh or fresh.expires_at <= utcnow() or (fresh.answer, fresh.approved_at) != version:
            return decline(tone, "expired")
        return _answer(session, fresh, method, tone, version, release=db is None)
    finally:
        if db is None:
            session.close()
