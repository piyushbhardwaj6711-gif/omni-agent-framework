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
from application.conversation_service import conversation_service
from core.types import AgentId, ConversationId, TenantId
from db.models import Agent as DbAgent

logger = logging.getLogger(__name__)

# Map Agent Builder capability IDs -> executable ToolRegistry names
CAPABILITY_TO_TOOL: dict[str, str] = {
    "property_search": "property_search",
    "emi_calculator": "emi_calculator",
    "lead_scoring": "lead_scorer",
    "site_visit_booking": "site_visit_booker",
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


def detect_prompt_injection(text: str) -> bool:
    """Return True when customer text contains explicit prompt-override attacks."""
    return bool(_INJECTION_PATTERNS.search(text or ""))


def detect_human_handoff_request(text: str) -> bool:
    """Return True when customer explicitly requests a real human operator."""
    return bool(_HANDOFF_PATTERNS.search(text or ""))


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
) -> AgentExecutionOutcome:
    """Process an inbound WhatsApp message via the workspace's AI agent safely."""
    started = time.perf_counter()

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
    if handoff_enabled and detect_human_handoff_request(customer_message):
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

    allowed_tools = _allowed_tools_for_agent(db_agent)

    # 4. Try Gemini AI Orchestration if configured
    if gemini_provider.is_configured():
        try:
            plan = gemini_provider.plan_action(
                customer_message=customer_message,
                history=history,
                agent_name=agent_name,
                agent_purpose=agent_purpose,
                agent_instructions=agent_instructions,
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
                    agent_instructions=agent_instructions,
                    tool_name=proposed_tool,
                    tool_success=tool_res.success,
                    tool_output=tool_res.data,
                    tool_error=tool_res.error,
                )
                elapsed = int((time.perf_counter() - started) * 1000)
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
                )

            draft_reply = str(plan.get("draft_reply") or "").strip()
            if draft_reply:
                elapsed = int((time.perf_counter() - started) * 1000)
                return AgentExecutionOutcome(
                    reply_text=draft_reply,
                    intent=intent,
                    success=True,
                    duration_ms=elapsed,
                    agent_id=db_agent.id if db_agent else None,
                    agent_name=agent_name,
                    engine_source="gemini",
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

    # Delegate to SalesAgent / ConversationService pipeline cleanly
    try:
        conv_id_obj = ConversationId(conversation_id)
        if conversation_service.get_conversation(conv_id_obj) is None:
            # Hydrate an in-memory session synced to the persisted conversation ID
            conv_obj = conversation_service.start_conversation(
                tenant_id=TenantId(workspace_id)
            )
            # Re-key to match the WhatsAppConversation ID so history stays aligned
            conversation_service._conversations[conv_id_obj] = conv_obj
            conversation_service._context_store[conv_id_obj] = {
                "customer_profile": dict(customer_profile),
                "matched_properties": [],
            }

        agent_result = conversation_service.process_message(
            conversation_id=conv_id_obj,
            message_text=customer_message,
        )
        resp_dict = agent_result.get("agent_response", {})
        reply_text = (
            resp_dict.get("message")
            or agent_result.get("message")
            or "Namaste! Main aapki inquiry par kaam kar raha hoon."
        )
        actions = resp_dict.get("actions_taken") or []
        elapsed = int((time.perf_counter() - started) * 1000)
        return AgentExecutionOutcome(
            reply_text=reply_text,
            intent=intent_type,
            tool_name=mapped_tool or (actions[0] if actions else None),
            tool_input=nlu,
            tool_output={
                "actions_taken": actions,
                "properties_count": len(resp_dict.get("properties") or []),
                "lead_updated": bool(resp_dict.get("lead_update")),
            },
            success=True,
            duration_ms=elapsed,
            agent_id=db_agent.id if db_agent else None,
            agent_name=agent_name,
            engine_source="rules",
        )
    except Exception as exc:
        elapsed = int((time.perf_counter() - started) * 1000)
        logger.error("Agent execution failed cleanly: %s", exc)
        return AgentExecutionOutcome(
            reply_text=(
                "Namaste! Mujhe aapka message mil gaya hai. Hamare team executive "
                "aapse jald sampark karenge."
            ),
            intent=intent_type,
            tool_name=mapped_tool,
            success=False,
            error_message=str(exc)[:400],
            duration_ms=elapsed,
            agent_id=db_agent.id if db_agent else None,
            agent_name=agent_name,
            engine_source="fallback",
        )
