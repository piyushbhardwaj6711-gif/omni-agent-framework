"""Shared Intent-and-Tone analyzer for genuinely human, empathetic AI adaptation."""

from __future__ import annotations

import re
from typing import Any

_HINGLISH_WORDS_RE = re.compile(
    r"\b(hai|hain|ho|hoga|hogi|kya|kaise|kaisa|karo|karna|karenge|bhejo|bhej|"
    r"bhai|yaar|ji|aap|mein|hum|nahi|haan|han|kal|aaj|abhi|baad|subah|"
    r"aur|ka|ki|ke|kahan|aapke|mujhe|lagega|padega|shaam|raat|kitna|kitne|kitni|kab|milega|milegi|uska|uski|usme|chahiye|dikhao|dekh|baat|thoda|zyada|kam|namaste|mera|yaad|shukriya|zyada|abhi|koi|bhi|chahte|"
    r"ruko|band|mat|pareshan|paisa|ghar|batao|bataiye|samjho|chahie)\b",
    re.IGNORECASE,
)

_FORMAL_RE = re.compile(
    r"\b(kindly|could\s+you|would\s+like|please\s+(?:share|assist|provide)|"
    r"regards|sir|madam|sincerely|appreciate|confirm|kripya|bataiye)\b|कृपया|महोदय|बताइए",
    re.IGNORECASE,
)

_CASUAL_RE = re.compile(
    r"\b(hey|hi|bro|bhai|yaar|buddy|boss|cool|okie+|haan\s+ji|cheers|sup)\b|यार|भाई",
    re.IGNORECASE,
)

_URGENT_RE = re.compile(
    r"\b(urgent|asap|immediately|right\s+now|quick|quickly|jaldi|abhi\s+chahiye|fast)\b|जल्दी|तुरंत",
    re.IGNORECASE,
)

_HESITANT_RE = re.compile(
    r"\b(think\s+about|not\s+sure|maybe|confused|soch|expensive|mahanga|stretch|tight|hesitant|doubt)\b|महँगा|महंगा|सोच रहा",
    re.IGNORECASE,
)

_CONCERNED_RE = re.compile(
    r"(\b(?:issue|problem|delay|frustrat\w*|annoyed|upset|wrong|bad|worst|pareshan|gussa|worried|concerned|chinta|tension)\b|चिंता|फ़िक्र|परेशान|!!+)",
    re.IGNORECASE,
)


def detect_user_tone(text: str) -> dict[str, Any]:
    """Detect user's language, emotional tone, brevity, and natural-human adaptation guidance."""
    raw = (text or "").strip()
    if not raw:
        return {
            "language": "English / Hinglish",
            "language_code": "auto",
            "tone": "warm_conversational",
            "brief": False,
            "human_guidance": (
                "First understand intent and tone, speak like a warm everyday human, then present the clear result."
            ),
        }

    has_devanagari = any("\u0900" <= ch <= "\u097f" for ch in raw)
    hinglish_hits = len(_HINGLISH_WORDS_RE.findall(raw))
    if has_devanagari:
        lang = "Hindi (Devanagari)"
        lang_code = "hi_devanagari"
    elif hinglish_hits >= 1:
        lang = "Hinglish"
        lang_code = "hinglish"
    else:
        lang = "English"
        lang_code = "en"

    if _CONCERNED_RE.search(raw):
        tone = "frustrated_concerned"
        tone_hint = "Empathize calmly first, validate their concern genuinely without defensiveness, then give the cleanest solution."
    elif _URGENT_RE.search(raw):
        tone = "urgent_direct"
        tone_hint = "Acknowledge urgency warmly and deliver the direct answer right away without fluff."
    elif _HESITANT_RE.search(raw):
        tone = "hesitant_thoughtful"
        tone_hint = "Be reassuring, patient, and zero-pressure; address doubts gently before suggesting options."
    elif _CASUAL_RE.search(raw):
        tone = "casual_friendly"
        tone_hint = "Match their relaxed, relatable, everyday human warmth without stiff corporate jargon."
    elif _FORMAL_RE.search(raw):
        tone = "formal_polite"
        tone_hint = "Respond articulately, courteously, and respectfully like an attentive human advisor."
    else:
        tone = "warm_conversational"
        tone_hint = "Use simple, natural phrasing and stay transparent about being an AI assistant."

    brief = len(raw.split()) <= 8
    brevity_hint = (
        "Keep it crisp and natural (2-4 clear sentences + key result)."
        if brief
        else "Answer all points clearly in natural conversational flow."
    )

    return {
        "language": lang,
        "language_code": lang_code,
        "tone": tone,
        "brief": brief,
        "human_guidance": f"User language: {lang}. Detected tone: {tone.replace('_', ' ')}. {tone_hint} {brevity_hint}",
    }


