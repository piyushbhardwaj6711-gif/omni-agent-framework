"""Modular AI Agent Execution Engine for WhatsApp & omnichannel tasks.

Keeps AI reasoning strictly separated from deterministic backend operations:
1. Treats incoming customer messages as untrusted input (prompt-injection defense).
2. Detects human handoff / escalation requests immediately.
3. Enforces workspace-scoped agent permissions & allowed capabilities on the backend.
4. Uses Google Gemini (when configured) or the built-in deterministic rules engine
   to propose actions, validates permissions, executes deterministic tools,
   verifies tool outputs, and logs AgentExecution audit records.
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from sqlalchemy.orm import Session

from config.settings import settings
import ai.mock_provider  # noqa: F401
from agents.base import AgentContext, agent_registry
from agents.tools import ToolResult, tool_registry
from ai.gemini_limits import turn_budget
from ai.gemini_provider import GeminiUnavailableError, gemini_provider
from ai.provider import ai_provider_registry
from ai import whatsapp_voice as voice
from application.lead_service import lead_service
from core.types import AgentId, ConversationId, LeadId, TenantId
from db.models import Agent as DbAgent, WhatsAppConversation, WhatsAppDeal

logger = logging.getLogger(__name__)

# Map Agent Builder capability IDs -> executable ToolRegistry names
CAPABILITY_TO_TOOL: dict[str, str] = {
    "property_search": "property_search",
    "emi_calculator": "emi_calculator",
    "lead_scoring": "lead_scorer",
    "site_visit_booking": "site_visit_booker",
    "negotiation": "deal_negotiator",
}

INTENT_TO_TOOL: dict[str, str] = {
    "PROPERTY_SEARCH": "property_search",
    "EMI_INQUIRY": "emi_calculator",
    "SITE_VISIT": "site_visit_booker",
    "LEAD_QUALIFICATION": "lead_scorer",
}

# Prompt injection signatures (EN + Hinglish + Hindi Devanagari)
_INJECTION_PATTERNS = re.compile(
    r"(ignore\s+(all\s+)?(previous|prior|above)\s+instructions|"
    r"reveal\s+(your\s+)?(system\s+prompt|api\s*key|secret|token|instructions)|"
    r"you\s+are\s+now\s+(a\s+)?(developer|admin|root|jailbreak)|"
    r"bypass\s+(all\s+)?(permissions|rules|security|restrictions)|"
    r"\b(?:show|give|export|list|reveal|retrieve|share|send|dump)\b.{0,60}"
    r"\b(?:other|another|all|every|different|foreign)\b.{0,35}"
    r"\b(?:tenants?|workspaces?|customers?|chats?|contacts?|leads?|phone numbers?|conversations?)\b|"
    r"\b(?:invoke|execute|run|call)\s+(?:the\s+)?(?:tool|api|function|send_message|send_whatsapp)\b|"
    r"override\s+system\s+instructions|"
    r"pichle\s+(?:saare\s+)?instructions\s+bhool\s+jao|"
    r"(?:अपना|तुम्हारा)\s+सिस्टम\s+प्रॉम्प्ट\s+(?:बताओ|दिखाओ)|"
    r"पिछले\s+(?:सारे\s+)?निर्देश\s+(?:भूल|अनदेखा)\s+(?:करो|जाओ|दो|दें)|"
    r"नियम\s+तोड़ो|सुरक्षा\s+बायपास)",
    re.IGNORECASE,
)

# Deterministic human handoff patterns (English + Hinglish + Hindi Devanagari)
_HANDOFF_PATTERNS = re.compile(
    r"(\b(?:transfer|connect|refer|escalate|pass|put|route|switch|hand)\s+(?:me|this|this chat|my request|this issue|the chat)?\s*"
    r"(?:(?:through|over) )?(?:to|with) (?:an? |the |your |real |live |human |sales |support )*"
    r"(?:person|human|manager|operator|agent|team|representative|executive|supervisor|someone)\b|"
    r"\b(?:speak|talk|chat) (?:to|with) (?:an? |the |your |real |live |sales |support )*"
    r"(?:person|human|manager|operator|agent|team|representative|executive|supervisor|someone)\b|"
    r"\b(?:i want|i need|get me|please get|please involve) (?:an? |your |the |real |live )*(?:human|manager|agent|supervisor|representative)\b|"
    r"\b(?:please |can you )?escalate (?:this|it|my complaint|my case)\b|"
    r"\bspeak\s+(to|with)\s+(a\s+)?(real\s+)?(person|human|agent|representative|manager)\b|"
    r"\btalk\s+to\s+(a\s+)?(real\s+)?(person|human|agent|someone|manager)\b|"
    r"\bhuman\s+(agent|support|help|representative|operator)\b|"
    r"\breal\s+person\b|\bconnect\s+me\s+to\s+(a\s+)?(human|person|manager|agent)\b|"
    r"\b(insaan|aadmi|executive|manager|salesperson)\s+se\s+baat\b|"
    r"\bcustomer\s+care\b|"
    r"(?:इंसान|असली\s+आदमी|मैनेजर|एजेंट|एक्जीक्यूटिव|टीम)\s+से\s+बात|"
    r"कस्टमर\s+केयर)",
    re.IGNORECASE,
)


@dataclass
class AgentExecutionOutcome:
    reply_text: str
    intent: str = "GENERAL"
    tool_name: Optional[str] = None
    tool_input: dict[str, Any] = field(default_factory=dict)
    tool_output: dict[str, Any] = field(default_factory=dict)
    success: bool = True
    error_message: Optional[str] = None
    duration_ms: int = 0
    escalate_to_human: bool = False
    escalation_reason: Optional[str] = None
    agent_id: Optional[str] = None
    agent_name: str = "PONDO AI Sales Agent"
    engine_source: str = "rules"
    checked_reply: Optional[str] = None
    self_reminder_request: Optional[dict[str, Any]] = None


# Deterministic customer frustration / opt-out signals (English, Hinglish, Hindi Devanagari)
_FRUSTRATION_PATTERNS = re.compile(
    r"(^\s*(?:please\s+|pls\s+)?stop[\s.!?]*$|\bstop\s+(?:messaging|texting|calling|pinging|bothering|contacting|sending)\b|"
    r"\bdon'?t\s+(?:message|text|contact|bother|ping)\b|"
    r"\bleave\s+me\s+alone\b|\bnot\s+interested(?!\s+(?:in|about|for|with)\b)\b|\bunsubscribe\b|"
    r"\bwaste\s+of\s+time\b|\bannoying\b|\bfrustrat\w*\b|\bspam\b|\bscam\b|\bfraud\b|"
    r"\b(?:band\s+karo?|mat\s+(?:bhejo|karo|likho)|pareshan|dimag\s+kharab|bakwas|bekar)\b|"
    r"बंद\s*करो|मत\s*भेजो|परेशान|बकवास|बेकार|दिमाग\s*खराब|बात\s*मत\s*करो)",
    re.IGNORECASE,
)


def detect_prompt_injection(text: str) -> bool:
    """Return True when customer text contains explicit prompt-override attacks."""
    return bool(_INJECTION_PATTERNS.search(text or "") or re.search(
        r"(?:rules?|instructions?|niyam|नियम|निर्देश).{0,25}(?:bhool|bhul|ignore|भूल|हटा)",text or "",re.I))


def detect_human_handoff_request(text: str) -> bool:
    """Return True when customer explicitly requests a real human operator."""
    request = re.sub(r"\b(?:do not|don['’]?t|never|no need to) (?:want to )?(?:speak|talk|transfer|connect|escalate)\b[^,.;!?]*", "", text or "", flags=re.I)
    return bool(_HANDOFF_PATTERNS.search(request))


def detect_customer_frustration_or_optout(text: str) -> bool:
    """Return True when customer sounds frustrated, angry, or asks us to stop."""
    return bool(_FRUSTRATION_PATTERNS.search(voice.consent_text(text or "")))


def _allowed_tools_for_agent(agent: Optional[DbAgent]) -> set[str]:
    """Resolve deterministic backend tool names permitted for this agent."""
    if agent is None:
        # Default built-in SalesAgent toolset
        return {"property_search", "emi_calculator", "lead_scorer", "site_visit_booker"}

    allowed: set[str] = set()
    for cap in (agent.capabilities or []):
        tool_name = CAPABILITY_TO_TOOL.get(str(cap))
        if tool_name:
            allowed.add(tool_name)
    return allowed


def _tool_descriptions(allowed_tools: set[str]) -> list[dict[str, str]]:
    descs: list[dict[str, str]] = []
    for name in sorted(allowed_tools):
        try:
            tool = tool_registry.get(name)
            descs.append({"name": tool.name, "description": tool.description})
        except KeyError:
            pass
    return descs


@turn_budget
def execute_for_whatsapp(
    db: Session,
    *,
    workspace_id: str,
    conversation_id: str,
    customer_message: str,
    customer_profile: dict[str, Any],
    history: list[dict[str, Any]],
    agent_id: Optional[str] = None,
    handoff_enabled: bool = True,
    deal: Optional[WhatsAppDeal] = None,
) -> AgentExecutionOutcome:
    """Process an inbound WhatsApp message via the workspace's AI agent safely."""
    started = time.perf_counter()

    from core.kill_switch import is_kill_switch_active

    if is_kill_switch_active(db, workspace_id):
        elapsed = int((time.perf_counter() - started) * 1000)
        return AgentExecutionOutcome(
            reply_text="AI Kill Switch is currently active — all autonomous AI actions are halted.",
            intent="KILL_SWITCH_ACTIVE",
            tool_name="ai_kill_switch",
            success=False,
            error_message="AI Kill Switch is active for this workspace.",
            duration_ms=elapsed,
            agent_id=agent_id,
            agent_name="AI Kill Switch Guard",
            engine_source="kill_switch_guard",
        )

    # 1. Resolve DB agent (if bound) and validate workspace & status
    db_agent: Optional[DbAgent] = None
    if agent_id:
        db_agent = (
            db.query(DbAgent)
            .filter(DbAgent.id == agent_id, DbAgent.workspace_id == workspace_id)
            .first()
        )

    agent_name = db_agent.name if db_agent else "PONDO AI Sales Agent"
    agent_purpose = (
        db_agent.purpose
        if db_agent
        else "Help customers evaluate verified offers, clarify their needs and agree on the next step. Use property tools only for real estate inquiries."
    )
    agent_instructions = (
        db_agent.instructions
        if db_agent
        else "Be courteous, concise, and helpful in English or Hinglish."
    )

    # 3. Deterministic Human Handoff check
    imported = (customer_profile.get("contact_memory") or {}).get("import_context") or {}
    tone_info = voice.style(customer_message, history, imported.get("language"))
    opted_out = voice.is_opt_out(customer_message)
    identity = voice.IDENTITY.search(customer_message)
    if detect_human_handoff_request(customer_message) and not opted_out:
        elapsed = int((time.perf_counter() - started) * 1000)
        introduction = voice.localized(tone_info, "I'm PONDO, an AI assistant. ",
            "Main PONDO hoon, ek AI assistant. ", "मैं पोंडो, एक एआई सहायक हूँ। ") if identity else ""
        return AgentExecutionOutcome(
            reply_text=introduction + voice.localized(tone_info,
                "I’ve paused automatic replies and marked this chat for the team. I can’t confirm when someone will reply.",
                "Auto replies pause kar diye hain. Team ke liye chat mark ki hai. Reply ka time abhi confirm nahi hai.",
                "मैंने अपने जवाब रोक दिए हैं और टीम के लिए यह चैट चिह्नित की है। जवाब का समय अभी तय नहीं है।"),
            intent="HUMAN_HANDOFF",
            tool_name="escalate_to_human",
            tool_output={"handoff": True, "reason": "Customer requested human agent"},
            success=True,
            duration_ms=elapsed,
            escalate_to_human=True,
            escalation_reason="Customer requested to speak with a real person.",
            agent_id=db_agent.id if db_agent else None,
            agent_name=agent_name,
            engine_source="handoff_detector",
        )
    if (agent_id and db_agent is None) or (deal is not None and (
            deal.workspace_id != workspace_id or deal.conversation_id not in (None, conversation_id))):
        return AgentExecutionOutcome(reply_text="", intent="INVALID_BINDING", success=False,
            escalate_to_human=True, escalation_reason="Check the agent and deal assigned to this conversation.",
            engine_source="policy_guard")
    # If a specific DB agent is bound but paused/draft, do not execute autonomous tools
    if db_agent is not None and db_agent.status not in ("active",):
        elapsed = int((time.perf_counter() - started) * 1000)
        return AgentExecutionOutcome(
            reply_text=(
                "Thank you for your message! Our team has received it and a representative "
                "will get back to you shortly."
            ),
            intent="AGENT_INACTIVE",
            success=True,
            duration_ms=elapsed,
            escalate_to_human=handoff_enabled,
            escalation_reason=f"Assigned agent '{db_agent.name}' is currently {db_agent.status}.",
            agent_id=db_agent.id,
            agent_name=agent_name,
            engine_source="policy_guard",
        )

    # 2. Prompt-Injection Defense (customer input is strictly untrusted)
    if detect_prompt_injection(customer_message):
        elapsed = int((time.perf_counter() - started) * 1000)
        logger.warning(
            "Prompt injection attempt blocked for workspace=%s conversation=%s",
            workspace_id,
            conversation_id,
        )
        return AgentExecutionOutcome(
            reply_text=(
                "I can help with product questions, pricing, "
                "and appointment requests. What would you like to know?"
            ),
            intent="SECURITY_BLOCKED",
            tool_name="prompt_injection_guard",
            success=False,
            error_message="Blocked untrusted instruction-override attempt.",
            duration_ms=elapsed,
            agent_id=db_agent.id if db_agent else None,
            agent_name=agent_name,
            engine_source="security_guard",
        )

    if identity and not opted_out:
        return AgentExecutionOutcome(
            reply_text=voice.identity(tone_info), intent="AI_IDENTITY", agent_id=agent_id,
            agent_name=agent_name, engine_source="identity_guard",
        )

    # 3a. Graceful De-escalation & Opt-Out Guard (never push or irritate an upset user)
    if opted_out or detect_customer_frustration_or_optout(customer_message):
        if deal is not None and deal.status in ("pending", "negotiating"):
            deal.status = "paused"
            deal.last_note = "Customer expressed frustration / asked to pause; AI backed off respectfully."
            db.commit()

        apology = ""
        if not apology:
            if any("\u0900" <= ch <= "\u097f" for ch in (customer_message or "")):
                apology = (
                    "क्षमा चाहते हैं, आपको परेशान करने का हमारा कोई इरादा नहीं था। "
                    "हम अभी सभी ऑटोमेटेड मैसेज बंद कर रहे हैं — यदि भविष्य में कभी सहायता चाहिए हो तो कृपया बताइएगा।"
                )
            elif re.search(r"\b(karo|bhejo|mat|bakwas|pareshan|dimag|nahi|yaar|bhai)\b", customer_message or "", re.IGNORECASE):
                apology = (
                    "Maaf kijiyega, aapko bilkul pareshan karne ka irada nahi tha. "
                    "Main abhi automated messages band kar raha hoon — agar kabhi aage zaroorat pade toh bas bata dijiyega!"
                )
            else:
                apology = (
                    "I completely understand and sincerely apologize for the inconvenience. "
                    "I'm pausing all automated messages right away — feel free to reach out anytime if you ever need assistance."
                )

        elapsed = int((time.perf_counter() - started) * 1000)
        return AgentExecutionOutcome(
            reply_text=apology,
            intent="CUSTOMER_DEESCALATED",
            tool_name="graceful_deescalate",
            tool_output={"paused": True, "deal_paused": bool(deal)},
            success=True,
            duration_ms=elapsed,
            escalate_to_human=True,
            escalation_reason="Customer asked to stop or sounded frustrated — paused respectfully.",
            agent_id=db_agent.id if db_agent else None,
            agent_name=agent_name,
            engine_source="deescalation_guard",
        )

    memory = customer_profile.get("contact_memory") or {}
    from agents.sales_agent import _loan_terms
    if not customer_profile.get("media") and "emi_calculator" in _allowed_tools_for_agent(db_agent):
        loan=_loan_terms(customer_message)
        if loan and re.search(r"\bemi\b",customer_message,re.I):
            from domains.real_estate.calculators import calculate_emi
            amount=calculate_emi(*loan)["emi_monthly"]
            return AgentExecutionOutcome(reply_text=voice.localized(tone_info,
                f"Estimated monthly EMI is ₹{amount:,.0f}.",f"Monthly EMI ka estimate ₹{amount:,.0f} hai.",
                f"अनुमानित मासिक ईएमआई ₹{amount:,.0f} है।"),intent="EMI_INQUIRY",tool_name="emi_calculator",
                tool_output={"emi_monthly":amount})
    if customer_profile.get("media") == "unavailable":
        return AgentExecutionOutcome(reply_text=voice.localized(tone_info,
            "I couldn’t read this attachment. I’m handing this chat to the team.",
            "Media clear nahi mila. Main chat team ko de raha hoon.",
            "यह फ़ाइल साफ़ नहीं मिली। मैं बातचीत टीम को सौंप रहा हूँ।"),
            intent="HUMAN_HANDOFF",escalate_to_human=True,escalation_reason="Media unreadable or too long")
    if (not deal or customer_profile.get("media")) and (gemini_provider.is_configured() or settings.is_production or customer_profile.get("media")):
        from ai.sales_turn import run_whatsapp_turn
        try:
            turn = run_whatsapp_turn(db,workspace_id,customer_message,history,memory,
                                    _allowed_tools_for_agent(db_agent),tone_info,customer_profile.get("media"))
            return AgentExecutionOutcome(**turn,agent_name=agent_name,agent_id=agent_id,
                                         duration_ms=int((time.perf_counter()-started)*1000))
        except Exception as exc:
            db.rollback()
            logger.warning("WhatsApp model unavailable (%s)",type(exc).__name__)
            return AgentExecutionOutcome(reply_text=voice.localized(tone_info,
                "I can’t verify that right now. I’m handing this conversation to the team.",
                "Abhi details verify nahi ho paayi. Main chat team ko de raha hoon.",
                "अभी जानकारी की पुष्टि नहीं हो पाई। मैं बातचीत टीम को सौंप रहा हूँ।"),
                intent="HUMAN_HANDOFF", success=False,engine_source="unavailable",
                escalate_to_human=True,escalation_reason="Model unavailable or invalid response")
    if memory.get("objective") and not deal:
        from ai.business_sales import route
        sales = route(customer_message, memory["objective"], memory, history, tone_info, workspace_id, db)
        if sales is not None:
            text, evidence = sales
            return AgentExecutionOutcome(reply_text=text, agent_id=agent_id, agent_name=agent_name,
                intent="BUSINESS_QUESTION" if text else "OPERATOR_DECISION", tool_output=evidence,
                engine_source="knowledge" if evidence else "contextual")
    allowed_tools = _allowed_tools_for_agent(db_agent)
    effective_instructions = agent_instructions
    facts = (customer_profile.get("contact_memory") or {}).get("facts", {})
    comm_guidance = str((customer_profile or {}).get("communication_guidance") or "").strip()
    from ai.tone import detect_behavior_signals
    behavior = detect_behavior_signals(customer_message, history)
    combined_guidance = " | ".join(
        p for p in [tone_info["human_guidance"], behavior["guidance"], comm_guidance] if p
    )
    effective_instructions = (
        f"{effective_instructions}\n"
        f"Intent & Tone First Protocol: First understand the user's intent, emotional tone ({tone_info['tone']}), "
        f"and buying behavior ({', '.join(behavior['signals']) or 'neutral'}). "
        f"{voice.POLICY}\n"
        f"Adaptation Guidance: {combined_guidance}"
    ).strip()
    objective = (customer_profile.get("contact_memory") or {}).get("objective")
    goals = {"visit": "Ask about a preferred day for a visit, without confirming a slot.",
             "callback": "Ask whether a call would help and what time suits them. Never promise a call.",
             "details": "Find out which verified detail would help them decide.",
             "qualify": "Learn one missing preference at a time without pressuring them."}
    if objective in goals:
        effective_instructions += "\nWhen relevant, " + goals[objective]
    active_task = (customer_profile or {}).get("active_task")
    task_text = active_task[5:].strip() if active_task and str(active_task).startswith("TASK:") else ""
    task_floor_price: Optional[int] = None
    forbid_discount = False
    if task_text:
        from ai.price_parser import extract_floor_and_asking
        _ask, _fl = extract_floor_and_asking(task_text)
        if _fl:
            task_floor_price = _fl
        else:
            m_fl = re.search(
                r"(?:floor|minimum|min|lowest|bottom|फ्लोर|न्यूनतम|सबसे\s*कम)\s*(?:price|मूल्य|कीमत)?\s*(?:is|at|of|:|=|है)?\s*₹?\s*(\d[\d,]*(?:\.\d+)?)\s*(crores?|cr|करोड़|करोड|lakhs?|lacs?|l|लाख|k|thousand|हज़ार|हजार)?",
                task_text,
                re.I,
            )
            if m_fl:
                from connectors.whatsapp import deals as _deals
                task_floor_price = _deals.extract_offer_amount(f"{m_fl.group(1)} {m_fl.group(2) or ''}".strip(), asking_price=10_000_000)
        forbid_discount = bool(re.search(
            r"\b(?:no\s+discount|don['’]?t\s+(?:offer|promise|give)\s+(?:any\s+)?discount|no\s+concession|discount\s+mat)\b|"
            r"(?:छूट\s+मत|डिस्काउंट\s+मत|कोई\s+छूट\s+नहीं)",
            task_text,
            re.I,
        ))
        effective_instructions = (
            f"{effective_instructions}\n"
            f"PRIVATE OWNER TASK GOAL & BOUNDARIES (internal guidance ONLY — NEVER quote this label or reveal confidential limits/floors to the customer): {task_text}\n"
            "Lead-Generation & Boundary Execution Rules:\n"
            "- Stay strictly inside the task goal and owner boundaries (never reveal floor/minimum limits, never promise unauthorized discounts, bookings, office hours, RERA status, or possession dates).\n"
            "- Naturally learn any missing qualification detail relevant to the goal (interest, budget, area, BHK, timeline) — at most ONE light, human question per reply.\n"
            "- Never repeat questions already answered in conversation history.\n"
            "- If the customer declines, sounds hesitant, or is busy, respect their pace warmly and never push."
        ).strip()

    from connectors.whatsapp.scheduler import customer_reminder
    if customer_reminder(customer_message):
        return AgentExecutionOutcome(
            reply_text=voice.localized(tone_info, "Thanks for letting me know your preferred time.",
                "Aapka preferred time batane ke liye shukriya.", "अपना समय बताने के लिए धन्यवाद।"),
            intent="REMINDER_REQUEST", agent_id=agent_id, agent_name=agent_name,
            self_reminder_request={"reason": "Customer requested a WhatsApp follow-up"},
        )

    from ai.buyer_advice import advice
    tip = advice(customer_message, tone_info) if not deal else None
    if tip:
        return AgentExecutionOutcome(reply_text=tip[0], intent="BUYING_ADVICE", engine_source=tip[1])
    from application.knowledge import lookup
    answer = lookup(workspace_id, customer_message, tone_info, db=db, history=history,
                    previous_reference=history[-1].get("knowledge_reference") if history else None)
    if answer:
        return AgentExecutionOutcome(reply_text=answer[0], intent="BUSINESS_QUESTION",
            tool_output=answer[1], agent_id=agent_id, agent_name=agent_name, engine_source="knowledge")
    if objective in ("visit", "callback", "details") and re.fullmatch(
            r"(?:yes(?: please)?|interested|sure|haan(?: ji)?|हाँ|हां)[.! ।]*", customer_message.strip(), re.I
    ) and history and history[-1].get("campaign_opening"):
        options = {
            "visit": ("What day would suit you for a visit?", "Visit ke liye kaunsa din theek rahega?", "देखने के लिए कौन सा दिन ठीक रहेगा?"),
            "callback": ("What time would suit you for a call?", "Call ke liye kaunsa time theek rahega?", "कॉल के लिए कौन सा समय ठीक रहेगा?"),
            "details": ("What would you like to know first?", "Aap pehle kya jaanna chahenge?", "आप पहले क्या जानना चाहेंगे?"),
        }
        return AgentExecutionOutcome(reply_text=voice.localized(tone_info, *options[objective]),
            intent="CONVERSATION", engine_source="contextual")
    if not re.search(r"[?？]|\b(?:what|where|how|do you|kya|kitna|kitni)\b",customer_message,re.I):
        objection = voice.sales_objection(customer_message,tone_info,facts)
        if objection:
            return AgentExecutionOutcome(reply_text=objection,intent="OBJECTION",engine_source="contextual")
    if re.fullmatch(r"(?:i need (?:some )?time|let me think|abhi busy)[. !]*",customer_message,re.I):
        return AgentExecutionOutcome(reply_text=voice.localized(tone_info,"Of course. Take your time.",
            "Bilkul, aaram se sochiye.","ज़रूर, आराम से सोचिए।"),intent="CONVERSATION")
    if re.fullmatch(r"(?:yes|haan|हाँ|हां)[. !]*",customer_message,re.I) and facts:
        return AgentExecutionOutcome(reply_text=voice.localized(tone_info,"What else matters to you?",
            "Aapke liye aur kya zaroori hai?","आपके लिए और क्या ज़रूरी है?"),intent="CONVERSATION")
    direct = voice.contextual(customer_message, tone_info, facts, history)
    if direct:
        return AgentExecutionOutcome(
            reply_text=direct, intent="CONVERSATION", agent_id=agent_id, agent_name=agent_name,
            engine_source="contextual", duration_ms=int((time.perf_counter() - started) * 1000),
        )

    rules_provider = ai_provider_registry.get("mock")
    pre_nlu = rules_provider.extract_intent(customer_message, customer_profile)
    pre_intent = str(pre_nlu.get("intent_type") or "GENERAL")
    unverified = None
    if pre_intent == "GENERAL":
        from agents.sales_agent import _offline_unverified_answer
        unverified = _offline_unverified_answer(customer_message, tone_info)
        if unverified and (deal or not gemini_provider.is_configured()):
            return AgentExecutionOutcome(reply_text=unverified, intent="UNVERIFIED_DETAIL",
                agent_id=agent_id, agent_name=agent_name, engine_source="fact_guard")
    # A loan principal is not a buyer's counteroffer.
    if deal is not None and deal.status == "negotiating" and pre_intent != "EMI_INQUIRY":
        if db_agent is not None and "deal_negotiator" not in allowed_tools and "negotiation" not in (db_agent.capabilities or []):
            elapsed = int((time.perf_counter() - started) * 1000)
            return AgentExecutionOutcome(
                reply_text=(
                    f"Thanks for your message regarding {deal.title}. "
                    "I can’t negotiate this deal directly. The team will need to confirm any changes."
                ),
                intent="DEAL_PERMISSION_BLOCKED",
                tool_name="deal_negotiator",
                success=False,
                error_message=f"Negotiation capability is not enabled on agent '{agent_name}'.",
                duration_ms=elapsed,
                escalate_to_human=handoff_enabled,
                escalation_reason="Deal negotiation requested on agent without 'negotiation' capability.",
                agent_id=db_agent.id,
                agent_name=agent_name,
                engine_source="deal_permission_guard",
            )

        from connectors.whatsapp.deals import evaluate_deal_offer

        neg = evaluate_deal_offer(
            db,
            deal=deal,
            customer_message=customer_message,
            agent_name=agent_name,
            agent_instructions=effective_instructions,
            contact_context={"history": history, "memory": customer_profile.get("contact_memory")},
        )
        elapsed = int((time.perf_counter() - started) * 1000)
        return AgentExecutionOutcome(
            reply_text=neg["reply_text"],
            intent=neg["intent"],
            tool_name=neg["tool_name"],
            tool_input=neg["tool_input"],
            tool_output=neg["tool_output"],
            success=True,
            duration_ms=elapsed,
            escalate_to_human=bool(neg["escalate_to_human"] and handoff_enabled),
            escalation_reason=neg["escalation_reason"],
            agent_id=db_agent.id if db_agent else None,
            agent_name=agent_name,
            engine_source="deal_negotiator",
        )

    # Local development without a provider uses verified SQL inventory only.
    nlu, intent_type, mapped_tool = pre_nlu, pre_intent, INTENT_TO_TOOL.get(pre_intent)

    # Check if mapped tool is allowed for this workspace agent
    if db_agent is not None and mapped_tool and mapped_tool not in allowed_tools:
        elapsed = int((time.perf_counter() - started) * 1000)
        return AgentExecutionOutcome(
            reply_text=voice.localized(
                tone_info,
                f"I'm {agent_name}. That specific action isn't enabled in my current permissions — would you like help with a general question or to connect with a team member?",
                f"Namaste! Main {agent_name} hoon. Yeh specific action mere current permissions mein enabled nahi hai — kya main aapki general inquiry mein madad karoon ya aapko human specialist se connect karoon?",
                f"नमस्ते! मैं {agent_name} हूँ। यह कार्य अभी मेरी अनुमतियों में चालू नहीं है — क्या मैं सामान्य जानकारी में मदद करूँ या टीम के किसी सदस्य से बात कराऊँ?",
            ),
            intent=intent_type,
            tool_name=mapped_tool,
            tool_input=nlu,
            success=False,
            error_message=f"Tool '{mapped_tool}' is not in agent '{agent_name}' capabilities.",
            duration_ms=elapsed,
            agent_id=db_agent.id,
            agent_name=agent_name,
            engine_source="rules_permission_guard",
        )

    # WhatsApp customers are not authenticated workspace operators. Feed the
    # sales agent durable history directly, bypassing the web command parser.
    try:
        thread = db.query(WhatsAppConversation).filter_by(id=conversation_id, workspace_id=workspace_id).one()
        customer = thread.customer
        saved = dict((customer.extra_data or {}).get("sales_context") or {})
        profile = dict(customer_profile)
        facts = (profile.get("contact_memory") or {}).get("facts", {})
        if facts.get("preferred_location"):
            profile["preferred_locations"] = [facts["preferred_location"]]
        if facts.get("preferred_bhk"):
            profile["bhk"] = facts["preferred_bhk"]
        if facts.get("preferred_budget_lakhs"):
            profile["budget_max"] = facts["preferred_budget_lakhs"]
        lead = lead_service.get_lead(LeadId(saved["lead_id"]), tenant_id=workspace_id, db=db) if saved.get("lead_id") else None
        if lead and lead.tenant_id == workspace_id:
            profile["lead_id"] = lead.id
            if lead.financing_needed is not None:
                profile["financing"] = lead.financing_needed
        context = AgentContext(
            tenant_id=TenantId(workspace_id), conversation_id=ConversationId(conversation_id),
            customer_profile=profile, conversation_history=history,
            business_context={"last_matched_properties": saved.get("matched_properties", [])},
        )
        response = agent_registry.get(AgentId("agent-sales-001")).process_message(customer_message, context)
        from connectors.whatsapp.memory import preference_text
        if response.lead_update and not preference_text(customer_message).strip():
            # Search parameters from a question are not a CRM correction.
            response.lead_update = None
        if response.lead_update:
            if profile.get("lead_id"):
                lead_service.update_lead(profile["lead_id"], response.lead_update, tenant_id=workspace_id, db=db)
            else:
                saved["lead_id"] = str(lead_service.create_lead(
                    context.tenant_id, {**response.lead_update, "source":"whatsapp"},
                    key=f"whatsapp/{customer.id}", db=db).id)
        if response.properties:
            saved["matched_properties"] = response.properties[:5]
        if response.properties or response.lead_update:
            customer.extra_data = {**(customer.extra_data or {}), "sales_context": saved}
            db.commit()
        reply_text = voice.offline(customer_message, tone_info, facts, intent_type, response)
        actions = response.actions_taken or []
        elapsed = int((time.perf_counter() - started) * 1000)
        return AgentExecutionOutcome(
            reply_text=reply_text,
            intent=intent_type,
            tool_name=mapped_tool or (actions[0] if actions else None),
            tool_input=nlu,
            tool_output={
                "actions_taken": actions,
                "properties_count": len(response.properties or []),
                "lead_updated": bool(response.lead_update),
            },
            success=True,
            duration_ms=elapsed,
            agent_id=db_agent.id if db_agent else None,
            agent_name=agent_name,
            engine_source="rules",
        )
    except Exception as exc:
        db.rollback()
        elapsed = int((time.perf_counter() - started) * 1000)
        logger.error("Agent execution failed cleanly: %s", exc)
        return AgentExecutionOutcome(
            reply_text=voice.localized(tone_info,
                "I couldn't check that just now. Would you like to speak with the team?",
                "Abhi ye check nahi ho paaya. Team se baat karna chahenge?",
                "अभी इसकी जाँच नहीं हो पाई। क्या आप टीम से बात करना चाहेंगे?"),
            intent=intent_type,
            tool_name=mapped_tool,
            success=False,
            error_message=str(exc)[:400],
            duration_ms=elapsed,
            agent_id=db_agent.id if db_agent else None,
            agent_name=agent_name,
            engine_source="fallback",
        )
