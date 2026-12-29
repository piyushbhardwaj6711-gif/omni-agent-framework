"""WhatsApp Agent Commander — executes owner orders from Web Chat on connected WhatsApp.

Allows a workspace owner to tell their AI agent directly inside Web Chat:
- "Negotiate with +919822001122 for Skyline 3BHK — asking 1.2 Cr, target 1.12 Cr, floor 1.05 Cr"
- "Check my WhatsApp messages / how is the deal with Rohan going?"
- "Message Rohan on WhatsApp that 1 covered parking is included"

Routes every outbound send through the workspace's active WhatsApp transport
(Personal WhatsApp Linked Device Bridge OR Official Meta Cloud API) and persists
all customers, threads, messages, and deals cleanly in SQLite/Postgres.
"""

from __future__ import annotations

import logging
import re
import uuid
from typing import Any, Optional

from sqlalchemy.orm import Session

from agents.base import AgentResponse
from ai.gemini_provider import gemini_provider
from db.base import open_session, utcnow
from db.models import (
    Agent,
    WhatsAppConnection,
    WhatsAppConversation,
    WhatsAppCustomer,
    WhatsAppDeal,
    WhatsAppMessage,
)

if False:  # Type-checking only; runtime import stays lazy to avoid circular cycle with execution_engine
    pass

logger = logging.getLogger(__name__)

_PHONE_RE = re.compile(r"(?:\+?\d[\d\-\s]{8,15}\d)")
_COMMAND_KEYWORDS_RE = re.compile(
    r"\b(whatsapp|negotiate|negotiat\w*|deal|deals|inbox|client|clients|reach out|talk to|chat with|speak (?:to|with)|"
    r"connect with|converse|inform|notify|write to|drop (?:a )?(?:msg|message|text)|let\s+[a-z\u0900-\u097f]+\s+know|"
    r"call\s+(?!me\b|you\b|us\b|my\b|it\b)[a-zA-Z\u0900-\u097f]+|"
    r"msg\s+\+?\d|dm\s+\+?\d|wa\s+\+?\d|wp\s+\+?\d|message\s+\+?\d|"
    r"(?:msg|dm|wa|wp|text|ping|message)\s+(?!me\b|you\b|us\b|my\b|the\b|a\b|an\b|status\b|history\b|preview\b|count\b|error\b|id\b|format\b|is\b|was\b|sent\b|delivered\b)[a-zA-Z\u0900-\u097f+]|"
    r"send\s+(?:a\s+)?(?:whatsapp|message|msg|dm)|send\s+.{1,40}\s+to\s+[a-zA-Z\u0900-\u097f+]|send\s+[a-zA-Z\u0900-\u097f]+\s+a\s+(?:msg|message|text)|"
    r"(?:ko|se)\s+(?:msg|message|text|dm|whatsapp|wa|bolo|bol\s+do|bol\s+dena|bol\b|bata\s+do|bhej\w*|baat\s+kar\w*|puch\w*|pooch\w*|samjha\w*|contact\s+kar\w*|reply\s+kar\w*|follow[ -]?up)\b|"
    r"\b(?:bhej\s*do|bhejo|bhejna|baat\s+karo|msg\s+karo|msg\s+kar|message\s+karo|bolo\s+ki|bol\s+dena|bata\s+do|se\s+pucho|se\s+poocho|se\s+pooch|kaunsi\s+lead|kya\s+hua)\b|"
    r"check\s+(?:my\s+)?(?:whatsapp|chats?|messages?|msgs?|leads?|deals?|reports?|schedules?|approvals?|reviews?|[a-zA-Z]+'?s\s+(?:chat|messages?))|"
    r"(?:show|read|view)\s+[a-zA-Z]+'?s\s+(?:chat|messages?)|"
    r"(?:prev(?:ious|oius)?|preivous|privious|past|recent|old|earlier|unread|latest)\s+(?:whatsapp\s+|wa\s+|client\s+|customer\s+)?(?:messages?|msgs?|chats?|conversations?|threads?|replies|leads?|deals?|reports?|history)|"
    r"(?:hot|warm|interested|priority|top|hottest)\s+(?:leads?|customers?|buyers?|prospects?|deals?|contacts?)|"
    r"pending\s+(?:approvals?|reviews?|messages?)|awaiting\s+(?:approval|review)|"
    r"who\s+(?:all\s+)?(?:replied|messaged|responded|needs?\s+follow[ -]?up|are\s+my\s+(?:hottest\s+)?buyers?)|"
    r"status\s+of|counter\s*offer|floor\s*price|schedule|scheduled|follow\s*up|coordinate|ask\s+them|"
    r"remind\w*|report\w*|baje|daily|tomorrow|again\s+and\s+again|every\s+\d+\s*(?:hours?|days?|mins?))\b|"
    r"(?:मैसेज|संदेश).{0,16}(?:भेज|करो|कर|दिखाओ)|मेरे\s+पिछले\s+मैसेज|कौन\s*सी\s+लीड्स?\s+हॉट|"
    r"बात\s*करो|पूछो|को\s+बोलो|को\s+बोल\s+दो|के\s+साथ|डील|नेगोशिएट|बजे|कल",
    re.IGNORECASE,
)


# A planner classification cannot grant permission for an external action.
_OUTBOUND_REQUEST = re.compile(
    r"^(?:(?:hi|hey|pondo|please|pls|kindly|okay|ok|now|yaar|bro|bhai|just|can you|could you|would you|"
    r"i want(?: you)? to|i need to|let'?s|on whatsapp[, ]+|for\s+\+?\d[\d\-\s]{7,15}\d[, ]+|"
    r"tell (?:my |the )?agent to|help me|go ahead and|start)[, ]+)*"
    r"(?:send|msg|message|text|dm|wp|wa|whatsapp|ping|reply|tell|inform|notify|write to|drop (?:a )?(?:msg|message|text)|"
    r"let\s+[a-z\u0900-\u097f]+(?:\s+[a-z\u0900-\u097f]+)?\s+know|call|"
    r"reach out|talk to|chat with|speak (?:to|with)|connect with|converse|handle|contact|ask|coordinate|"
    r"follow[ -]?up|schedule|remind|negotiate|negotiat(?:ing|ion)|start (?:a )?(?:deal|negotiation)|"
    r"order (?:my |the )?agent|update|change|lower|raise|close)\b|"
    r"^(?:(?:hi|hey|pondo|please|pls|kindly|okay|ok|now|yaar|bro|bhai|just)[, ]+)*"
    r"[a-z\u0900-\u097f]+(?:\s+[a-z\u0900-\u097f]+){0,2}\s+(?:ko|se|को|से|के\s+साथ)\s+"
    r"(?:msg|message|text|dm|whatsapp|wa|bolo|bol\s+do|bol\s+dena|bol\b|bata\s+do|bhej\w*|baat|puch\w*|pooch\w*|samjha\w*|contact|reply|follow[ -]?up|negotiate|मैसेज|संदेश|बात|पूछ|बोल|डील|नेगोशिएट)|"
    r"\b(?:bhej do|bhejo|baat karo|negotiat(?:e|ion) karo|msg karo|msg kar|message karo|ko bolo|ko bol\b|bol dena|bata do|se pucho|se poocho|se pooch)\b|"
    r"भेज दो|भेजो|बात करो|पूछो|को बोलो|को बोल दो|के साथ.{0,24}(?:डील|नेगोशिएट)",
    re.I,
)
_DRAFT_REQUEST = re.compile(r"^(?:(?:can you|could you|please|help me|pls|kindly) )*(?:draft|write|compose|suggest|prepare a draft)\b", re.I)
_NAME_STOPWORDS = {
    "me", "you", "us", "her", "him", "them", "she", "he", "they", "it", "this", "that",
    "my", "your", "our", "their", "his", "the", "a", "an", "to", "on", "at", "in", "of",
    "for", "with", "about", "and", "or", "is", "are", "was", "were", "please", "pls", "kindly",
    "whatsapp", "wa", "wp", "msg", "message", "messages", "text", "dm", "ping", "call", "chat", "chats",
    "inbox", "deals", "leads", "history", "threads", "replies", "updates", "approvals", "contacts",
    "connected", "linked", "working", "talk", "speak", "connect", "contact", "reach", "out", "follow",
    "up", "negotiate", "deal", "client", "customer", "lead", "buyer", "seller", "person", "someone",
    "anyone", "everyone", "all", "nobody", "number", "phone", "mobile", "no", "account", "list",
    "property", "flat", "home", "bhk", "price", "floor", "target", "asking", "min", "minimum",
    "saying", "say", "reply", "status", "report", "reports", "schedule", "reminder", "remind",
    "hi", "hello", "hey", "namaste", "now", "today", "tomorrow", "kal", "aaj", "abhi",
    "bhai", "yaar", "bro", "pondo", "agent", "bot", "ai", "ko", "se", "ki", "ka", "ke",
    "bhejo", "bhej", "do", "karo", "kar", "bolo", "bol", "bata", "dena", "pucho", "poocho", "pooch", "baat", "mat",
    "nahi", "just", "draft", "write", "compose", "check", "show", "view", "previous",
    "preivous", "recent", "old", "past", "new", "hot", "warm", "pending", "again", "back",
    "politely", "naturally", "nicely", "quickly", "urgent", "only", "same", "also", "then",
    "unse", "unko", "usse", "usko", "inhe", "unhe",
    "if", "don", "dont", "forget", "whether", "when", "where", "who", "why", "how",
    "can", "could", "would", "will", "should", "not", "never",
    "मैसेज", "संदेश", "भेजो", "भेज", "करो", "बात", "पूछो", "बोलो", "को", "से", "कि", "मत", "डील", "नेगोशिएट", "साथ",
}
_CHECK_OVERVIEW_RE = re.compile(
    r"\b(?:check|show|list|view|read|tell\s+me\s+about|summarize|summary|give\s+(?:me\s+)?(?:an?\s+)?(?:overview|summary|update)|"
    r"what\s+(?:happened|are|were)|which\s+(?:are|were|ones?|leads?|customers?|clients?|chats?|messages?)|who\s+(?:all\s+)?(?:replied|messaged|responded|are\s+my\s+(?:hottest\s+)?buyers?)|"
    r"is\s+(?:my\s+)?whatsapp\s+(?:connected|linked|working)|are\s+we\s+(?:connected|linked)\s+to\s+whatsapp|"
    r"which\s+whatsapp\s+number\s+is\s+connected|whatsapp\s+status|my\s+whatsapp\s+contacts|"
    r"status|how\s+is|replies|inbox|reports?|report|kaunsi\s+lead|ka\s+kya\s+hua|kya\s+status|"
    r"(?:prev(?:ious|oius)?|preivous|privious|past|recent|earlier|unread|latest)\s+(?:whatsapp\s+|wa\s+|client\s+|customer\s+)?(?:messages?|msgs?|chats?|conversations?|threads?|replies|leads?|deals?|reports?|history)|"
    r"(?:hot|warm|interested|priority|top|hottest)\s+(?:leads?|customers?|buyers?|prospects?|deals?|contacts?)|"
    r"pending\s+(?:approvals?|reviews?|messages?)|awaiting\s+(?:approval|review))\b|"
    r"(?:मेरे\s+पिछले\s+मैसेज|पिछले\s+मैसेज\s+दिखाओ|कौन\s*सी\s+लीड्स?\s+हॉट)",
    re.I,
)
_ACTION_FOLLOWUP_RE = re.compile(
    r"^(?:(?:please|pls|just|you can|go ahead and)\s+)*"
    r"(?:ask|confirm|find out|check if|pitch|offer|invite|follow[ -]?up|qualify|convert|generate|"
    r"schedule|book|share|explain|discuss|mention|tell\s+(?:her|him|them|the\s+(?:client|customer|lead))|"
    r"let\s+(?:her|him|them)\s+know|goal\s*[:\-]|task\s*[:\-]|about\s+\S)",
    re.I,
)


def _extract_contact_name(text: str) -> Optional[str]:
    """Deterministically extract a literal recipient name from owner English/Hinglish/Hindi text."""
    raw = (text or "").strip()
    if not raw or _PHONE_RE.search(raw):
        return None

    def _clean_candidate(cand: str) -> Optional[str]:
        tokens = re.findall(r"[A-Za-z\u0900-\u097f]+", cand or "")
        picked: list[str] = []
        for tok in tokens:
            low = tok.casefold()
            if low in _NAME_STOPWORDS:
                break
            if len(tok) < 2:
                break
            picked.append(tok)
            if len(picked) >= 2:
                break
        if not picked:
            return None
        return " ".join(picked)

    # Avoid treating "WhatsApp messages/chats/inbox/deals/leads/status" or read-only checks as recipient names
    if re.search(
        r"\bwhatsapp\s+(?:messages?|chats?|inbox|deals?|leads?|history|threads?|replies|updates?|approvals?|contacts?|connected|linked|working|status)\b",
        raw,
        re.I,
    ):
        return None
    if re.match(r"^\s*(?:check|show|read|view|list|summarize)\s+(?:my\s+|the\s+)?(?:chat|messages?|inbox|deals?|leads?)\b", raw, re.I):
        return None

    # 1. Hinglish / Hindi postposition: "Deepak ko msg bhejo", "रोहन के साथ डील नेगोशिएट करो", "दीपक को मैसेज भेजो"
    m_hi = re.match(
        r"^(?:(?:hi|hey|pondo|please|pls|kindly|just|ok|okay|now|yaar|bro|bhai)[, ]+)*"
        r"([A-Za-z\u0900-\u097f]+(?:\s+[A-Za-z\u0900-\u097f]+)?)\s+(?:ko|se|को|से|के\s+साथ)\s+"
        r"(?:msg|message|text|dm|whatsapp|wa|bolo|bol\s+do|bol\s+dena|bol\b|bata\s+do|bhej\w*|baat|puch\w*|pooch\w*|samjha\w*|contact|reply|follow[ -]?up|negotiate|मैसेज|संदेश|बात|पूछ|बोल|डील|नेगोशिएट)",
        raw,
        re.I,
    )
    if m_hi:
        found = _clean_candidate(m_hi.group(1))
        if found:
            return found

    # 1b. "send hi to Neha", "drop a message to Deepak", "let Deepak know", "negotiate 3BHK with Karan", "send Rahul a message"
    for pat in (
        r"\bsend\s+.{1,60}?\s+to\s+([A-Za-z\u0900-\u097f]+(?:\s+[A-Za-z\u0900-\u097f]+)?)",
        r"\bsend\s+([A-Za-z\u0900-\u097f]+(?:\s+[A-Za-z\u0900-\u097f]+)?)\s+a\s+(?:msg|message|text)\b",
        r"\bdrop\s+(?:a\s+)?(?:msg|message|text)\s+to\s+([A-Za-z\u0900-\u097f]+(?:\s+[A-Za-z\u0900-\u097f]+)?)",
        r"\blet\s+([A-Za-z\u0900-\u097f]+(?:\s+[A-Za-z\u0900-\u097f]+)?)\s+know\b",
        r"\bnegotiate\s+(?:[A-Za-z0-9#\-/ ]{1,30}?\s+)?with\s+([A-Za-z\u0900-\u097f]+(?:\s+[A-Za-z\u0900-\u097f]+)?)",
        r"\b(?:write|reply)\s+to\s+([A-Za-z\u0900-\u097f]+(?:\s+[A-Za-z\u0900-\u097f]+)?)",
        r"\bcall\s+([A-Za-z\u0900-\u097f]+(?:\s+[A-Za-z\u0900-\u097f]+)?)",
    ):
        m_sp = re.search(pat, raw, re.I)
        if m_sp:
            found = _clean_candidate(m_sp.group(1))
            if found:
                return found

    # 2. English verb + recipient name: iterate ALL matches so "remind me to message Rohan" skips "me" and picks "Rohan".
    en_pat = re.compile(
        r"\b(?:msg|message|text|dm|wp|wa|ping|inform|notify|contact|reach\s+out\s+to|talk\s+to|chat\s+with|"
        r"speak\s+(?:to|with)|connect\s+with|follow[ -]?up\s+with|negotiate\s+with|ask|tell|remind)\s+"
        r"(?:on\s+whatsapp\s+to\s+|to\s+|with\s+)?([A-Za-z\u0900-\u097f]+(?:\s+[A-Za-z\u0900-\u097f]+)?)",
        re.I,
    )
    for m_en in en_pat.finditer(raw):
        found = _clean_candidate(m_en.group(1))
        if found:
            return found
    return None


