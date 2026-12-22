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

import ai.mock_provider  # noqa: F401
from agents.base import AgentContext, agent_registry
from agents.tools import ToolResult, tool_registry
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

# Prompt injection signatures (treated as untrusted attempts to override instructions)
_INJECTION_PATTERNS = re.compile(
    r"(ignore\s+(all\s+)?(previous|prior|above)\s+instructions|"
    r"reveal\s+(your\s+)?(system\s+prompt|api\s*key|secret|token|instructions)|"
    r"you\s+are\s+now\s+(a\s+)?(developer|admin|root|jailbreak)|"
    r"bypass\s+(all\s+)?(permissions|rules|security|restrictions)|"
    r"override\s+system\s+instructions)",
    re.IGNORECASE,
)

# Deterministic human handoff patterns (English + Hinglish)
_HANDOFF_PATTERNS = re.compile(
    r"(\bspeak\s+(to|with)\s+(a\s+)?(real\s+)?(person|human|agent|representative|manager)\b|"
    r"\btalk\s+to\s+(a\s+)?(real\s+)?(person|human|agent|someone|manager)\b|"
    r"\bhuman\s+(agent|support|help|representative|operator)\b|"
    r"\breal\s+person\b|\bconnect\s+me\s+to\s+(a\s+)?(human|person|manager|agent)\b|"
    r"\b(insaan|aadmi|executive|manager|salesperson)\s+se\s+baat\b|"
    r"\bcustomer\s+care\b)",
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
    self_reminder_request: Optional[dict[str, Any]] = None


# Deterministic customer frustration / opt-out signals (English, Hinglish, Hindi)
_FRUSTRATION_PATTERNS = re.compile(
    r"(\bstop\s*(?:messaging|texting|calling|bothering|this)?\b|"
    r"\bdon'?t\s+(?:message|text|contact|bother|ping)\b|"
    r"\bleave\s+me\s+alone\b|\bnot\s+interested\b|\bunsubscribe\b|"
    r"\bwaste\s+of\s+time\b|\bannoying\b|\bfrustrat\w*\b|\bspam\b|\bscam\b|\bfraud\b|"
    r"\b(?:band\s+karo?|mat\s+(?:bhejo|karo|likho)|pareshan|dimag\s+kharab|bakwas|bekar)\b|"
    r"बंद\s*करो|मत\s*भेजो|परेशान\s*मत\s*करो)",
    re.IGNORECASE,
)


def detect_prompt_injection(text: str) -> bool:
    """Return True when customer text contains explicit prompt-override attacks."""
    return bool(_INJECTION_PATTERNS.search(text or ""))


def detect_human_handoff_request(text: str) -> bool:
    """Return True when customer explicitly requests a real human operator."""
    return bool(_HANDOFF_PATTERNS.search(text or ""))


def detect_customer_frustration_or_optout(text: str) -> bool:
    """Return True when customer sounds frustrated, angry, or asks us to stop."""
    return bool(_FRUSTRATION_PATTERNS.search(text or ""))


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
        else "Help customers discover verified properties, estimate EMI, and schedule visits."
    )
    agent_instructions = (
        db_agent.instructions
        if db_agent
        else "Be courteous, concise, and helpful in English or Hinglish."
    )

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
                "I can only assist with authorized business inquiries, property discovery, "
                "EMI estimates, and scheduling appointments. How can I help you today?"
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

    # 3. Deterministic Human Handoff check
    tone_info = voice.style(customer_message, history)
    if voice.IDENTITY.search(customer_message) and not voice.STOP.search(customer_message):
        return AgentExecutionOutcome(
            reply_text=voice.identity(tone_info), intent="AI_IDENTITY", agent_id=agent_id,
            agent_name=agent_name, engine_source="identity_guard",
        )
    if handoff_enabled and detect_human_handoff_request(customer_message) and not voice.STOP.search(customer_message):
        elapsed = int((time.perf_counter() - started) * 1000)
        return AgentExecutionOutcome(
            reply_text=(
                "Certainly! I am connecting you with a human team member now. "
                "Automated replies are paused for this conversation, and our team has "
                "your full chat history to assist you right away."
            ),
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

    # 3a. Graceful De-escalation & Opt-Out Guard (never push or irritate an upset user)
    if voice.STOP.search(customer_message) or detect_customer_frustration_or_optout(customer_message):
        if deal is not None and deal.status in ("pending", "negotiating"):
            deal.status = "paused"
            deal.last_note = "Customer expressed frustration / asked to pause; AI backed off respectfully."
            db.commit()

        apology = ""
        if gemini_provider.is_configured():
            try:
                apology = gemini_provider.generate_response(
                    (
                        "The user appears frustrated, uninterested, or asked to stop receiving messages.\n"
                        f"User Message: {customer_message}\n"
                        "Write a short, sincere, warm 1-2 sentence apology in the EXACT same language & script "
                        "(English, Hinglish, or Hindi Devanagari). Promise to pause automated follow-ups immediately, "
                        "do NOT pitch any product or counter-offer, and leave the door open politely if they ever need help later."
                    ),
                    {"instructions": agent_instructions},
                )
            except Exception:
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

    allowed_tools = _allowed_tools_for_agent(db_agent)
    effective_instructions = agent_instructions
    facts = (customer_profile.get("contact_memory") or {}).get("facts", {})
    comm_guidance = str((customer_profile or {}).get("communication_guidance") or "").strip()
    combined_guidance = " | ".join(
        p for p in [tone_info["human_guidance"], comm_guidance] if p
    )
    effective_instructions = (
        f"{effective_instructions}\n"
        f"Intent & Tone First Protocol: First understand the user's intent and emotional tone ({tone_info['tone']}), "
        f"{voice.POLICY}\n"
        f"Adaptation Guidance: {combined_guidance}"
    ).strip()
    active_task = (customer_profile or {}).get("active_task")
    if active_task and str(active_task).startswith("TASK:"):
        effective_instructions = (
            f"{effective_instructions}\n"
            f"Active Workspace Task for this contact: {active_task[5:].strip()}\n"
            "Politely guide the conversation in the user's language and ask helpful clarifying questions "
            "to complete this task cleanly. If the user declines or says they are busy, respect it immediately."
        ).strip()

    # Check whether the customer explicitly asked to follow up at a later time
    deterministic_followup: Optional[dict[str, Any]] = None
    try:
        from connectors.whatsapp import scheduler as _wa_sched

        if re.search(
            r"\b(remind|call\s+me|msg\s+me|message\s+me|text\s+me|ping\s+me|talk|baad\s+mein|kal|tomorrow|later|busy|after\s+\d+|in\s+\d+|baje|a\.?\s*m\.?|p\.?\s*m\.?)\b",
            customer_message or "",
            re.IGNORECASE,
        ):
            parsed_fu = _wa_sched.parse_schedule_expression(customer_message)
            if parsed_fu:
                deterministic_followup = {
                    "time_expression": customer_message,
                    "reason": "Customer requested follow-up at their preferred time",
                    "parsed": parsed_fu,
                }
    except Exception:
        deterministic_followup = None

    direct = voice.contextual(customer_message, tone_info, facts, history)
    if direct and not deterministic_followup:
        return AgentExecutionOutcome(
            reply_text=direct, intent="CONVERSATION", agent_id=agent_id, agent_name=agent_name,
            engine_source="contextual", duration_ms=int((time.perf_counter() - started) * 1000),
        )

    # 3b. Active Deal Negotiation Loop (deterministic boundary checks + Gemini phrasing)
    if deal is not None and deal.status == "negotiating":
        if db_agent is not None and "deal_negotiator" not in allowed_tools and "negotiation" not in (db_agent.capabilities or []):
            elapsed = int((time.perf_counter() - started) * 1000)
            return AgentExecutionOutcome(
                reply_text=(
                    f"Thanks for your message regarding {deal.title}. "
                    "I am forwarding your inquiry to our deal manager since negotiation isn't enabled on this agent."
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
            self_reminder_request=deterministic_followup,
        )

    # Enforce agent tool capability boundary deterministically before invoking LLM
    rules_provider = ai_provider_registry.get("mock")
    pre_nlu = rules_provider.extract_intent(customer_message, customer_profile)
    pre_intent = str(pre_nlu.get("intent_type") or "GENERAL")
    pre_mapped_tool = INTENT_TO_TOOL.get(pre_intent)
    if db_agent is not None and pre_mapped_tool and pre_mapped_tool not in allowed_tools:
        elapsed = int((time.perf_counter() - started) * 1000)
        return AgentExecutionOutcome(
            reply_text=(
                f"Namaste! Main {agent_name} hoon. ({agent_purpose}) "
                "Yeh specific action mere current permissions mein enabled nahi hai — "
                "kya main aapki general inquiry mein madad karoon ya aapko human specialist se connect karoon?"
            ),
            intent=pre_intent,
            tool_name=pre_mapped_tool,
            tool_input=pre_nlu,
            success=False,
            error_message=f"Tool '{pre_mapped_tool}' is not in agent '{agent_name}' capabilities.",
            duration_ms=elapsed,
            agent_id=db_agent.id,
            agent_name=agent_name,
            engine_source="rules_permission_guard",
        )

    # 4. Try Gemini AI Orchestration if configured
    if gemini_provider.is_configured():
        try:
            plan = gemini_provider.plan_action(
                customer_message=customer_message,
                history=history,
                agent_name=agent_name,
                agent_purpose=agent_purpose,
                agent_instructions=effective_instructions,
                allowed_tools=_tool_descriptions(allowed_tools),
                customer_profile=customer_profile,
            )

            intent = str(plan.get("intent") or "GENERAL").upper()
            escalate = bool(plan.get("escalate_to_human", False))
            escalation_reason = plan.get("escalation_reason")
            if escalate and handoff_enabled:
                elapsed = int((time.perf_counter() - started) * 1000)
                return AgentExecutionOutcome(
                    reply_text=str(
                        plan.get("draft_reply")
                        or "I'm transferring this conversation to a human specialist who can assist further."
                    ),
                    intent="HUMAN_HANDOFF",
                    tool_name="escalate_to_human",
                    tool_output={"reason": escalation_reason},
                    success=True,
                    duration_ms=elapsed,
                    escalate_to_human=True,
                    escalation_reason=str(escalation_reason or "AI escalated to human."),
                    agent_id=db_agent.id if db_agent else None,
                    agent_name=agent_name,
                    engine_source="gemini",
                )

            proposed_tool = plan.get("tool_name")
            tool_params = plan.get("tool_params") or {}

            if proposed_tool:
                # Backend authorization check — never let LLM execute disallowed tools
                if proposed_tool not in allowed_tools:
                    elapsed = int((time.perf_counter() - started) * 1000)
                    logger.warning(
                        "Agent %s attempted unauthorized tool '%s' (allowed=%s)",
                        agent_name,
                        proposed_tool,
                        sorted(allowed_tools),
                    )
                    return AgentExecutionOutcome(
                        reply_text=str(
                            plan.get("draft_reply")
                            or "I don't have permission to perform that action directly, but I can connect you with our team."
                        ),
                        intent=intent,
                        tool_name=proposed_tool,
                        tool_input=tool_params if isinstance(tool_params, dict) else {},
                        success=False,
                        error_message=f"Tool '{proposed_tool}' is not enabled for agent '{agent_name}'.",
                        duration_ms=elapsed,
                        agent_id=db_agent.id if db_agent else None,
                        agent_name=agent_name,
                        engine_source="gemini",
                    )

                tool = tool_registry.get(proposed_tool)
                tool_res: ToolResult = tool.execute(
                    tool_params if isinstance(tool_params, dict) else {},
                    {"customer_profile": customer_profile},
                )
                reply = gemini_provider.synthesize_reply(
                    customer_message=customer_message,
                    agent_name=agent_name,
                    agent_instructions=effective_instructions,
                    tool_name=proposed_tool,
                    tool_success=tool_res.success,
                    tool_output=tool_res.data,
                    tool_error=tool_res.error,
                    communication_guidance=combined_guidance,
                    contact_context={"history": history, "memory": customer_profile.get("contact_memory")},
                )
                elapsed = int((time.perf_counter() - started) * 1000)
                sr_block = plan.get("self_reminder") if isinstance(plan.get("self_reminder"), dict) else None
                self_rem = deterministic_followup
                if not self_rem and sr_block and sr_block.get("needed") and sr_block.get("time_expression"):
                    self_rem = {
                        "time_expression": str(sr_block.get("time_expression")),
                        "reason": str(sr_block.get("reason") or "AI follow-up reminder"),
                    }
                return AgentExecutionOutcome(
                    reply_text=reply,
                    intent=intent,
                    tool_name=proposed_tool,
                    tool_input=tool_params if isinstance(tool_params, dict) else {},
                    tool_output=tool_res.data,
                    success=tool_res.success,
                    error_message=tool_res.error,
                    duration_ms=elapsed,
                    agent_id=db_agent.id if db_agent else None,
                    agent_name=agent_name,
                    engine_source="gemini",
                    self_reminder_request=self_rem,
                )

            draft_reply = str(plan.get("draft_reply") or "").strip()
            if draft_reply:
                elapsed = int((time.perf_counter() - started) * 1000)
                sr_block = plan.get("self_reminder") if isinstance(plan.get("self_reminder"), dict) else None
                self_rem = deterministic_followup
                if not self_rem and sr_block and sr_block.get("needed") and sr_block.get("time_expression"):
                    self_rem = {
                        "time_expression": str(sr_block.get("time_expression")),
                        "reason": str(sr_block.get("reason") or "AI follow-up reminder"),
                    }
                return AgentExecutionOutcome(
                    reply_text=draft_reply,
                    intent=intent,
                    success=True,
                    duration_ms=elapsed,
                    agent_id=db_agent.id if db_agent else None,
                    agent_name=agent_name,
                    engine_source="gemini",
                    self_reminder_request=self_rem,
                )
        except (GeminiUnavailableError, Exception) as exc:
            logger.warning("Gemini unavailable, falling back to rules engine: %s", exc)

    # 5. Deterministic Rules + Tool Engine (Offline / Default / Gemini Fallback)
    rules_provider = ai_provider_registry.get("mock")
    nlu = rules_provider.extract_intent(customer_message, customer_profile)
    intent_type = str(nlu.get("intent_type") or "GENERAL")
    mapped_tool = INTENT_TO_TOOL.get(intent_type)

    # Check if mapped tool is allowed for this workspace agent
    if db_agent is not None and mapped_tool and mapped_tool not in allowed_tools:
        elapsed = int((time.perf_counter() - started) * 1000)
        return AgentExecutionOutcome(
            reply_text=(
                f"Namaste! Main {agent_name} hoon. ({agent_purpose}) "
                "Yeh specific action mere current permissions mein enabled nahi hai — "
                "kya main aapki general inquiry mein madad karoon ya aapko human specialist se connect karoon?"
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
        lead = lead_service.get_lead(LeadId(saved["lead_id"])) if saved.get("lead_id") else None
        if lead and lead.tenant_id == workspace_id:
            profile["lead_id"] = lead.id
        context = AgentContext(
            tenant_id=TenantId(workspace_id), conversation_id=ConversationId(conversation_id),
            customer_profile=profile, conversation_history=history,
            business_context={"last_matched_properties": saved.get("matched_properties", [])},
        )
        response = agent_registry.get(AgentId("agent-sales-001")).process_message(customer_message, context)
        if response.lead_update:
            if profile.get("lead_id"):
                lead_service.update_lead(profile["lead_id"], response.lead_update)
            else:
                saved["lead_id"] = str(lead_service.create_lead(context.tenant_id, response.lead_update).id)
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
            self_reminder_request=deterministic_followup,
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