_BEHAVIOR_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "discount_seeking",
        re.compile(r"\b(?:discount|bargain|kam\s+kar|less\s+kar|reduce|negotiab\w*|best\s+price|final\s+price|last\s+price|sasta|off\s+mil)\b|छूट|कम\s+कर", re.I),
        "Customer is negotiating/asking for price flexibility: acknowledge value calmly, never promise unapproved discounts or reveal confidential limits, and invite them to share a realistic offer or priority terms.",
    ),
    (
        "price_sensitive",
        re.compile(r"\b(?:expensive|costly|over\s*budget|tight\s+budget|stretch|mahanga|mehenga|mehnga|budget\s+se\s+(?:zyada|bahar)|afford|emi)\b|महंगा|महँगा", re.I),
        "Customer is budget-conscious: validate their budget respectfully without pressure, focus on affordability/trade-offs (area, size, payment structure), and ask what range feels comfortable.",
    ),
    (
        "skeptical",
        re.compile(r"\b(?:scam|trust|genuine|real\s+or\s+fake|proof|rera|hidden\s+charge|extra\s+charge|guarantee|sure\s+about|doubt|pakka|sach|bharosa)\b|भरोसा|पक्का|गारंटी", re.I),
        "Customer is cautious/skeptical: be transparent, calm, and factual—never overpromise or claim unverified approvals/guarantees. Offer verified facts only and offer to connect the team for documents.",
    ),
    (
        "comparing_options",
        re.compile(r"\b(?:compare|comparing|other\s+option|another\s+project|market\s+mein|competitor|better\s+option|alternative|versus|vs\.?|doosr\w*)\b|तुलना|दूसरा", re.I),
        "Customer is weighing alternatives: avoid bashing competitors; highlight verifiable differentiators and ask what 1-2 criteria matter most (location, carpet area, timeline, or budget).",
    ),
    (
        "ready_to_move",
        re.compile(r"\b(?:ready\s+to\s+(?:buy|move|book|shift|visit)|this\s+week|this\s+weekend|immediately|soon|asap|jaldi\s+lena|abhi\s+lena|token|book\s+now)\b|जल्दी|तुरंत", re.I),
        "Customer shows high buying readiness: keep friction low, confirm exact preferences clearly, and gather their preferred slot/contact step without falsely claiming a booking is confirmed.",
    ),
    (
        "indecisive",
        re.compile(r"\b(?:not\s+sure|maybe|think\s+about|need\s+time|confused|family\s+se\s+puch|wife\s+se|husband\s+se|parents\s+se|soch\s+ke|baad\s+mein)\b|सोच|परिवार", re.I),
        "Customer is still deciding (often with family): stay warm, patient, and zero-pressure; offer one helpful clarifying point so they feel supported rather than pushed.",
    ),
]


def detect_behavior_signals(text: str, history: list[dict[str, Any]] | tuple[dict[str, Any], ...] = ()) -> dict[str, Any]:
    """Identify customer buying-behavior cues to guide empathetic, lead-generating responses."""
    raw = (text or "").strip()
    signals: list[str] = []
    tips: list[str] = []
    for name, pat, tip in _BEHAVIOR_PATTERNS:
        if pat.search(raw):
            signals.append(name)
            tips.append(tip)

    words = raw.split()
    if 0 < len(words) <= 4 and not re.search(r"[?？]", raw):
        signals.append("busy_short")
        tips.append("Customer sent a very brief reply: mirror their brevity (1-2 short natural sentences) with one easy next question.")
    elif not signals and history:
        signals.append("warm_engaged")
        tips.append("Customer is actively engaged: advance the goal naturally by asking at most ONE helpful qualifying question.")

    return {
        "signals": signals,
        "guidance": " ".join(tips[:3]),
    }