def _strip_owner_boundaries(goal: str) -> str:
    """Remove private owner-only directives (floor/discount/never-reveal rules) before customer-facing phrasing."""
    parts = re.split(r"[,.;|\n]+", goal or "")
    safe: list[str] = []
    private_re = re.compile(
        r"\b(?:don['’]?t|do\s+not|never|avoid|without|mat\s+batana|nahi\s+batana|keep\s+secret|"
        r"confidential|secret|floor\s*(?:price)?|minimum\s*(?:price)?|lowest\s*(?:price)?|"
        r"internal\s+limit|no\s+discount|promise\s+(?:any\s+)?discount|reveal\s+(?:the\s+)?(?:floor|minimum|limit))\b",
        re.I,
    )
    for part in parts:
        p = part.strip()
        if not p or private_re.search(p):
            continue
        safe.append(p)
    return ", ".join(safe).strip()


def _extract_substantive_goal(text: str, contact_name: Optional[str] = None) -> str:
    cleaned = re.sub(_PHONE_RE, " ", text or "")
    if contact_name:
        for tok in contact_name.split():
            if len(tok) >= 2:
                cleaned = re.sub(r"(?<!\w)" + re.escape(tok) + r"(?!\w)", " ", cleaned, flags=re.I)
    cleaned = re.sub(
        r"\b(?:hi|hey|hello|pondo|please|pls|kindly|okay|ok|now|just|can|could|would|you|me|for|to|with|and|on|"
        r"whatsapp|wa|wp|msg|message|text|dm|ping|reach\s+out|contact|talk|chat|speak|connect|converse|handle|"
        r"start|have|a|an|the|conversation|her|him|them|this|person|number|client|customer|lead|"
        r"ko|se|ki|ka|ke|karo|kar|bhejo|bhej|do|bolo|bol|baat|unse|unko|usse|usko|bhai|yaar|bro|"
        r"politely|naturally|nicely|like\s+a\s+human)\b|"
        r"(?:मैसेज|संदेश|भेजो|भेज|करो|बात|को|से|कि)",
        " ",
        cleaned,
        flags=re.I,
    )
    return " ".join(cleaned.strip(" ,.!?:;-—").split())


def _clean_task_goal(text: str, contact_name: Optional[str] = None) -> Optional[str]:
    eff_name = contact_name if contact_name is not None else _extract_contact_name(text)
    if len(_extract_substantive_goal(text, eff_name)) < 3:
        return None
    cleaned = (text or "").strip()
    # Strip Hinglish opener ("Deepak se poocho ki ...")
    if eff_name:
        cleaned = re.sub(
            r"^(?:(?:hi|hey|pondo|please|pls|kindly|just|now|ok|okay)\s+)*"
            + re.escape(eff_name)
            + r"\s+(?:ko|se|को|से)\s+(?:baat\s+karo|pucho|poocho|poochho|pooch|samjhao|bolo|bol\s+do|bol\s+dena|bata\s+do|msg\s+bhejo|msg\s+kar|message\s+bhejo|msg\s+karo|message\s+karo|बात\s*करो|पूछो|बोलो)\s*(?:ki|कि|ke\s+baare\s+mein|about|that|:|-|,)*\s*",
            "",
            cleaned,
            flags=re.I,
        ).strip()
    cleaned = re.sub(
        r"^(?:(?:hi|hey|pondo|please|pls|kindly|just|now|go ahead and)\s+)*"
        r"(?:msg|message|text|dm|wa|wp|whatsapp|ping|reach out(?:\s+to)?|talk to|chat with|speak (?:to|with)|connect with|contact)\s+"
        r"(?:\+?\d[\d\-\s]{8,15}\d|"
        + (re.escape(eff_name) if eff_name else r"(?!\s)")
        + r")\s*(?:[,:\-]|\band\b|\bon\s+whatsapp\b|\bto\b)*\s*",
        "",
        cleaned,
        flags=re.I,
    ).strip(" ,.-—")
    # If owner wrote "ask her about ..." keep the core; avoid leaving raw "talk to her"
    if len(_extract_substantive_goal(cleaned, eff_name)) < 3:
        return None
    return cleaned


def _build_natural_opening(task_goal: str, target_name: Optional[str], owner_text: str = "") -> str:
    """Build a human-sounding, boundary-safe WhatsApp opening message (offline fallback)."""
    from ai.tone import detect_user_tone
    from ai import whatsapp_voice as voice

    public_goal = _strip_owner_boundaries(task_goal)
    tone = detect_user_tone(f"{task_goal} {owner_text}")
    greet_name = (target_name or "").strip().split(" ")[0] if target_name else ""
    hi_en = f"Hi {greet_name}" if greet_name else "Hi"
    hi_hing = f"Namaste {greet_name} ji" if greet_name else "Namaste"
    hi_hi = f"नमस्ते {greet_name} जी" if greet_name else "नमस्ते"

    low = public_goal.lower()
    asks_budget = bool(re.search(r"\b(budget|price\s+range|kitna\s+budget|बजट)\b", low))
    asks_interest = bool(re.search(r"\b(interest\w*|looking\s+for|dekh\s+rahe|pasand|want\w*|रुचि|चाहिए)\b", low))
    asks_visit = bool(re.search(r"\b(visit|tour|dekhne|slot|available|timing|time|विजिट|मिल)\b", low))
    m_bhk = re.search(r"\b([1-5]\s*bhk)\b", public_goal, re.I)
    bhk_str = m_bhk.group(1).upper().replace("  ", " ") if m_bhk else ""
    m_area = re.search(r"\bin\s+([A-Z][a-zA-Z]+(?:\s+[A-Z][a-zA-Z]+)?)", public_goal)
    area_str = m_area.group(1).strip() if m_area else ""
    prop_hint = " ".join(p for p in [bhk_str, f"in {area_str}" if area_str else ""] if p).strip() or "property options"

    if asks_interest and asks_budget:
        return voice.localized(
            tone,
            f"{hi_en}! I'm PONDO, an AI assistant reaching out on behalf of our team. Are you still exploring {prop_hint}, and what budget range feels comfortable for you?",
            f"{hi_hing}! Main PONDO hoon, team ki taraf se ek AI assistant. Kya aap abhi bhi {prop_hint} dekh rahe hain, aur aapka comfortable budget range kya hai?",
            f"{hi_hi}! मैं पोंडो, टीम की ओर से एक एआई सहायक हूँ। क्या आप अभी भी घर देख रहे हैं और आपका बजट कितना रहेगा?",
        )
    if asks_budget:
        return voice.localized(
            tone,
            f"{hi_en}! I'm PONDO, an AI assistant reaching out on behalf of our team. What budget range are you considering for {prop_hint}?",
            f"{hi_hing}! Main PONDO hoon, team ki taraf se ek AI assistant. {prop_hint} ke liye aapka approximate budget range kya hai?",
            f"{hi_hi}! मैं पोंडो, टीम की ओर से एक एआई सहायक हूँ। कृपया अपना अनुमानित बजट बता सकते हैं?",
        )
    if asks_visit:
        return voice.localized(
            tone,
            f"{hi_en}! I'm PONDO, an AI assistant from our team. Would you be interested in checking out {prop_hint}? Let me know a day that works and I'll share it with the team.",
            f"{hi_hing}! Main PONDO hoon, team ki taraf se ek AI assistant. Kya aap {prop_hint} dekhna chahenge? Apna suitable din bata dein, main team ke saath share kar dunga.",
            f"{hi_hi}! मैं पोंडो, टीम की ओर से एक एआई सहायक हूँ। क्या आप प्रॉपर्टी देखना चाहेंगे? अपनी सुविधाजनक तारीख बता दीजिए।",
        )

    cleaned_topic = re.sub(
        r"^(?:ask\s+(?:her|him|them|if|whether|about)|find\s+out\s+(?:if|whether|about)?|"
        r"check\s+(?:if|whether|with\s+(?:her|him|them))|tell\s+(?:her|him|them)|talk\s+(?:to\s+(?:her|him|them)\s+)?about|"
        r"follow\s*up\s+on|confirm\s+if|qualify|pitch)\s*",
        "",
        public_goal,
        flags=re.I,
    ).strip(" ,.-—")
    # Convert 3rd-person pronouns safely when framing a quick natural check-in
    if cleaned_topic and not re.search(r"\b(?:he|she|his|her|him|they|their|them|unse|unko|unka|unki)\b", cleaned_topic, re.I):
        topic_short = cleaned_topic[:140]
        return voice.localized(
            tone,
            f"{hi_en}! I'm PONDO, an AI assistant reaching out from our team regarding {topic_short}. When you get a moment, could you share your thoughts?",
            f"{hi_hing}! Main PONDO hoon, team ki taraf se ek AI assistant. {topic_short} ke baare mein baat karni thi — jab free hon toh bataiyega?",
            f"{hi_hi}! मैं पोंडो, टीम की ओर से एक एआई सहायक हूँ। {topic_short} के बारे में आपसे बात करनी थी — समय मिलने पर बताइएगा।",
        )
    return voice.localized(
        tone,
        f"{hi_en}! I'm PONDO, an AI assistant reaching out on behalf of our team. Would you have a minute to share what you're looking for right now?",
        f"{hi_hing}! Main PONDO hoon, team ki taraf se ek AI assistant. Kya hum do minute aapki requirement ke baare mein baat kar sakte hain?",
        f"{hi_hi}! मैं पोंडो, टीम की ओर से एक एआई सहायक हूँ। क्या आप बता सकते हैं कि अभी आप किस तरह का विकल्प देख रहे हैं?",
    )


def looks_like_whatsapp_command(message_text: str, *, has_pending: bool = False) -> bool:
    if has_pending:
        return True
    if not message_text:
        return False
    if _PHONE_RE.search(message_text):
        return True
    if _COMMAND_KEYWORDS_RE.search(message_text):
        return True
    return bool(_extract_contact_name(message_text) and _OUTBOUND_REQUEST.search(message_text))


def _normalize_phone(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    from connectors.whatsapp.phones import e164
    try:
        return e164(raw)
    except ValueError:
        return None


def _clean_digits(raw: Optional[str]) -> str:
    return "".join(c for c in str(raw or "") if c.isdigit())


def _parse_money_expr(text: str) -> Optional[int]:
    from connectors.whatsapp import deals

    return deals.extract_offer_amount(text, asking_price=10_000_000)


def _extract_labeled_price(text: str, labels: tuple[str, ...]) -> Optional[int]:
    from ai.price_parser import extract_labeled_price as _shared_extract

    return _shared_extract(text, labels)


def _format_money(amount: Optional[int], currency: str = "INR") -> str:
    if amount is None:
        return "—"
    if (currency or "INR").upper() == "INR":
        if amount >= 10_000_000:
            return f"₹{amount / 10_000_000:.2f} Cr"
        if amount >= 100_000:
            return f"₹{amount / 100_000:.2f} L"
        return f"₹{amount:,}"
    return f"{currency} {amount:,}"


def _fallback_parse_command(
    text: str, pending: Optional[dict[str, Any]] = None
) -> dict[str, Any]:
    from connectors.whatsapp import scheduler

    lower = text.lower()
    phone_match = _PHONE_RE.search(text)
    phone = _normalize_phone(phone_match.group(0)) if phone_match else None

    asking = _extract_labeled_price(text, ("asking", "ask", "list", "price", "quoted", "rate", "आस्किंग", "कीमत"))
    target = _extract_labeled_price(text, ("target", "goal", "aim", "टारगेट", "लक्ष्य"))
    floor = _extract_labeled_price(text, ("floor", "minimum", "min", "lowest", "bottom", "फ्लोर", "न्यूनतम", "सबसे कम"))
    parsed_sched = scheduler.parse_schedule_expression(text)

    if pending:
        # Guard against silently merging a DIFFERENT recipient's prices onto the previous phone!
        new_name_in_turn = _extract_contact_name(text)
        pending_name = str(pending.get("customer_name") or "").strip()
        if (
            new_name_in_turn
            and pending.get("customer_phone")
            and (not pending_name or new_name_in_turn.casefold() != pending_name.casefold())
            and not re.match(r"^(?:tell|ask)\s+(?:her|him|them)\b", text.strip(), re.I)
        ):
            return {"_conflict_new_recipient": new_name_in_turn, "action": "CONFLICT"}

        merged = dict(pending)
        candidates = merged.get("candidate_contacts") or []
        if candidates and not phone:
            low_t = text.strip().lower().strip(".! ")
            _ORD = {
                "first": 0, "the first one": 0, "first one": 0, "option one": 0, "one": 0, "पहला": 0, "1st": 0,
                "second": 1, "the second one": 1, "second one": 1, "option two": 1, "two": 1, "दूसरा": 1, "2nd": 1,
                "third": 2, "the third one": 2, "third one": 2, "option three": 2, "three": 2, "तीसरा": 2, "3rd": 2,
            }
            m_idx = re.fullmatch(r"(?:option\s+|#)?([1-9])(?:st|nd|rd|th)?[.! ]*", low_t, re.I)
            chosen = None
            if m_idx:
                idx = int(m_idx.group(1)) - 1
                if 0 <= idx < len(candidates):
                    chosen = candidates[idx]
            elif low_t in _ORD and _ORD[low_t] < len(candidates):
                chosen = candidates[_ORD[low_t]]
            else:
                cleaned_t = re.sub(r"\s+(?:please|pls|ji|जी)$", "", low_t).strip()
                exact = [c for c in candidates if str(c.get("name") or "").strip().lower() == cleaned_t]
                first_matches = [
                    c for c in candidates
                    if str(c.get("name") or "").strip().lower().split(" ")[0] == cleaned_t
                ]
                if len(exact) == 1:
                    chosen = exact[0]
                elif len(first_matches) == 1:
                    chosen = first_matches[0]
            if chosen:
                merged["customer_phone"] = chosen["phone"]
                merged["customer_name"] = chosen.get("name") or merged.get("customer_name")
                merged.pop("candidate_contacts", None)
                return merged
        if phone:
            merged["customer_phone"] = phone
            merged.pop("candidate_contacts", None)
            # Support "+919822001122 ask her budget" in one turn!
            rest = _PHONE_RE.sub(" ", text).strip(" ,:-")
            if rest and len(_extract_substantive_goal(rest)) >= 3 and not merged.get("task_goal") and not merged.get("message_to_send"):
                merged["action"] = "CUSTOM_TASK"
                merged["task_goal"] = rest
        if asking:
            merged["asking_price"] = asking
        if target:
            merged["target_price"] = target
        if floor:
            merged["floor_price"] = floor
        if parsed_sched and not merged.get("schedule_time_text"):
            merged["schedule_time_text"] = text.strip()
            merged["recurrence"] = parsed_sched["schedule_mode"]
            merged["interval_minutes"] = parsed_sched["interval_minutes"]
            merged["max_runs"] = parsed_sched["max_runs"]
        if not phone:
            has_explicit_negotiation = bool(
                re.search(r"\b(negotiate|bargain|close deal)\b|नेगोशिएट|डील", lower)
                or (re.search(r"\bdeal\b", lower) and not _CHECK_OVERVIEW_RE.search(lower))
            )
            has_deal_terms = bool(
                has_explicit_negotiation
                or asking
                or target
                or (floor and not _ACTION_FOLLOWUP_RE.search(text.strip()))
            )
            explicit_msg = re.fullmatch(r"(?:say(?:ing)?|send|message|text|bolo|bol\s+do|ki|बोलो)\s+(?:ki\s+|कि\s+)?(.+)", text.strip(), re.I)
            if has_deal_terms and merged.get("action") in ("CUSTOM_TASK", "SEND_WHATSAPP_MESSAGE", "NONE", None):
                merged["action"] = "NEGOTIATE_DEAL"
                m_t = re.search(
                    r"(?:negotiate|for|about|on|property)\s+(?!asking\b|target\b|floor\b|price\b|min\b|minimum\b|whatsapp\b|the\b|a\b|her\b|him\b|them\b)([A-Za-z0-9 #\-\/]{3,60}?)(?:\s*(?:,|—|-|\basking\b|\btarget\b|\bfloor\b|\bprice\b|\bat\b|\bon whatsapp\b|$))",
                    text,
                    re.IGNORECASE,
                )
                if m_t and not merged.get("deal_title"):
                    cand = m_t.group(1).strip()
                    if cand.lower() not in {"her", "him", "them", "deal", "it", "this"}:
                        merged["deal_title"] = cand
            elif explicit_msg and merged.get("action") in ("SEND_WHATSAPP_MESSAGE", "CUSTOM_TASK") and not merged.get("task_goal"):
                merged["action"] = "SEND_WHATSAPP_MESSAGE"
                merged["message_to_send"] = explicit_msg[1].strip()
            elif merged.get("action") in ("CUSTOM_TASK", "SEND_WHATSAPP_MESSAGE") and not merged.get("task_goal") and not merged.get("message_to_send"):
                if (
                    _ACTION_FOLLOWUP_RE.search(text.strip())
                    or re.match(r"^(?:unse|unko|usse|usko|puch\w*|pooch\w*|samjha\w*|baat\s+kar\w*)\b", lower)
                    or re.search(r"\b(?:ke\s+baare\s+mein|budget|visit|3\s*bhk|2\s*bhk|4\s*bhk|puch\w*|pooch\w*)\b", lower)
                ) and not re.match(r"^\s*tell\s+me\b", lower) and not _CHECK_OVERVIEW_RE.search(lower):
                    goal_val = re.sub(r"^(?:goal|task)\s*[:\-]\s*", "", text.strip(), flags=re.I).strip()
                    if goal_val and _clean_task_goal(goal_val):
                        merged["action"] = "CUSTOM_TASK"
                        merged["task_goal"] = goal_val
        if not merged.get("action") or merged.get("action") == "NONE":
            merged["action"] = "NEGOTIATE_DEAL"
        return merged

    contact_name = _extract_contact_name(text)

    if re.search(r"\b(show|list|view|check)\b", lower) and re.search(r"\b(schedules?|scheduled|reminders?|automations?)\b", lower) and not phone:
        action = "VIEW_SCHEDULES"
    elif re.match(r"^\s*(?:check|show|read|view|summarize)\s+(?:my\s+|the\s+)?(?:chat|chats|messages?|msgs?|inbox|deals?|leads?|[a-zA-Z]+'?s\s+(?:chat|messages?))\b", lower) and not phone:
        action = "CHECK_WHATSAPP"
    elif _CHECK_OVERVIEW_RE.search(lower) and not phone and not contact_name and not re.search(r"\b(negotiate|send|tell\s+(?:her|him|them|\+?\d)|msg|message\s+\+?\d|ask\s+(?:her|him|them)|schedule|remind|talk\s+to|chat\s+with|dm|bhej\w*|bolo|puch\w*|pooch\w*)\b", lower):
        action = "CHECK_WHATSAPP"
    elif re.search(r"\b(update|change|lower|raise|close)\b", lower) and re.search(r"\b(deal|target|floor|asking)\b", lower):
        action = "UPDATE_DEAL"
    elif re.search(r"\b(negotiate|deal|close deal|bargain|negotiat\w*)\b|नेगोशिएट|डील", lower):
        action = "NEGOTIATE_DEAL"
    elif (
        re.search(r"\b(task|ask\b|schedule|follow\s*up|remind\w*|coordinate|talk\s+to|chat\s+with|speak\s+(?:to|with)|connect\s+with|converse|reach\s+out|inform|notify|let\s+.{1,25}\s+know|baat\s+kar\w*|puch\w*|pooch\w*|samjha\w*|bata\s+do|ke\s+baare\s+mein|agent\s+(?:on\s+whatsapp\s+)?to\s+confirm)\b", lower)
        or re.search(r"बात\s*कर|पूछो|समझाओ", text)
        or (bool(phone or contact_name) and re.search(r"\babout\s+\S", lower) and not re.search(r"\b(?:saying|say|that)\b", lower))
    ) and (phone or contact_name or parsed_sched or re.search(r"\b(client|whatsapp|with|them|him|her|lead)\b", lower)):
        action = "CUSTOM_TASK"
    elif phone or contact_name or re.search(r"\b(send|tell|reply|msg|message|text|dm|wp|wa|ping|call|bhej\w*|bolo|bol\s+dena|bol\b)\b", lower) or re.search(r"भेज|बोलो|बोल\s+दो", text):
        action = "SEND_WHATSAPP_MESSAGE"
    else:
        action = "NONE"

    # Extract explicit English / Hinglish / Hindi message body
    msg_to_send = None
    m_msg = re.search(r"\b(?:saying|say)\s+[\"']?(.+?)[\"']?$", text, re.IGNORECASE)
    if not m_msg:
        m_msg = re.search(r"\bsend\s+([\"']?.+?[\"']?)\s+to\s+[A-Za-z\u0900-\u097f+]", text, re.IGNORECASE)
    if not m_msg:
        m_msg = re.search(r"(?:\bthat|\bki|\bbol\s+do(?:\s+ki)?|\bbol\s+dena(?:\s+ki)?|\bbolo(?:\s+ki)?|बोल\s+दो(?:\s+कि)?|बोलो(?:\s+कि)?|कि|:)\s+[\"']?(.+?)[\"']?$", text, re.IGNORECASE)
    if not m_msg and contact_name:
        m_tail = re.match(
            r"^\s*(?:msg|message|text|dm|ping)\s+" + re.escape(contact_name) + r"\s+(.+)$",
            text,
            re.IGNORECASE,
        )
        if m_tail and not re.match(r"^(?:about|regarding|for|asking|floor|target|to\s+ask|ke\s+baare)\b", m_tail.group(1).strip(), re.I):
            m_msg = m_tail
    if action == "SEND_WHATSAPP_MESSAGE" and m_msg:
        cand_msg = m_msg.group(1).strip()
        if cand_msg and not re.fullmatch(r"(?:mat\s+bhej\w*|nahi|no|nothing|please|pls)", cand_msg, re.I):
            msg_to_send = cand_msg

    # Best-effort deal title extraction
    deal_title = None
    m_title = re.search(
        r"(?:negotiate\s+([A-Za-z0-9 #\-\/]{2,40}?)\s+with\b|(?:for|about|on|property)\s+(?!asking\b|target\b|floor\b|price\b|whatsapp\b|the\b|a\b)([A-Za-z0-9 #\-\/]{3,60}?)(?:\s*(?:,|—|-|\basking\b|\btarget\b|\bfloor\b|\bprice\b|\bat\b|\bon whatsapp\b|$)))",
        text,
        re.IGNORECASE,
    )
    if m_title:
        candidate = (m_title.group(1) or m_title.group(2) or "").strip()
        if candidate and not candidate.lower().startswith(("whatsapp", "the ", "a ")) and (not contact_name or candidate.lower() != contact_name.lower()):
            deal_title = candidate

    return {
        "action": action,
        "customer_phone": phone,
        "customer_name": contact_name,
        "deal_title": deal_title,
        "task_goal": _clean_task_goal(text, contact_name) if action == "CUSTOM_TASK" else None,
        "schedule_time_text": text.strip() if parsed_sched else None,
        "recurrence": parsed_sched["schedule_mode"] if parsed_sched else None,
        "interval_minutes": parsed_sched["interval_minutes"] if parsed_sched else None,
        "max_runs": parsed_sched["max_runs"] if parsed_sched else None,
        "asking_price": asking,
        "target_price": target,
        "floor_price": floor,
        "terms": None,
        "message_to_send": msg_to_send,
        "use_template": False,
        "clarification_question": None,
    }


def _find_negotiation_agent(db: Session, workspace_id: str, conn: Optional[WhatsAppConnection]) -> Optional[Agent]:
    agents = (
        db.query(Agent)
        .filter_by(workspace_id=workspace_id, status="active")
        .order_by(Agent.updated_at.desc())
        .all()
    )
    for ag in agents:
        if "negotiation" in (ag.capabilities or []):
            return ag
    if conn and conn.agent_id:
        ag = db.get(Agent, conn.agent_id)
        if ag and ag.status == "active":
            return ag
    return None


def _match_score(label: str, needle: str) -> int:
    lbl = " ".join((label or "").strip().lower().split())
    q = " ".join((needle or "").strip().lower().split())
    if not lbl or not q:
        return 99
    if lbl == q:
        return 0
    tokens = lbl.split()
    q_tokens = q.split()
    if all(qt in tokens for qt in q_tokens):
        return 1
    if lbl.startswith(q):
        return 2
    if any(t.startswith(q) for t in tokens) and len(q) >= 3:
        return 3
    return 99


def search_workspace_contacts(
    db: Session,
    workspace_id: str,
    conn: Optional[WhatsAppConnection],
    *,
    query: str = "",
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Search workspace-scoped contacts across WhatsApp inbox, deals, leads, and linked WhatsApp bridge."""
    from application.lead_service import lead_service
    from connectors.whatsapp import bridge
    from core.types import TenantId

    needle = " ".join((query or "").strip().split())
    by_phone: dict[str, dict[str, Any]] = {}

    def _add(raw_phone: Optional[str], raw_name: Optional[str], source: str, extra_labels: tuple[str, ...] = ()) -> None:
        norm = _normalize_phone(raw_phone)
        if not norm:
            return
        labels = [str(x).strip() for x in (raw_name, *extra_labels) if str(x or "").strip()]
        best_score = 0 if not needle else min((_match_score(lbl, needle) for lbl in labels), default=99)
        if needle and best_score >= 99:
            q_digits = _clean_digits(needle)
            if len(q_digits) >= 4 and q_digits in _clean_digits(norm):
                best_score = 2
            else:
                return
        display = labels[0] if labels else norm
        prev = by_phone.get(norm)
        if prev is None or best_score < prev["score"] or (best_score == prev["score"] and not prev["name"] and labels):
            by_phone[norm] = {
                "phone": norm,
                "name": display,
                "source": source,
                "score": best_score,
            }

    # 1. WhatsAppCustomer records in this workspace (name + profile_name)
    for c in db.query(WhatsAppCustomer).filter_by(workspace_id=workspace_id).all():
        _add("+" + str(c.phone).lstrip("+"), c.name or c.profile_name, "whatsapp_inbox", (c.profile_name or "", c.name or ""))

    # 2. WhatsAppDeal contacts in this workspace
    for d in db.query(WhatsAppDeal).filter_by(workspace_id=workspace_id).all():
        if d.customer_phone and d.customer_name:
            _add("+" + str(d.customer_phone).lstrip("+"), d.customer_name, "deal")

    # 3. Linked personal WhatsApp contact book (synced by Baileys bridge)
    if conn and conn.status == "connected" and bridge.is_bridge_connection(conn):
        for bc in bridge.list_contacts(workspace_id, query=needle, limit=limit):
            b_name = bc.get("name") or bc.get("verifiedName") or bc.get("notify") or ""
            _add(
                bc.get("phone") or ("+" + str(bc.get("digits") or "").lstrip("+")),
                b_name,
                "whatsapp_contacts",
                (str(bc.get("name") or ""), str(bc.get("verifiedName") or ""), str(bc.get("notify") or "")),
            )

    # 4. Workspace-scoped CRM Leads (never cross-tenant)
    try:
        for lead in lead_service.list_leads(TenantId(workspace_id)):
            if lead.phone and lead.customer_name and lead.customer_name.strip().lower() != "anonymous lead":
                _add(lead.phone, lead.customer_name, "crm_lead")
    except Exception:
        pass

    results = sorted(by_phone.values(), key=lambda x: (x["score"], (x["name"] or x["phone"]).lower()))
    return [{"phone": r["phone"], "name": r["name"], "source": r["source"]} for r in results[:limit]]


_DEV_CONSONANTS = {
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "ng",
    "च": "c", "छ": "ch", "ज": "j", "झ": "jh", "ञ": "ny",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "f", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "व": "v", "श": "s",
    "ष": "s", "स": "s", "ह": "h", "ळ": "l", "क़": "k", "ख़": "kh", "ग़": "g", "ज़": "z", "फ़": "f", "ड़": "d", "ढ़": "dh",
}
_DEV_VOWELS = {"अ": "a", "आ": "a", "इ": "i", "ई": "i", "उ": "u", "ऊ": "u", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au", "ऋ": "ri"}
_DEV_MATRAS = {"ा": "a", "ि": "i", "ी": "i", "ु": "u", "ू": "u", "े": "e", "ै": "ai", "ो": "o", "ौ": "au", "ृ": "ri", "ं": "n", "ँ": "n"}


def _transliterate_devanagari(text: str) -> str:
    if not any("\u0900" <= ch <= "\u097f" for ch in (text or "")):
        return text or ""
    out: list[str] = []
    i = 0
    chars = list(text)
    while i < len(chars):
        ch = chars[i]
        if ch in _DEV_CONSONANTS:
            out.append(_DEV_CONSONANTS[ch])
            nxt = chars[i + 1] if i + 1 < len(chars) else ""
            if nxt == "्":
                i += 2
                continue
            if nxt in _DEV_MATRAS:
                out.append(_DEV_MATRAS[nxt])
                i += 2
                continue
            if i + 1 < len(chars) and (chars[i + 1] in _DEV_CONSONANTS or chars[i + 1] in _DEV_VOWELS):
                out.append("a")
            i += 1
        elif ch in _DEV_VOWELS:
            out.append(_DEV_VOWELS[ch])
            i += 1
        elif ch in _DEV_MATRAS:
            out.append(_DEV_MATRAS[ch])
            i += 1
        elif ch in ("्", "़", "ः"):
            i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _phonetic_norm(value: str) -> str:
    """Normalize Indian/English/Devanagari name spellings so 'sanu', 'saanu', 'दीपक'/'Deepak' align."""
    latin = _transliterate_devanagari(value or "")
    s = re.sub(r"[^a-z]", "", latin.lower())
    for old, new in (
        ("sh", "s"), ("ph", "f"), ("bh", "b"), ("dh", "d"), ("th", "t"),
        ("kh", "k"), ("gh", "g"), ("jh", "j"), ("ch", "c"), ("v", "w"),
        ("aa", "a"), ("ee", "i"), ("ii", "i"), ("oo", "u"), ("uu", "u"),
    ):
        s = s.replace(old, new)
    return re.sub(r"(.)\1+", r"\1", s)


def _fuzzy_name_score(label: str, needle: str) -> float:
    from difflib import SequenceMatcher

    lbl = " ".join((label or "").strip().lower().split())
    q = " ".join((needle or "").strip().lower().split())
    if not lbl or not q:
        return 0.0
    if len(q) < 3:
        tokens = lbl.split()
        return 1.0 if (lbl == q or q in tokens) else 0.0
    p_q = _phonetic_norm(q)
    best = 0.0
    candidates = [lbl] + [t for t in lbl.split() if len(t) >= 2]
    for tok in candidates:
        p_t = _phonetic_norm(tok)
        raw_ratio = SequenceMatcher(None, _transliterate_devanagari(q), _transliterate_devanagari(tok)).ratio()
        ph_ratio = SequenceMatcher(None, p_q, p_t).ratio() if p_q and p_t else 0.0
        len_ratio = (min(len(p_q), len(p_t)) / max(len(p_q), len(p_t))) if (p_q and p_t) else 0.0
        if p_q and p_t and p_q == p_t:
            best = max(best, 0.96)
        elif p_q and p_t and len(p_q) >= 3 and len_ratio >= 0.72 and p_t.startswith(p_q[:3]):
            best = max(best, min(0.88, max(raw_ratio, ph_ratio) + 0.05))
        else:
            best = max(best, raw_ratio, ph_ratio)
    return best


def _find_similar_contacts(
    db: Session,
    workspace_id: str,
    conn: Optional[WhatsAppConnection],
    *,
    query: str,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Return close fuzzy/phonetic 'Did you mean...?' contact suggestions (NEVER auto-sent)."""
    needle = " ".join((query or "").strip().split())
    if len(needle) < 2:
        return []
    all_contacts = search_workspace_contacts(db, workspace_id, conn, query="", limit=300)
    scored: list[tuple[float, dict[str, Any]]] = []
    for c in all_contacts:
        sim = _fuzzy_name_score(c.get("name") or "", needle)
        first_match = bool(c.get("name") and _phonetic_norm(c["name"])[:1] == _phonetic_norm(needle)[:1])
        if sim >= 0.78 or (len(needle) >= 4 and first_match and sim >= 0.70):
            scored.append((sim, c))
    scored.sort(key=lambda pair: (-pair[0], (pair[1].get("name") or "").lower()))
    return [c for _, c in scored[:limit]]


def _resolve_customer_matches(
    db: Session,
    workspace_id: str,
    conn: Optional[WhatsAppConnection],
    *,
    phone: Optional[str],
    name: Optional[str],
) -> tuple[Optional[str], Optional[str], list[dict[str, Any]], bool]:
    """Return (resolved_phone, resolved_name, suggestions, is_fuzzy_suggestion)."""
    norm = _normalize_phone(phone)
    if norm:
        cust = (
            db.query(WhatsAppCustomer)
            .filter_by(workspace_id=workspace_id, phone=_clean_digits(norm))
            .first()
        )
        return norm, (name or (cust.name or cust.profile_name if cust else None)), [], False

    if name and name.strip():
        matches = search_workspace_contacts(db, workspace_id, conn, query=name.strip(), limit=10)
        if not matches:
            similar = _find_similar_contacts(db, workspace_id, conn, query=name.strip(), limit=5)
            return None, name.strip(), similar, bool(similar)
        # Prefer exact full-name match when multiple share a first name (e.g., "Deepak" vs "Deepak Verma")
        exact = [m for m in matches if m["name"].strip().lower() == name.strip().lower()]
        if len(exact) == 1:
            return exact[0]["phone"], exact[0]["name"], [], False
        if len(matches) == 1:
            return matches[0]["phone"], matches[0]["name"], [], False
        return None, name.strip(), matches[:5], False
    return None, name, [], False


def _resolve_customer_by_name_or_phone(
    db: Session,
    workspace_id: str,
    *,
    phone: Optional[str],
    name: Optional[str],
    conn: Optional[WhatsAppConnection] = None,
) -> tuple[Optional[str], Optional[str]]:
    resolved_phone, resolved_name, _, _ = _resolve_customer_matches(
        db, workspace_id, conn, phone=phone, name=name
    )
    return resolved_phone, resolved_name


def execute_whatsapp_command(
    *,
    workspace_id: str,
    message_text: str,
    history: list[dict[str, Any]],
    ctx_data: dict[str, Any],
    actor_role: Optional[str] = None,
    actor_user_id: Optional[str] = None,
) -> Optional[AgentResponse]:
    """Run an owner-directed WhatsApp check, custom follow-up task, direct message, or autonomous deal negotiation."""
    from core.kill_switch import (
        activate_kill_switch,
        deactivate_kill_switch,
        is_kill_switch_active,
        looks_like_kill_switch_command,
    )

    def awaiting_review(review_id):
        ctx_data.pop("pending_wa_order", None)
        return AgentResponse(message="No message sent. Open WhatsApp Inbox → Review messages to check the number and approve or reject the proposed text.",
            actions_taken=["proposed_whatsapp_followup"], metadata={"whatsapp_action": "REVIEW", "review_id": review_id})

    # Strip quoted text, unquoted message body UP TO any trailing clause pivot (", but do not..."), and owner boundary clauses.
    text = " ".join((message_text or "").casefold().replace("’", "'").split())
    command_outside_quotes = re.sub(r"""(?:"[^"]*"|'[^']*'|“[^”]*”)""", " ", text)
    # Remove only the message payload after saying/that/ki/bolo up to a trailing owner-override pivot (", but ...", ", just kidding", "; don't ...")
    command_outside_quotes = re.sub(
        r"(\b(?:saying|say|that|ki|bol\s+do(?:\s+ki)?|bol\s+dena(?:\s+ki)?|bolo(?:\s+ki)?|asking\s+if|telling\s+(?:him|her|them))\s+|(?::|कि\s+|बोलो(?:\s+कि)?\s+))"
        r".*?(?=(?:(?:[,;—–]|\s-\s)\s*(?:but|and\s+(?:actually|don'?t|do\s+not|never|wait|cancel)|actually|never\s*mind|nevermind|on\s+second\s+thought|"
        r"just\s+kidding|jk\b|scratch\s+that|forget\s+(?:it|that)|disregard|drop\s+(?:it|that)|cancel|hold\s+off|"
        r"no\s+sending|no\s+outreach|draft\s+only|only\s+(?:if|after|draft)|wait\s+for)|;\s*|$))",
        r"\1 ",
        command_outside_quotes,
    )
    # Also strip private owner boundary rules ("don't tell him my floor price", "don't negotiate below 90 lakh")
    command_outside_quotes = re.sub(
        r"\b(?:don'?t|do not|never)\s+(?:tell|reveal|mention|disclose|share|negotiat\w*\s+below|go\s+below)\b[^.;]*?(?:floor|minimum|min\b|lowest|limit|discount|lakh|cr|crore|लाख|करोड़|फ्लोर|न्यूनतम)[^.;]*",
        " ",
        command_outside_quotes,
    )
    # Strip direct-to-recipient negation directives ONLY if there is no trailing owner cancellation pivot (", but do not...", ", just kidding")
    if not re.search(
        r",\s*(?:but|actually|never\s*mind|nevermind|on\s+second\s+thought|just\s+kidding|jk\b|scratch\s+that|disregard|hold\s+off|only\s+if|wait\s+for|cancel)\b",
        text,
    ) and re.search(
        r"\b(?:tell|ask|message|msg|text)\s+(?!me\b)[a-z\u0900-\u097f+]+\s+(?:to\s+)?(?:don'?t|do not|never|drop|hold\s+off|cancel|forget|wait)\b",
        text,
    ):
        command_outside_quotes = re.sub(
            r"\b(?:tell|ask|message|msg|text)\s+[a-z\u0900-\u097f+]+\s+(?:to\s+)?(?:don'?t|do not|never|drop|hold\s+off|cancel|forget|wait)\b[^.;]*",
            " ",
            command_outside_quotes,
        )
    if command_outside_quotes and re.search(
        r"\b(?:do not|don'?t|never|must not|should not|shouldn'?t|please stop|avoid|cancel)\s+"
        r"(?:[a-z]+\s+){0,3}(?:send\w*|msg\w*|dm\w*|whatsapp|messag\w*|text\w*|contact\w*|follow[ -]?up|reach out|ping\w*|schedul\w*|talk\s+to|chat\s+with|speak\s+(?:to|with)|tell|ask|call\w*|remind\w*|negotiat\w*)\b|"
        r"\b(?:no sending|no outreach|draft only|only draft|mat (?:bhej\w*|kar\w*|bol\w*|puch\w*|pooch\w*|baat)|nahi bhej\w*)\b|मत भेज|मत बोल|मत पूछ|"
        r"\b(?:do not|don'?t|never)(?: actually| really| yet)?(?: do (?:it|that|this)| proceed| go ahead| press send)?[.!?, ]*$|"
        r"\b(?:wait for (?:my )?(?:approval|confirmation)|(?:only )?(?:if|after|once|until) "
        r"(?:i (?:approve|confirm)|(?:my )?(?:approval|confirmation)))\b|"
        r"\b(?:on second thought|never mind|nevermind|hold off|cancel (?:it|that|this)|"
        r"just kidding|jk|scratch that|forget (?:it|that)|disregard(?: that| this)?|drop (?:it|that))\b",
        command_outside_quotes,
    ):
        ctx_data.pop("pending_wa_order", None)
        return AgentResponse(message="No message sent or scheduled. I cleared the draft.",
            actions_taken=["cancelled_whatsapp_draft"], metadata={"whatsapp_action": "CANCELLED"})
    if re.search(r"(?<!\d)\+?\d{7,}\.\d+", text):
        return AgentResponse(message="Please enter the full international phone number without decimals.",
            actions_taken=["invalid_phone"], metadata={"whatsapp_action": "INVALID_PHONE"})

    ks_cmd = looks_like_kill_switch_command(message_text)
    from auth.permissions import has_permission
    if not actor_role or not has_permission(actor_role, "connectors:configure"):
        if ks_cmd or ctx_data.get("pending_wa_order") or looks_like_whatsapp_command(message_text):
            return AgentResponse(message="Only a workspace owner or admin can run WhatsApp commands. Nothing sent.",
                actions_taken=["permission_denied"], metadata={"whatsapp_action": "PERMISSION_DENIED"})
        return None
    if ks_cmd == "activate":
        res = activate_kill_switch(None, workspace_id, reason="Triggered via PONDO Chat order")
        ctx_data.pop("pending_wa_order", None)
        return AgentResponse(
            message=(
                "**Emergency AI Kill Switch ACTIVATED.**\n\n"
                f"Every AI agent and task in your workspace has been halted immediately:\n"
                f"- **Agents paused:** {res['agents_killed']}\n"
                f"- **Scheduled tasks / self-reminders cancelled:** {res['tasks_killed']}\n"
                f"- **Active deals paused:** {res['deals_paused']}\n"
                f"- **WhatsApp conversations paused:** {res['conversations_paused']}\n\n"
                "No autonomous AI replies, negotiations, or scheduled follow-ups will fire until you release the Kill Switch."
            ),
            actions_taken=["ai_kill_switch_activated"],
            suggestions=["Deactivate kill switch", "Check my WhatsApp customer reports & deals"],
            metadata={"whatsapp_action": "KILL_SWITCH_ACTIVATED", "kill_switch": res},
        )
    if ks_cmd == "deactivate":
        res = deactivate_kill_switch(None, workspace_id)
        return AgentResponse(
            message=(
                "**AI Kill Switch Deactivated.** WhatsApp automation flag has been re-enabled so new tasks you give me can run cleanly. "
                "Previously halted deals and cancelled schedules stay safely stopped unless you re-schedule or resume them manually."
            ),
            actions_taken=["ai_kill_switch_deactivated"],
            metadata={"whatsapp_action": "KILL_SWITCH_DEACTIVATED", "kill_switch": res},
        )

    pending = ctx_data.get("pending_wa_order")
    if re.fullmatch(r"\s*(?:cancel|stop\s+that\s+draft|cancel\s+draft|stop\s+draft)\s*[.! ]*", message_text or "", re.I):
        had_pending = bool(ctx_data.pop("pending_wa_order", None))
        return AgentResponse(
            message=("Draft cancelled — nothing sent." if had_pending else "Nothing pending — nothing sent."),
            actions_taken=["cancelled_pending_wa_order"],
            metadata={"whatsapp_action": "CANCELLED"},
        )
    if pending and re.match(r"^\s*(cancel|stop|never\s*mind|leave\s*it|chhod\s*do|band\s*karo|ruko)\b", message_text or "", re.IGNORECASE):
        ctx_data.pop("pending_wa_order", None)
        return AgentResponse(
            message="Bilkul, koi problem nahi — maine yeh task draft cancel kar diya hai. Jab bhi koi naya task ya deal start karni ho, bas bata dijiyega!",
            actions_taken=["cancelled_pending_wa_order"],
            metadata={"whatsapp_action": "CANCELLED"},
        )

    from agents.chat_activity import asks_status
    if asks_status(message_text):
        return AgentResponse(message="No message was sent by this check. Open the original chat to verify its status.", metadata={"send_status": "unverified"})

    if _DRAFT_REQUEST.search(text) and (pending or looks_like_whatsapp_command(message_text)):
        body = _fallback_parse_command(message_text).get("message_to_send")
        return AgentResponse(message=("Draft only. Nothing sent.\n\n> " + body if body else
                              "Nothing sent. What would you like the draft to say?"),
                             metadata={"whatsapp_action": "DRAFT"})
    if pending and _PHONE_RE.search(text):
        phone_only = bool(re.fullmatch(
            r"(?:(?:to|on|number|phone|send to|use|his number is|her number is|their number is|the number is|[a-z]+'s number is)[: ]+)?"
            r"\+?\d[\d -]{8,15}\d[.!]?",
            text,
        ))
        phone_plus_goal = bool(re.match(r"^\+?\d[\d -]{8,15}\d\s+[a-z\u0900-\u097f]", text))
        if (not phone_only and not phone_plus_goal) or (pending.get("customer_phone") and not phone_plus_goal):
            return AgentResponse(message="No message sent. Please give just the missing number, or cancel the draft before changing recipients.",
                                 metadata={"whatsapp_action": "DRAFT", "pending": True})
    readonly_peek = False
    if pending:
        details = _fallback_parse_command(message_text, pending=pending)
        if details.get("_conflict_new_recipient"):
            return AgentResponse(
                message=(
                    f"There’s already an unfinished WhatsApp draft for **{pending.get('customer_name') or pending.get('customer_phone')}**. "
                    f"Say **\"cancel\"** first before starting a new request for **{details['_conflict_new_recipient']}** (nothing sent)."
                ),
                metadata={"whatsapp_action": "DRAFT", "pending": True},
            )
        if pending.get("action") == "SEND_WHATSAPP_MESSAGE" and not pending.get("message_to_send") and not _PHONE_RE.search(text):
            # A missing body must be filled deliberately, even if the new turn mentions
            # a budget, a visit or a time that the task parser could act on.
            if not pending.get("candidate_contacts") and not re.match(
                    r"^(?:say(?:ing)?|send|message|text|bolo|bhejo|भेजो|बोलो)\s+\S", text):
                return AgentResponse(message="Nothing sent. Reply with “say” followed by the exact message, or cancel the draft.",
                                     metadata={"whatsapp_action": "DRAFT", "pending": True})
        continuation = bool(re.fullmatch(r"(?:(?:yes|ok|okay|sure|haan|ji)[, ]+)*(?:go ahead(?: now)?|proceed|resume|continue)[.! ]*", text))
        if details == pending and not continuation:
            fresh = _fallback_parse_command(message_text)
            if fresh.get("action") in ("CHECK_WHATSAPP", "VIEW_SCHEDULES"):
                details = fresh
                readonly_peek = True
            elif not looks_like_whatsapp_command(message_text):
                return None
            else:
                return AgentResponse(
                    message="There’s an unfinished WhatsApp request. Please provide the missing details or cancel the draft before starting another.",
                    metadata={"whatsapp_action": "DRAFT", "pending": True},
                )

    if not looks_like_whatsapp_command(message_text, has_pending=bool(pending)):
        return None

    if is_kill_switch_active(None, workspace_id):
        ctx_data.pop("pending_wa_order", None)
        return AgentResponse(
            message=(
                "The **AI Kill Switch is currently ON**, so every AI agent and WhatsApp task in this workspace is halted. "
                "Click **Resume AI** in the top bar (or tell me *\"deactivate kill switch\"*) before assigning new WhatsApp or negotiation tasks."
            ),
            actions_taken=["blocked_by_kill_switch"],
            suggestions=["Deactivate kill switch"],
            metadata={"whatsapp_action": "KILL_SWITCH_ACTIVE", "kill_switch_active": True},
        )

    from connectors.whatsapp import bridge, deals, inbox, reports, reviews, scheduler, service as whatsapp_service

    db = open_session()
    if db is None:
        return None

    try:
        conn = whatsapp_service.get_connection(db, workspace_id)
        live_override = whatsapp_service._reconcile_live_bridge_status(db, conn, workspace_id)
        is_connected = bool(conn and conn.status == "connected" and live_override != "reconnecting")
        wa_summary = {
            "connected": is_connected,
            "reconnecting": live_override == "reconnecting",
            "transport": "wa_web_bridge" if bridge.is_bridge_connection(conn) else "meta_cloud",
            "connected_number": conn.display_phone_number if conn else None,
        }
        all_deals = deals.list_deals(db, workspace_id)
        convs_data = inbox.list_conversations(db, workspace_id, limit=10).get("conversations", [])

        # H3: Strip confidential floor_price & mask phone numbers before sending workspace summaries to external Gemini API.
        safe_deals_for_llm = [
            {k: v for k, v in d.items() if k not in ("floor_price", "customer_phone")}
            for d in all_deals[:10]
        ]
        safe_convs_for_llm = [
            {k: v for k, v in c.items() if k not in ("customer_phone", "phone")}
            for c in convs_data[:10]
        ]

        plan: dict[str, Any] = {}
        if pending:
            plan = details
        elif gemini_provider.is_configured():
            try:
                plan = gemini_provider.plan_owner_command(
                    owner_message=message_text,
                    history=history,
                    wa_status=wa_summary,
                    deals_summary=safe_deals_for_llm,
                    conversations_summary=safe_convs_for_llm,
                    pending_order=pending,
                    older_summary=str(ctx_data.get("older_history_summary") or ""),
                )
            except Exception as exc:
                logger.warning("Gemini plan_owner_command failed, falling back to rules: %s", type(exc).__name__)

        if not plan or not plan.get("action"):
            plan = _fallback_parse_command(message_text, pending=pending)

        from agents.chat_activity import is_workspace_overview_query
        if (
            not pending
            and str(plan.get("action") or "").upper() in ("NONE", "")
            and is_workspace_overview_query(message_text)
        ):
            plan = {**plan, "action": "CHECK_WHATSAPP"}

        # The planner can classify intent but a phone number from its prompt,
        # workspace inbox or training data is never authority to contact someone.
        if str(plan.get("action")).upper() in {"SEND_WHATSAPP_MESSAGE", "CUSTOM_TASK", "NEGOTIATE_DEAL", "UPDATE_DEAL"}:
            if not pending and not _OUTBOUND_REQUEST.search(text):
                return AgentResponse(
                    message="I haven't sent anything. Please give an explicit instruction with the recipient and the message or task.",
                    metadata={"whatsapp_action": "NO_SEND"})
            source = _fallback_parse_command(message_text, pending=pending)
            matches = _PHONE_RE.findall(message_text)
            if len(matches) > 1 or (matches and not _normalize_phone(matches[0])):
                return AgentResponse(message="Please specify one valid international phone number.",
                                     metadata={"whatsapp_action": "INVALID_PHONE"})
            plan["customer_phone"] = source.get("customer_phone")
            name = str(plan.get("customer_name") or "").strip()
            if not pending and (not name or not re.search(r"(?<!\w)" + re.escape(name) + r"(?!\w)", message_text, re.I)):
                plan["customer_name"] = source.get("customer_name")
            if (
                not pending
                and str(plan["action"]).upper() == "SEND_WHATSAPP_MESSAGE"
                and source.get("action") == "CUSTOM_TASK"
                and not source.get("message_to_send")
            ):
                plan["action"] = "CUSTOM_TASK"
                plan["task_goal"] = source.get("task_goal")
            if (
                not pending
                and source.get("action") == "NEGOTIATE_DEAL"
                and str(plan["action"]).upper() in ("CUSTOM_TASK", "SEND_WHATSAPP_MESSAGE")
            ):
                # Never let the LLM downgrade an explicit negotiation/floor-price command into a casual message/task.
                plan["action"] = "NEGOTIATE_DEAL"
            if str(plan["action"]).upper() == "SEND_WHATSAPP_MESSAGE":
                plan["message_to_send"] = source.get("message_to_send")
            elif str(plan["action"]).upper() == "NEGOTIATE_DEAL" and not pending:
                # Financial deal boundaries must come deterministically from the owner's literal message, never LLM guesses.
                plan["asking_price"] = source.get("asking_price")
                plan["target_price"] = source.get("target_price")
                plan["floor_price"] = source.get("floor_price")
                plan["message_to_send"] = source.get("message_to_send")
            elif str(plan["action"]).upper() == "CUSTOM_TASK":
                # Gemini may never invent message_to_send or task_goal when the owner's raw text gave none.
                plan["message_to_send"] = source.get("message_to_send")
                if not pending and not _clean_task_goal(message_text, plan.get("customer_name")):
                    plan["task_goal"] = None
                elif plan.get("task_goal") and not _clean_task_goal(str(plan.get("task_goal")), plan.get("customer_name")):
                    plan["task_goal"] = None

        # Deterministic supplement: if owner mentioned a schedule or recurrence phrase, ensure it's captured
        parsed_sched = scheduler.parse_schedule_expression(
            str(plan.get("schedule_time_text") or message_text)
        )
        if parsed_sched and not plan.get("schedule_time_text"):
            if re.search(
                r"\b(at\s+\d|a\.?\s*m\.?|p\.?\s*m\.?|baje|tomorrow|kal|daily|every\s+\d|again\s*,?\s*again|again\s+and\s+again|in\s+\d+\s*(?:min|hour)|after\s+\d+|\d+\s*(?:ghante|ghanta|min(?:ute)?s?)\s*(?:baad|mein))\b|"
                r"(?:बजे|कल|रोज़|रोज|\d+\s*(?:घंटे|मिनट)\s*बाद)",
                message_text,
                re.IGNORECASE,
            ):
                plan["schedule_time_text"] = message_text.strip()
                plan.setdefault("recurrence", parsed_sched["schedule_mode"])
                plan.setdefault("interval_minutes", parsed_sched["interval_minutes"])
                plan.setdefault("max_runs", parsed_sched["max_runs"])

        action = str(plan.get("action") or "NONE").upper()
        if action == "NONE":
            return None

        # -----------------------------------------------------------------
        # ACTION 0: VIEW_SCHEDULES (inspect active & recurring automations)
        # -----------------------------------------------------------------
        if action == "VIEW_SCHEDULES":
            scheds = scheduler.list_scheduled_tasks(db, workspace_id, limit=15)
            if not scheds:
                return AgentResponse(
                    message="You don't have any scheduled WhatsApp tasks or reminders yet. Tell me something like *\"Negotiate with +919822001122 at 11 a.m. asking 1 Cr floor 90L\"* or *\"Follow up daily with Vikrant\"* and I'll handle it!",
                    actions_taken=["viewed_automations"],
                    metadata={"whatsapp_action": "VIEW_SCHEDULES", "count": 0},
                )
            lines = [f"**Scheduled Tasks & Self-Reminders ({len(scheds)}):**"]
            for s in scheds[:8]:
                lines.append(
                    f"- **{s['title']}** -> `{s['customer_phone']}` · mode `{s['schedule_mode']}` · status `{s['status']}` · runs `{s['run_count']}/{s['max_runs'] or '∞'}` · next `{s['next_run_at']}`"
                )
            if not readonly_peek:
                ctx_data.pop("pending_wa_order", None)
            return AgentResponse(
                message="\n".join(lines),
                actions_taken=["viewed_automations"],
                metadata={"whatsapp_action": "VIEW_SCHEDULES", "count": len(scheds)},
            )

        # -----------------------------------------------------------------
        # ACTION 1: CHECK_WHATSAPP (inspect connected number, hot leads, pending approvals, chats, deals, reports, schedules)
        # -----------------------------------------------------------------
        if action == "CHECK_WHATSAPP":
            from sqlalchemy import select as _select
            from db.whatsapp import FollowUp as _FollowUp

            lines: list[str] = []
            if is_connected and conn:
                transport_label = (
                    "Personal WhatsApp (Linked Device)"
                    if bridge.is_bridge_connection(conn)
                    else "Official Meta Cloud API"
                )
                lines.append(
                    f"**Connected WhatsApp:** `{conn.display_phone_number or conn.phone_number_id}` ({transport_label})"
                )
            elif live_override == "reconnecting":
                lines.append(
                    "**WhatsApp Status:** Reconnecting right now — please wait a few seconds and check again."
                )
            else:
                lines.append(
                    "**WhatsApp Status:** Not connected yet. Open **Connectors -> WhatsApp** to link your number."
                )

            pending_reviews = list(
                db.scalars(
                    _select(_FollowUp)
                    .filter_by(workspace_id=workspace_id, state="pending")
                    .order_by(_FollowUp.created_at.desc())
                    .limit(10)
                )
            )
            if pending_reviews:
                lines.append(f"\n**Pending Approvals ({len(pending_reviews)} awaiting review):**")
                for pr in pending_reviews[:5]:
                    snippet = (pr.body or "").replace("\n", " ")[:90]
                    lines.append(f"- `{pr.phone}`: \"{snippet}\" — review in **WhatsApp Inbox -> Review messages**")

            convs_all = inbox.list_conversations(db, workspace_id, limit=25).get("conversations", [])
            cust_reports = reports.list_customer_reports(db, workspace_id, limit=25)
            priority_rank = {"hot": 0, "warm": 1, "neutral": 2, "cold": 3}
            cust_reports.sort(key=lambda r: priority_rank.get(str(r.get("interest_level") or "").lower(), 4))
            hot_reports = [r for r in cust_reports if str(r.get("interest_level") or "").lower() == "hot"]
            warm_reports = [r for r in cust_reports if str(r.get("interest_level") or "").lower() == "warm"]

            if hot_reports or warm_reports:
                lines.append(
                    f"\n**Priority Leads ({len(hot_reports)} hot · {len(warm_reports)} warm):**"
                )
                for rep in (hot_reports + warm_reports)[:6]:
                    last_reply = (rep.get("last_customer_reply") or rep.get("last_message_preview") or "").replace("\n", " ")[:95]
                    phone_disp = f"+{str(rep.get('customer_phone') or '').lstrip('+')}" if rep.get("customer_phone") else ""
                    lines.append(
                        f"- **{rep['customer_name']}** ({phone_disp}) · `{str(rep['interest_level']).upper()}` · `{rep.get('sentiment')}`: "
                        f"{rep.get('detected_intent') or 'General inquiry'}"
                        + (f" — *Last:* \"{last_reply}\"" if last_reply else "")
                        + (f" — *Next:* {rep.get('next_recommended_action')}" if rep.get("next_recommended_action") else "")
                    )
            else:
                lines.append("\n**Priority Leads:** No hot or warm leads identified yet from your WhatsApp messages.")

            if all_deals:
                lines.append(f"\n**Active Deals ({len(all_deals)}):**")
                for d in all_deals[:6]:
                    offer_str = _format_money(d.get("current_offer"), d.get("currency", "INR"))
                    counter_str = _format_money(d.get("counter_offer"), d.get("currency", "INR"))
                    lines.append(
                        f"- **{d['title']}** ({d.get('customer_name') or d['customer_phone']}): "
                        f"status `{d['status']}` · buyer offer {offer_str} · AI counter {counter_str}"
                    )
            else:
                lines.append("\n**Deals:** No active WhatsApp deals yet.")

            if cust_reports:
                lines.append(f"\n**Customer Intelligence Reports ({len(cust_reports)}):**")
                for rep in cust_reports[:6]:
                    comm = rep.get("communication_profile") or {}
                    phone_disp = f"+{str(rep.get('customer_phone') or '').lstrip('+')}" if rep.get("customer_phone") else ""
                    status_tag = rep.get("conversation_status") or "active"
                    lines.append(
                        f"- **{rep['customer_name']}** ({phone_disp} · `{rep['interest_level']}` · `{rep['sentiment']}` · {comm.get('language', 'Auto')} · `{status_tag}`): "
                        f"{rep['detected_intent']} — *You:* {rep.get('owner_suggestion') or '—'} | *PONDO:* {rep.get('pondo_suggestion') or rep['next_recommended_action']}"
                    )

            pending_scheds = scheduler.list_scheduled_tasks(db, workspace_id, status_filter="scheduled", limit=5)
            if pending_scheds:
                lines.append(f"\n**Upcoming Scheduled Tasks ({len(pending_scheds)}):**")
                for ps in pending_scheds[:4]:
                    lines.append(f"- **{ps['title']}** (`{ps['customer_phone']}` · {ps['schedule_mode']} · {ps['next_run_at']})")

            if convs_all:
                lines.append(f"\n**Recent WhatsApp Threads ({len(convs_all)}):**")
                for c in convs_all[:8]:
                    cname = c.get("customer_name") or c.get("customer_phone")
                    cphone = f"+{str(c.get('customer_phone') or '').lstrip('+')}" if c.get("customer_phone") else ""
                    unread = c.get("unread_count") or 0
                    unread_tag = f" · {unread} unread" if unread else ""
                    state_tag = f"{c.get('handler_type')}/{c.get('status')}{unread_tag}"
                    preview = (c.get("last_message_preview") or "No messages yet").replace("\n", " ")[:120]
                    lines.append(
                        f"- **{cname}** ({cphone} · `{state_tag}`): {preview}"
                    )
            else:
                lines.append("\n**Recent WhatsApp Threads:** No WhatsApp conversations recorded in this workspace yet.")

            if readonly_peek and pending:
                pending_num = pending.get("customer_phone") or "your client"
                lines.append(f"\n*(Your pending draft for `{pending_num}` is still saved — reply with the goal/message/deal limits or say \"cancel\".)*")
            else:
                ctx_data.pop("pending_wa_order", None)

            suggestions = ["Show my scheduled tasks"]
            if hot_reports:
                hp = f"+{str(hot_reports[0].get('customer_phone') or '').lstrip('+')}"
                suggestions.insert(0, f"Follow up with {hp} about their requirements")

            return AgentResponse(
                message="\n".join(lines),
                actions_taken=["checked_whatsapp_status_and_deals"],
                suggestions=suggestions,
                metadata={
                    "whatsapp_action": "CHECK_WHATSAPP",
                    "connected": is_connected,
                    "hot_leads_count": len(hot_reports),
                    "warm_leads_count": len(warm_reports),
                    "pending_reviews_count": len(pending_reviews),
                    "threads_count": len(convs_all),
                    "deals_count": len(all_deals),
                },
            )

        # Resolve target client phone / name (inbox + deals + CRM leads + synced WhatsApp bridge contacts)
        target_phone, target_name, ambiguous_matches, is_fuzzy_match = _resolve_customer_matches(
            db,
            workspace_id,
            conn,
            phone=plan.get("customer_phone"),
            name=plan.get("customer_name"),
        )

        # Require WhatsApp connection before sending or starting negotiations
        if not is_connected or conn is None:
            ctx_data["pending_wa_order"] = {
                **plan,
                "customer_phone": target_phone or plan.get("customer_phone"),
                "customer_name": target_name or plan.get("customer_name"),
            }
            if live_override == "reconnecting":
                return AgentResponse(
                    message=(
                        "Your WhatsApp is reconnecting right now, so I haven't sent anything yet.\n\n"
                        "Wait a few seconds until it shows **Connected**, then say **\"go ahead\"** — I've saved this task for you!"
                    ),
                    actions_taken=["whatsapp_reconnecting"],
                    suggestions=["Check my WhatsApp status"],
                    metadata={"whatsapp_action": action, "connected": False, "reconnecting": True},
                )
            return AgentResponse(
                message=(
                    "Your WhatsApp is not connected right now, so I haven't sent anything yet.\n\n"
                    "Open **Connectors -> WhatsApp** to link your number, "
                    "then just say **\"go ahead\"** — I've saved this task for you!"
                ),
                actions_taken=["whatsapp_not_connected"],
                suggestions=["Check my WhatsApp status"],
                metadata={"whatsapp_action": action, "connected": False},
            )

        # Never guess between 2+ matching contacts OR auto-send to a fuzzy "Did you mean...?" contact
        if ambiguous_matches and action in {"NEGOTIATE_DEAL", "CUSTOM_TASK", "SEND_WHATSAPP_MESSAGE"}:
            ctx_data["pending_wa_order"] = {
                **plan,
                "customer_name": target_name,
                "candidate_contacts": ambiguous_matches,
            }
            opts = "\n".join(
                f"{i}. **{m['name']}** — `{m['phone']}` *({m['source'].replace('_', ' ')})*"
                for i, m in enumerate(ambiguous_matches, 1)
            )
            if is_fuzzy_match:
                header = f"I didn't find an exact contact named **{target_name}**, but **did you mean** one of these?"
                footer = "Reply with **1**, **2**, the full name, or share their exact phone number (`+91...`)."
            else:
                header = f"I found **{len(ambiguous_matches)} contacts** matching **{target_name}** in your WhatsApp/CRM:"
                footer = "Which one should I message? Reply with **1**, **2**, or the full name."
            return AgentResponse(
                message=f"{header}\n\n{opts}\n\n{footer}",
                actions_taken=["did_you_mean_contact" if is_fuzzy_match else "disambiguate_contact"],
                suggestions=[str(i) for i in range(1, min(4, len(ambiguous_matches) + 1))],
                metadata={
                    "whatsapp_action": action,
                    "pending": True,
                    "did_you_mean": is_fuzzy_match,
                    "ambiguous_contacts": ambiguous_matches,
                },
            )

        def _missing_contact_reply(requested_name: Optional[str]) -> AgentResponse:
            from ai import whatsapp_voice as _voice
            from ai.tone import detect_user_tone as _tone
            ctx_data["pending_wa_order"] = {**plan, "action": action, "customer_name": requested_name}
            t_info = _tone(message_text)
            label = requested_name or ""
            if label:
                msg = _voice.localized(
                    t_info,
                    f"Your WhatsApp is connected (`{conn.display_phone_number or conn.phone_number_id}`), "
                    f"but I couldn't find **{label}** in your synced WhatsApp contacts or previous chats yet. "
                    f"Please share **{label}'s phone number** with country code (e.g. `+919822001122`) and I'll handle it right away.",
                    f"Aapka WhatsApp connected hai (`{conn.display_phone_number or conn.phone_number_id}`), "
                    f"lekin **{label}** mujhe aapke synced contacts ya previous chats mein nahi mile. "
                    f"Unka **phone number** country code ke saath bhej dein (jaise `+919822001122`), main turant handle kar lunga!",
                    f"आपका व्हाट्सऐप कनेक्टेड है (`{conn.display_phone_number or conn.phone_number_id}`), "
                    f"लेकिन **{label}** आपके सिंक किए गए कॉन्टैक्ट्स या पिछली चैट में नहीं मिले। "
                    f"कृपया उनका **फ़ोन नंबर** देश कोड के साथ भेजें (जैसे `+919822001122`)।",
                )
            else:
                msg = _voice.localized(
                    t_info,
                    f"Your WhatsApp is connected (`{conn.display_phone_number or conn.phone_number_id}`). "
                    "Which contact name or phone number (e.g. `+919822001122`) should I message?",
                    f"Aapka WhatsApp connected hai (`{conn.display_phone_number or conn.phone_number_id}`). "
                    "Kis contact name ya phone number (jaise `+919822001122`) par message bhejna hai?",
                    f"आपका व्हाट्सऐप कनेक्टेड है (`{conn.display_phone_number or conn.phone_number_id}`)। "
                    "किस नाम या फ़ोन नंबर पर संदेश भेजना है?",
                )
            return AgentResponse(
                message=msg,
                actions_taken=["requested_client_phone"],
                metadata={"whatsapp_action": action, "pending": True, "contact_not_found": bool(label)},
            )

        # -----------------------------------------------------------------
        # ACTION 2: UPDATE_DEAL (adjust target/floor/close on active deal)
        # -----------------------------------------------------------------
        if action == "UPDATE_DEAL":
            # Require one exact owner-supplied recipient, independent of planner
            # suggestions, fuzzy contact matches and the number of open deals.
            requested_phone = source.get("customer_phone")
            requested_name = str(plan.get("customer_name") or "").strip().casefold()
            candidates = [d for d in all_deals if (
                _clean_digits(requested_phone) == _clean_digits(d.get("customer_phone"))
                if requested_phone else requested_name and
                requested_name == (d.get("customer_name") or "").strip().casefold()
            )]
            matched_deal = candidates[0] if len(candidates) == 1 and source["action"] == "UPDATE_DEAL" else None
            if not matched_deal:
                return AgentResponse(
                    message="Which client's deal would you like me to update? Share their name or phone number.",
                    actions_taken=["deal_update_needs_target"],
                    metadata={"whatsapp_action": "UPDATE_DEAL"},
                )

            patch = {key: source[key] for key in ("asking_price", "target_price", "floor_price")
                     if source.get(key) is not None}
            if re.search(r"\b(?:mark|close)\b.*\b(?:as )?won\b", text):
                patch["status"] = "closed_won"
            elif re.search(r"\b(?:pause|stop)\b", text):
                patch["status"] = "paused"
            if not patch or re.search(r"\b(?:if|unless|maybe|what if|not|don't|don't change)\b|\?", text):
                return AgentResponse(message="No change made. Please specify the exact asking, target or floor price to update.",
                                     metadata={"whatsapp_action":"UPDATE_DEAL"})
            updated = deals.update_deal(db, workspace_id, matched_deal["id"], patch)
            if not updated:
                return AgentResponse(message="That deal is no longer available. No change made.",
                                     metadata={"whatsapp_action":"UPDATE_DEAL"})
            ctx_data.pop("pending_wa_order", None)
            return AgentResponse(
                message=(
                    f"Updated deal **{updated['title']}** ({updated.get('customer_name') or updated['customer_phone']}):\n"
                    f"- Asking: {_format_money(updated['asking_price'], updated['currency'])}\n"
                    f"- Target: {_format_money(updated['target_price'], updated['currency'])}\n"
                    f"- Secret Floor: {_format_money(updated['floor_price'], updated['currency'])}\n"
                    f"- Status: `{updated['status']}`"
                ),
                actions_taken=["updated_whatsapp_deal"],
                metadata={"whatsapp_action": "UPDATE_DEAL", "deal_id": updated["id"]},
            )

        # -----------------------------------------------------------------
        # ACTION 3: NEGOTIATE_DEAL (Create deal & message client from connected WhatsApp)
        # -----------------------------------------------------------------
        if action == "NEGOTIATE_DEAL":
            if not target_phone:
                return _missing_contact_reply(target_name)

            asking = plan.get("asking_price")
            floor = plan.get("floor_price")
            target = plan.get("target_price")

            if asking is None and floor is None and target is None:
                ctx_data["pending_wa_order"] = {**plan, "customer_phone": target_phone, "customer_name": target_name}
                return AgentResponse(
                    message=(
                        f"Got the client number `{target_phone}`. Before I message them on WhatsApp, "
                        "what are your **asking price** and confidential **minimum/floor price**? "
                        "*(For example: asking 1.20 Cr, target 1.12 Cr, floor 1.05 Cr)*"
                    ),
                    actions_taken=["requested_deal_prices"],
                    metadata={"whatsapp_action": "NEGOTIATE_DEAL", "pending": True},
                )

            if asking is None and floor is not None and target is None:
                ctx_data["pending_wa_order"] = {**plan, "customer_phone": target_phone, "customer_name": target_name, "floor_price": floor}
                return AgentResponse(
                    message=(
                        f"I've noted your confidential floor of {_format_money(floor)} for `{target_phone}` — I will never reveal or invent an asking price from it. "
                        "What public **asking price** (and optional target price) should I open with?"
                    ),
                    actions_taken=["requested_asking_price"],
                    metadata={"whatsapp_action": "NEGOTIATE_DEAL", "pending": True, "customer_phone": target_phone},
                )
            if asking is None and target is not None:
                asking = int(round(target * 1.08))
            if floor is None and asking is not None:
                floor = target if target is not None else int(round(asking * 0.90))
            if target is None and asking is not None and floor is not None:
                target = int(round((asking + floor) / 2))

            # Ensure floor <= target <= asking sanity
            floor = min(int(floor), int(asking))
            target = max(int(floor), min(int(target), int(asking)))
            deal_title = (plan.get("deal_title") or "Property Deal Inquiry").strip()

            neg_agent = _find_negotiation_agent(db, workspace_id, conn)
            # Only bind an agent that explicitly permits negotiation (else use default Closer path)
            chosen_agent_id = (
                neg_agent.id
                if neg_agent and "negotiation" in (neg_agent.capabilities or [])
                else None
            )

            created = deals.create_deal(
                db,
                workspace_id,
                {
                    "title": deal_title,
                    "customer_name": target_name or "",
                    "customer_phone": _clean_digits(target_phone),
                    "currency": "INR",
                    "asking_price": int(asking),
                    "target_price": int(target),
                    "floor_price": int(floor),
                    "terms": plan.get("terms") or "",
                    "agent_id": chosen_agent_id,
                },
            )

            sched_expr = str(plan.get("schedule_time_text") or "").strip()
            sched_parsed = scheduler.parse_schedule_expression(sched_expr) if sched_expr else None
            has_explicit_clock_or_delay = bool(
                sched_expr
                and re.search(
                    r"\b(\d{1,2}(?::\d{2})?\s*(?:a\.?\s*m\.?|p\.?\s*m\.?|baje)|in\s+\d+|after\s+\d+|"
                    r"\d+\s*(?:ghante|ghanta|min(?:ute)?s?)\s*(?:baad|mein)|tomorrow|kal|at\s+\d{1,2}:\d{2}|@\s*\d{1,2}:\d{2})\b|"
                    r"(?:बजे|कल|\d+\s*(?:घंटे|मिनट)\s*बाद)",
                    sched_expr,
                    re.IGNORECASE,
                )
            )
            agent_label = neg_agent.name if chosen_agent_id and neg_agent else "PONDO Deal Closer AI"

            if sched_parsed and has_explicit_clock_or_delay:
                sched_mode = plan.get("recurrence") or sched_parsed["schedule_mode"]
                interval_mins = plan.get("interval_minutes") or sched_parsed["interval_minutes"]
                max_runs = plan.get("max_runs") or sched_parsed["max_runs"]
                sched_rec = scheduler.create_scheduled_task(
                    db,
                    workspace_id=workspace_id,
                    customer_phone=target_phone,
                    customer_name=target_name or "",
                    title=f"Negotiate: {deal_title}",
                    instructions=plan.get("message_to_send") or f"Negotiate {deal_title} within asking/target/floor limits.",
                    task_type="NEGOTIATE_DEAL",
                    created_by=actor_user_id or "operator",
                    next_run_at=sched_parsed["next_run_utc"],
                    schedule_mode=sched_mode,
                    interval_minutes=interval_mins,
                    run_at_time_str=sched_parsed["run_at_time_str"],
                    max_runs=max_runs,
                    stop_on_customer_reply=(sched_mode == "once"),
                    deal_id=created["id"],
                    deal_payload={
                        "deal_title": deal_title,
                        "asking_price": int(asking),
                        "target_price": int(target),
                        "floor_price": int(floor),
                        "terms": plan.get("terms") or "",
                        "currency": "INR",
                    },
                    agent_id=chosen_agent_id,
                )
                ctx_data.pop("pending_wa_order", None)
                repeat_note = (
                    f" (`{sched_mode}`, up to {max_runs} follow-up runs unless replied/closed)"
                    if sched_mode != "once"
                    else ""
                )
                return AgentResponse(
                    message=(
                        f"Negotiation scheduled. Personal WhatsApp requires approval for each message. Scheduled for **{sched_parsed['next_run_display']}**{repeat_note}.\n\n"
                        f"- **Client:** {target_name + ' · ' if target_name else ''}`{target_phone}`\n"
                        f"- **Deal:** {created['title']} (`{created['id']}`)\n"
                        f"- **Asking:** {_format_money(asking)} · **Target:** {_format_money(target)} · **Confidential Floor:** {_format_money(floor)}\n"
                        f"- **Assigned AI:** {agent_label}\n"
                        f"- **Schedule ID:** `{sched_rec['id']}`\n\n"
                        "You can view, pause, or trigger it immediately inside **Automations** or **WhatsApp Inbox -> Deals**."
                    ),
                    actions_taken=["created_whatsapp_deal", "scheduled_whatsapp_negotiation"],
                    suggestions=[
                        "Show my scheduled tasks",
                        f"Check how {target_name or target_phone}'s deal is going",
                    ],
                    metadata={
                        "whatsapp_action": "SCHEDULED_NEGOTIATE_DEAL",
                        "deal_id": created["id"],
                        "schedule_id": sched_rec["id"],
                        "conversation_id": sched_rec.get("conversation_id"),
                        "next_run_at": sched_rec["next_run_at"],
                    },
                )

            use_tpl = bool(plan.get("use_template")) and not bridge.is_bridge_connection(conn)
            launch = deals.start_deal_negotiation(
                db,
                workspace_id=workspace_id,
                deal_id=created["id"],
                use_template=use_tpl,
                custom_opening=plan.get("message_to_send"),
            )
            if launch.get("review_id"):
                return awaiting_review(launch["review_id"])
            extra_sched_id = None
            if sched_parsed:
                sched_mode = plan.get("recurrence") or sched_parsed["schedule_mode"]
                if sched_mode != "once":
                    sched_rec = scheduler.create_scheduled_task(
                        db,
                        workspace_id=workspace_id,
                        customer_phone=target_phone,
                        customer_name=target_name or "",
                        title=f"Follow up: {deal_title}",
                        instructions=f"Gentle follow-up on {deal_title} negotiation if customer hasn't closed.",
                        task_type="FOLLOW_UP",
                        created_by=actor_user_id or "operator",
                        next_run_at=sched_parsed["next_run_utc"],
                        schedule_mode=sched_mode,
                        interval_minutes=plan.get("interval_minutes") or sched_parsed["interval_minutes"],
                        run_at_time_str=sched_parsed["run_at_time_str"],
                        max_runs=plan.get("max_runs") or sched_parsed["max_runs"],
                        stop_on_customer_reply=True,
                        deal_id=created["id"],
                        agent_id=chosen_agent_id,
                        conversation_id=launch["conversation_id"],
                    )
                    extra_sched_id = sched_rec["id"]
            ctx_data.pop("pending_wa_order", None)

            return AgentResponse(
                message=(
                    f"Done! I've started an active WhatsApp negotiation using your connected number **`{conn.display_phone_number or conn.phone_number_id}`**.\n\n"
                    f"- **Client:** {target_name + ' · ' if target_name else ''}`{target_phone}`\n"
                    f"- **Deal:** {created['title']} (`{created['id']}`)\n"
                    f"- **Asking:** {_format_money(asking)} · **Target:** {_format_money(target)} · **Confidential Floor:** {_format_money(floor)}\n"
                    f"- **Assigned AI:** {agent_label}\n"
                    + (f"- **Auto Follow-up Reminder:** `{extra_sched_id}`\n" if extra_sched_id else "")
                    + f"- **Opening WhatsApp Message Sent:**\n  > {launch.get('opening_message') or 'Outreach sent successfully'}\n\n"
                    "Whenever the client replies on WhatsApp, I will adapt to their language and negotiate within your target and floor limits without ever revealing your minimum price."
                ),
                actions_taken=["created_whatsapp_deal", "sent_whatsapp_outreach"]
                + (["scheduled_recurring_followup"] if extra_sched_id else []),
                suggestions=[
                    f"Check how {target_name or target_phone}'s deal is going",
                    "Check my WhatsApp messages",
                ],
                metadata={
                    "whatsapp_action": "NEGOTIATE_DEAL",
                    "deal_id": created["id"],
                    "schedule_id": extra_sched_id,
                    "conversation_id": launch["conversation_id"],
                    "message_id": launch["message_id"],
                    "from_number": conn.display_phone_number,
                    "to_phone": target_phone,
                },
            )

        # -----------------------------------------------------------------
        # ACTION 3B: CUSTOM_TASK (Start any conversational task on client's single WhatsApp thread)
        # -----------------------------------------------------------------
        if action == "CUSTOM_TASK":
            task_goal = (plan.get("task_goal") or plan.get("message_to_send") or "").strip()
            if not target_phone:
                return _missing_contact_reply(target_name)

            if not task_goal:
                existing_cust = (
                    db.query(WhatsAppCustomer)
                    .filter_by(workspace_id=workspace_id, phone=_clean_digits(target_phone))
                    .first()
                )
                if existing_cust and reviews.stopped(db, existing_cust):
                    ctx_data.pop("pending_wa_order", None)
                    return AgentResponse(
                        message=(
                            f"**`{target_phone}`** previously opted out (`STOP`), so I will not contact them automatically."
                        ),
                        actions_taken=["blocked_by_opt_out"],
                        metadata={"whatsapp_action": "OPT_OUT", "customer_phone": target_phone},
                    )
                existing_note = ""
                if existing_cust:
                    rep = reports.get_customer_report(db, workspace_id, existing_cust.id)
                    if rep:
                        prev_msg = (rep.get("last_customer_reply") or rep.get("last_message_preview") or "").replace("\n", " ")[:110]
                        existing_note = (
                            f"\n\n*Existing history:* `{rep.get('interest_level')}` · `{rep.get('sentiment')}` · "
                            f"{rep.get('detected_intent')}"
                            + (f" — Last: \"{prev_msg}\"" if prev_msg else "")
                        )
                ctx_data["pending_wa_order"] = {
                    **plan,
                    "action": "CUSTOM_TASK",
                    "customer_phone": target_phone,
                    "customer_name": target_name,
                    "task_goal": None,
                }
                from ai import grounding
                q = (plan.get("clarification_question") or "").strip()
                if q and grounding.has_language_mismatch(message_text, q):
                    q = ""
                if not q:
                    q = (
                        f"Got **`{target_phone}`** — WhatsApp is connected (`{conn.display_phone_number or conn.phone_number_id}`). "
                        f"I haven't sent anything yet.{existing_note}\n\n"
                        "Tell me what you want me to do with this lead:\n"
                        "- **Negotiate a deal:** e.g. *\"negotiate Annual support asking 25000 target 23000 floor 21000\"*\n"
                        "- **Qualify / follow up:** e.g. *\"ask what she needs and whether a quick demo would help\"*\n"
                        "- **Send an exact message:** e.g. *\"say Hi! Would you like to see how our service works?\"*"
                    )
                else:
                    q = (
                        f"{q}{existing_note}\n\n"
                        f"*(Recipient: `{target_phone}` · Connected as `{conn.display_phone_number or conn.phone_number_id}` · nothing sent yet. "
                        "You can give deal limits like asking/target/floor, a follow-up goal, or exact text with \"say ...\".)*"
                    )
                return AgentResponse(
                    message=q,
                    actions_taken=["requested_task_goal"],
                    suggestions=[
                        "Negotiate asking 95 lakh, target 90 lakh, floor 86 lakh",
                        "Ask if she is interested in our 3BHK and confirm her budget",
                        "Say Hi, are you still looking for a property?",
                    ],
                    metadata={"whatsapp_action": "CUSTOM_TASK", "pending": True, "customer_phone": target_phone},
                )

            digits = _clean_digits(target_phone)
            customer = inbox.get_or_create_customer(
                db, workspace_id=workspace_id, phone=digits, name=target_name or ""
            )
            if reviews.stopped(db, customer):
                ctx_data.pop("pending_wa_order", None)
                return AgentResponse(
                    message=f"**`{target_phone}`** previously opted out (`STOP`), so I will not message them.",
                    actions_taken=["blocked_by_opt_out"],
                    metadata={"whatsapp_action": "OPT_OUT", "customer_phone": target_phone},
                )
            conv = inbox.get_or_create_conversation(
                db,
                workspace_id=workspace_id,
                connection_id=conn.id,
                customer_id=customer.id,
                agent_id=conn.agent_id, reopen=False,
            )
            if reviews.stopped(db, customer) or conv.status in ("closed", "paused", "human_handling") or conv.handler_type == "human":
                return AgentResponse(
                    message=(
                        f"I haven't sent anything because **`{target_phone}`** is currently paused or handled by a human in WhatsApp Inbox. "
                        "Resume AI on that conversation (or re-opt-in if accidentally opted out) before starting a new automated task."
                    ),
                    actions_taken=["blocked_thread_paused"],
                    metadata={"whatsapp_action": "PAUSED", "customer_phone": target_phone},
                )
            # Keep owner floor/boundary constraints intact inside conv.subject (column length 255)
            conv.subject = f"TASK: {task_goal}"[:250]
            conv.handler_type = "ai"
            conv.status = "active"
            customer.notes = (
                f"{customer.notes.strip()}\n[Active Task]: {task_goal}".strip()
                if customer.notes
                else f"[Active Task]: {task_goal}"
            )
            db.commit()

            sched_expr = str(plan.get("schedule_time_text") or "").strip()
            sched_parsed = scheduler.parse_schedule_expression(sched_expr) if sched_expr else None
            has_explicit_clock_or_delay = bool(
                sched_expr
                and re.search(
                    r"\b(\d{1,2}(?::\d{2})?\s*(?:a\.?\s*m\.?|p\.?\s*m\.?|baje)|in\s+\d+|after\s+\d+|"
                    r"\d+\s*(?:ghante|ghanta|min(?:ute)?s?)\s*(?:baad|mein)|tomorrow|kal|at\s+\d{1,2}:\d{2}|@\s*\d{1,2}:\d{2})\b|"
                    r"(?:बजे|कल|\d+\s*(?:घंटे|मिनट)\s*बाद)",
                    sched_expr,
                    re.IGNORECASE,
                )
            )

            # Deferred scheduled task (e.g., "Remind/ask Vikrant tomorrow at 11 a.m."): schedule without sending now
            if sched_parsed and has_explicit_clock_or_delay:
                sched_mode = plan.get("recurrence") or sched_parsed["schedule_mode"]
                interval_mins = plan.get("interval_minutes") or sched_parsed["interval_minutes"]
                max_runs = plan.get("max_runs") or sched_parsed["max_runs"]
                sched_rec = scheduler.create_scheduled_task(
                    db,
                    workspace_id=workspace_id,
                    customer_phone=digits,
                    customer_name=target_name or "",
                    title=task_goal[:120],
                    instructions=task_goal,
                    task_type="CUSTOM_TASK",
                    created_by=actor_user_id or "operator",
                    next_run_at=sched_parsed["next_run_utc"],
                    schedule_mode=sched_mode,
                    interval_minutes=interval_mins,
                    run_at_time_str=sched_parsed["run_at_time_str"],
                    max_runs=max_runs,
                    stop_on_customer_reply=(sched_mode == "once"),
                    agent_id=conn.agent_id,
                    conversation_id=conv.id,
                    customer_id=customer.id,
                )
                ctx_data.pop("pending_wa_order", None)
                return AgentResponse(
                    message=(
                        f"Scheduled! I've added this task to **`{target_phone}`**'s single WhatsApp thread (`{conv.id}`) for review before personal WhatsApp sending at **{sched_parsed['next_run_display']}** (`{sched_rec['schedule_mode']}`).\n\n"
                        f"- **Task:** {task_goal}\n"
                        f"- **Schedule ID:** `{sched_rec['id']}`\n\n"
                        "PONDO will adapt to their language & replies, update your Customer Report automatically, and pause respectfully if they decline."
                    ),
                    actions_taken=["scheduled_whatsapp_custom_task"],
                    suggestions=["Show my scheduled tasks"],
                    metadata={
                        "whatsapp_action": "SCHEDULED_CUSTOM_TASK",
                        "conversation_id": conv.id,
                        "schedule_id": sched_rec["id"],
                        "next_run_at": sched_rec["next_run_at"],
                    },
                )

            from connectors.whatsapp import conversation_intel

            recent_msgs = conversation_intel.load_recent_thread_messages(
                db, workspace_id, conn, phone=digits, customer=customer, conv=conv, limit=13
            )
            intel = conversation_intel.analyze_chat_style_and_psychology(
                recent_msgs, task_goal=task_goal, owner_text=message_text
            )
            opening_text = (plan.get("message_to_send") or "").strip()
            if not opening_text:
                boundary_floor = _extract_labeled_price(task_goal, ("floor", "minimum", "min", "lowest", "bottom"))
                opening_text = conversation_intel.draft_context_aware_message(
                    target_name=target_name,
                    task_goal=task_goal,
                    analysis=intel,
                    messages=recent_msgs,
                    owner_text=message_text,
                    floor_price=boundary_floor,
                )

            proposal = reviews.review_outreach(db, conn, customer, conv, opening_text, message_text + " " + task_goal)
            if proposal:
                ctx_data.pop("pending_wa_order", None)
                return AgentResponse(
                    message=(
                        f"Drafted based on **{intel['summary_label']}** — no message sent yet. "
                        "Open **WhatsApp Inbox → Review messages** to approve or edit before sending:\n\n"
                        f"> {opening_text}"
                    ),
                    actions_taken=["proposed_whatsapp_followup"],
                    metadata={
                        "whatsapp_action": "REVIEW",
                        "review_id": proposal.id,
                        "draft_message": opening_text,
                        "chat_analysis": intel,
                    },
                )
            from connectors.whatsapp.restrictions import dispatch_attempt
            with dispatch_attempt(db, customer, None):
                resp = bridge.dispatch_whatsapp_text(conn, to_phone=digits, message=opening_text)
                msg_id = bridge.accepted_id(resp)
            try:
                out_msg = WhatsAppMessage(
                    id=msg_id,
                    workspace_id=workspace_id,
                    connection_id=conn.id,
                    conversation_id=conv.id,
                    direction="outbound",
                    from_phone=conn.display_phone_number or conn.phone_number_id,
                    to_phone=digits,
                    message_type="text",
                    body=opening_text,
                    status="sent",
                    extra_data={**resp, "sender_type": "ai", "triggered_from": "web_chat_task"},
                    created_at=utcnow(),
                )
                db.add(out_msg)
                db.commit()
                db.refresh(out_msg)
                inbox.update_conversation_on_message(db, conv, out_msg)
            except Exception:
                db.rollback()
                logger.exception("Post-send persist failed for task msg=%s", msg_id)
                ctx_data.pop("pending_wa_order", None)
                return AgentResponse(
                    message=f"Message was ALREADY sent to **`{target_phone}`**, but saving it locally failed. Please do **NOT** resend — check your phone chat (Message ID `{msg_id}`).",
                    actions_taken=["sent_whatsapp_message_persist_warning"],
                    metadata={"whatsapp_action": "CUSTOM_TASK", "message_id": msg_id},
                )
            try:
                reports.refresh_customer_report(db, workspace_id, customer.id, use_llm=False)
            except Exception:
                db.rollback()

            sched_note = ""
            sched_id = None
            if sched_parsed:
                sched_mode = plan.get("recurrence") or sched_parsed["schedule_mode"]
                if sched_mode != "once":
                    sched_rec = scheduler.create_scheduled_task(
                        db,
                        workspace_id=workspace_id,
                        customer_phone=digits,
                        customer_name=target_name or "",
                        title=f"Follow up: {task_goal[:110]}",
                        instructions=task_goal,
                        task_type="FOLLOW_UP",
                        created_by=actor_user_id or "operator",
                        next_run_at=sched_parsed["next_run_utc"],
                        schedule_mode=sched_mode,
                        interval_minutes=plan.get("interval_minutes") or sched_parsed["interval_minutes"],
                        run_at_time_str=sched_parsed["run_at_time_str"],
                        max_runs=plan.get("max_runs") or sched_parsed["max_runs"],
                        stop_on_customer_reply=True,
                        agent_id=conn.agent_id,
                        conversation_id=conv.id,
                        customer_id=customer.id,
                    )
                    sched_id = sched_rec["id"]
                    sched_note = f"\n- **Auto Follow-up Reminder:** `{sched_mode}` next `{sched_parsed['next_run_display']}` (`{sched_id}`)"

            ctx_data.pop("pending_wa_order", None)

            return AgentResponse(
                message=(
                    f"On it! I've messaged **`{target_phone}`** from your connected number **`{conn.display_phone_number or conn.phone_number_id}`** inside their single WhatsApp conversation (`{conv.id}`):\n\n"
                    f"> {opening_text}{sched_note}\n\n"
                    f"*(Style & conversion: {intel['summary_label']})*\n\n"
                    "I will stay on top of their replies in their natural language, adapt my communication, keep your Customer Report updated, and pause respectfully if they decline."
                ),
                actions_taken=["started_whatsapp_custom_task"] + (["scheduled_recurring_followup"] if sched_id else []),
                suggestions=[f"Check how {target_name or target_phone}'s chat is going"],
                metadata={
                    "whatsapp_action": "CUSTOM_TASK",
                    "conversation_id": conv.id,
                    "message_id": msg_id,
                    "schedule_id": sched_id,
                    "chat_analysis": intel,
                },
            )

        # -----------------------------------------------------------------
        # ACTION 4: SEND_WHATSAPP_MESSAGE (Send direct WhatsApp text via connected number)
        # -----------------------------------------------------------------
        if action == "SEND_WHATSAPP_MESSAGE":
            if not target_phone:
                return _missing_contact_reply(target_name)

            body = (plan.get("message_to_send") or "").strip()
            if not body:
                display_target = f"**{target_name}** (`{target_phone}`)" if target_name else f"`{target_phone}`"
                ctx_data["pending_wa_order"] = {**plan, "customer_phone": target_phone, "customer_name": target_name}
                return AgentResponse(
                    message=f"Got {display_target} — WhatsApp is connected (`{conn.display_phone_number or conn.phone_number_id}`). What exact message should I send? Reply with **“say <message>”** or cancel this draft.",
                    actions_taken=["requested_message_body"],
                    metadata={"whatsapp_action": "SEND_WHATSAPP_MESSAGE", "pending": True, "customer_phone": target_phone, "customer_name": target_name},
                )

            digits = _clean_digits(target_phone)
            customer = inbox.get_or_create_customer(
                db, workspace_id=workspace_id, phone=digits, name=target_name or ""
            )
            if reviews.stopped(db, customer):
                ctx_data.pop("pending_wa_order", None)
                return AgentResponse(
                    message=f"**`{target_phone}`** previously opted out (`STOP`), so I will not message them.",
                    actions_taken=["blocked_by_opt_out"],
                    metadata={"whatsapp_action": "OPT_OUT", "customer_phone": target_phone},
                )
            conv = inbox.get_or_create_conversation(
                db,
                workspace_id=workspace_id,
                connection_id=conn.id,
                customer_id=customer.id,
                agent_id=conn.agent_id, reopen=False,
            )
            proposal = reviews.review_outreach(db, conn, customer, conv, body, message_text)
            if proposal:
                return awaiting_review(proposal.id)
            from connectors.whatsapp.restrictions import dispatch_attempt
            with dispatch_attempt(db, customer, None):
                resp = bridge.dispatch_whatsapp_text(conn, to_phone=digits, message=body)
                msg_id = bridge.accepted_id(resp)
            try:
                out_msg = WhatsAppMessage(
                    id=msg_id,
                    workspace_id=workspace_id,
                    connection_id=conn.id,
                    conversation_id=conv.id,
                    direction="outbound",
                    from_phone=conn.display_phone_number or conn.phone_number_id,
                    to_phone=digits,
                    message_type="text",
                    body=body,
                    status="sent",
                    extra_data={**resp, "sender_type": "ai", "triggered_from": "web_chat"},
                    created_at=utcnow(),
                )
                db.add(out_msg)
                db.commit()
                db.refresh(out_msg)
                inbox.update_conversation_on_message(db, conv, out_msg)
            except Exception:
                db.rollback()
                logger.exception("Post-send persist failed for direct msg=%s", msg_id)
                ctx_data.pop("pending_wa_order", None)
                return AgentResponse(
                    message=f"Message was ALREADY sent to **`{target_phone}`**, but saving it locally failed. Please do **NOT** resend — check your phone chat (Message ID `{msg_id}`).",
                    actions_taken=["sent_whatsapp_message_persist_warning"],
                    metadata={"whatsapp_action": "SEND_WHATSAPP_MESSAGE", "message_id": msg_id},
                )
            try:
                reports.refresh_customer_report(db, workspace_id, customer.id, use_llm=False)
            except Exception:
                db.rollback()
            ctx_data.pop("pending_wa_order", None)

            return AgentResponse(
                message=(
                    f"Sent on WhatsApp from **`{conn.display_phone_number or conn.phone_number_id}`** to **`{target_phone}`**!\n\n"
                    f"> {body}\n\n"
                    f"*(Synced inside WhatsApp Inbox · Message ID `{msg_id}`)*"
                ),
                actions_taken=["sent_whatsapp_message"],
                suggestions=["Check my WhatsApp messages"],
                metadata={
                    "whatsapp_action": "SEND_WHATSAPP_MESSAGE",
                    "conversation_id": conv.id,
                    "message_id": msg_id,
                },
            )

        return None
    except Exception as exc:
        ctx_data.pop("pending_wa_order", None)
        err_type = type(exc).__name__
        logger.warning("WhatsApp commander execution failed cause=%s workspace=%s", err_type, workspace_id)
        safe_msg = (
            "I couldn't complete that WhatsApp action right now. Please check your WhatsApp connection in **Connectors -> WhatsApp** and try again."
        )
        return AgentResponse(
            message=safe_msg,
            actions_taken=["whatsapp_command_error"],
            metadata={"whatsapp_action": "ERROR", "error_code": err_type},
        )
    finally:
        db.close()
