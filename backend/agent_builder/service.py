"""Agent Builder service — CRUD, validation, lifecycle, and test preview.

Every query is scoped by the workspace resolved from the authenticated session
(or the demo workspace when authentication is disabled).
"""

from __future__ import annotations

import uuid
from typing import Any, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session as OrmSession

# Ensure the providers are registered even in isolated test processes.
import ai.gemini_provider  # noqa: F401
import ai.mock_provider  # noqa: F401
from agent_builder.catalog import (
    AUTONOMY_BY_ID,
    CAPABILITY_BY_ID,
    CHANNEL_BY_ID,
    INTENT_TO_CAPABILITY,
)
from ai.gemini_provider import gemini_provider
from ai.provider import ai_provider_registry
from db.base import utcnow
from db.models import (
    Agent,
    AgentExecution,
    AgentVersion,
    WhatsAppConnection,
    WhatsAppConversation,
    WhatsAppDeal,
    WhatsAppScheduledTask,
)


class AgentError(Exception):
    status_code = 400
    code = "agent_error"

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class AgentNotFound(AgentError):
    status_code = 404
    code = "agent_not_found"


class AgentConflict(AgentError):
    status_code = 409
    code = "agent_conflict"


class AgentValidationFailed(AgentError):
    status_code = 422
    code = "validation_failed"

    def __init__(self, issues: list[dict[str, str]]) -> None:
        super().__init__("This agent is not ready to publish.")
        self.issues = issues


def _normalise_capabilities(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for raw in values:
        value = (raw or "").strip()
        if value and value not in seen:
            seen.add(value)
            result.append(value)
    return result


def connected_connectors_for_workspace(
    db: Optional[OrmSession], workspace_id: str
) -> set[str]:
    """Return IDs of connectors that are actively connected for this workspace."""
    if db is None:
        return set()
    connected: set[str] = set()
    wa = db.scalar(
        select(WhatsAppConnection).where(
            WhatsAppConnection.workspace_id == workspace_id,
            WhatsAppConnection.status == "connected",
        )
    )
    if wa is not None:
        connected.add("whatsapp")
    return connected


def validate_agent(
    agent: Agent, db: Optional[OrmSession] = None
) -> list[dict[str, str]]:
    """Return machine-readable issues that block publishing."""
    issues: list[dict[str, str]] = []
    connected = connected_connectors_for_workspace(db, agent.workspace_id)

    name = (agent.name or "").strip()
    if len(name) < 2:
        issues.append({"field": "name", "message": "Give the agent a name (2+ characters)."})
    elif len(name) > 80:
        issues.append({"field": "name", "message": "Keep the name under 80 characters."})

    if len((agent.description or "").strip()) < 10:
        issues.append(
            {
                "field": "description",
                "message": "Describe what this agent does (at least 10 characters).",
            }
        )

    if len((agent.purpose or "").strip()) < 10:
        issues.append(
            {
                "field": "purpose",
                "message": "State the agent's job in one line (at least 10 characters).",
            }
        )

    instructions = (agent.instructions or "").strip()
    if len(instructions) < 20:
        issues.append(
            {
                "field": "instructions",
                "message": "Add instructions for tone, boundaries and escalation (20+ characters).",
            }
        )

    capabilities = list(agent.capabilities or [])
    if not capabilities:
        issues.append(
            {
                "field": "capabilities",
                "message": "Enable at least one capability.",
            }
        )
    for capability_id in capabilities:
        entry = CAPABILITY_BY_ID.get(capability_id)
        if entry is None:
            issues.append(
                {
                    "field": "capabilities",
                    "message": f"Unknown capability '{capability_id}'.",
                }
            )
        elif not entry.available and entry.requires_connector not in connected:
            reason = (
                f" requires the {entry.requires_connector} connector"
                if entry.requires_connector
                else " is not available in this release"
            )
            issues.append(
                {
                    "field": "capabilities",
                    "message": f"{entry.label}{reason}.",
                }
            )

    channel = CHANNEL_BY_ID.get(agent.channel)
    if channel is None:
        issues.append({"field": "channel", "message": "Choose a delivery channel."})
    elif not channel.available and channel.requires_connector not in connected:
        issues.append(
            {
                "field": "channel",
                "message": (
                    f"{channel.label} requires the {channel.requires_connector} "
                    "connector, which is not connected yet."
                ),
            }
        )

    autonomy = AUTONOMY_BY_ID.get(agent.autonomy)
    if autonomy is None:
        issues.append({"field": "autonomy", "message": "Choose an autonomy level."})
    elif not autonomy.available:
        issues.append(
            {
                "field": "autonomy",
                "message": f"{autonomy.label} is not available yet.",
            }
        )

    return issues


def _get_agent_or_404(
    db: OrmSession, *, workspace_id: str, agent_id: str
) -> Agent:
    agent = db.scalar(
        select(Agent).where(
            Agent.id == agent_id,
            Agent.workspace_id == workspace_id,
        )
    )
    if agent is None:
        raise AgentNotFound("Agent not found.")
    return agent


def list_agents(db: OrmSession, *, workspace_id: str) -> list[Agent]:
    return list(
        db.scalars(
            select(Agent)
            .where(Agent.workspace_id == workspace_id)
            .order_by(Agent.updated_at.desc(), Agent.created_at.desc())
        )
    )


def get_agent(db: OrmSession, *, workspace_id: str, agent_id: str) -> Agent:
    return _get_agent_or_404(db, workspace_id=workspace_id, agent_id=agent_id)


def _ensure_name_available(
    db: OrmSession,
    *,
    workspace_id: str,
    name: str,
    exclude_id: Optional[str] = None,
) -> None:
    query = select(Agent).where(
        Agent.workspace_id == workspace_id,
        func.lower(Agent.name) == name.lower(),
    )
    if exclude_id:
        query = query.where(Agent.id != exclude_id)
    if db.scalar(query) is not None:
        raise AgentConflict(f"An agent named '{name}' already exists in this workspace.")


def create_agent(
    db: OrmSession,
    *,
    workspace_id: str,
    created_by: Optional[str],
    name: str,
    description: str,
    purpose: str,
    instructions: str,
    capabilities: list[str],
    channel: str,
    autonomy: str,
) -> Agent:
    clean_name = name.strip()
    _ensure_name_available(db, workspace_id=workspace_id, name=clean_name)

    agent = Agent(
        id=f"ag_{uuid.uuid4().hex[:16]}",
        workspace_id=workspace_id,
        name=clean_name,
        description=description.strip(),
        purpose=purpose.strip(),
        instructions=instructions.strip(),
        capabilities=_normalise_capabilities(capabilities),
        channel=channel.strip(),
        autonomy=autonomy.strip(),
        status="draft",
        version=0,
        validation_issues=[],
        created_by=created_by,
    )
    agent.validation_issues = validate_agent(agent, db=db)
    db.add(agent)
    db.commit()
    db.refresh(agent)
    return agent


def update_agent(
    db: OrmSession,
    *,
    workspace_id: str,
    agent_id: str,
    changes: dict[str, Any],
) -> Agent:
    agent = _get_agent_or_404(db, workspace_id=workspace_id, agent_id=agent_id)
    if agent.status == "active":
        raise AgentConflict("Pause this agent before editing it.")

    if "name" in changes and changes["name"] is not None:
        new_name = str(changes["name"]).strip()
        _ensure_name_available(
            db,
            workspace_id=workspace_id,
            name=new_name,
            exclude_id=agent.id,
        )
        agent.name = new_name

    for field in ("description", "purpose", "instructions"):
        if field in changes and changes[field] is not None:
            setattr(agent, field, str(changes[field]).strip())

    if "capabilities" in changes and changes["capabilities"] is not None:
        agent.capabilities = _normalise_capabilities(list(changes["capabilities"]))
    if "channel" in changes and changes["channel"] is not None:
        agent.channel = str(changes["channel"]).strip()
    if "autonomy" in changes and changes["autonomy"] is not None:
        agent.autonomy = str(changes["autonomy"]).strip()

    agent.validation_issues = validate_agent(agent, db=db)
    db.commit()
    db.refresh(agent)
    return agent


def delete_agent(db: OrmSession, *, workspace_id: str, agent_id: str) -> None:
    from sqlalchemy import update

    agent = _get_agent_or_404(db, workspace_id=workspace_id, agent_id=agent_id)
    if agent.status == "active":
        raise AgentConflict("Pause this agent before deleting it.")
    # Detach optional foreign keys cleanly on databases (like SQL Server) where
    # multiple ON DELETE SET NULL paths from workspaces/agents are disallowed.
    for model in (
        WhatsAppConnection,
        WhatsAppConversation,
        AgentExecution,
        WhatsAppDeal,
        WhatsAppScheduledTask,
    ):
        db.execute(
            update(model)
            .where(model.workspace_id == workspace_id, model.agent_id == agent.id)
            .values(agent_id=None)
        )
    db.delete(agent)
    db.commit()


def publish_agent(
    db: OrmSession,
    *,
    workspace_id: str,
    agent_id: str,
    published_by: Optional[str],
) -> Agent:
    from core.kill_switch import is_kill_switch_active

    if is_kill_switch_active(db, workspace_id):
        raise AgentConflict(
            "AI Kill Switch is currently active — deactivate it before publishing or activating agents."
        )
    agent = _get_agent_or_404(db, workspace_id=workspace_id, agent_id=agent_id)
    if agent.status == "active":
        raise AgentConflict("This agent is already active.")

    issues = validate_agent(agent, db=db)
    agent.validation_issues = issues
    if issues:
        db.commit()
        raise AgentValidationFailed(issues)

    next_version = agent.version + 1
    snapshot = {
        "name": agent.name,
        "description": agent.description,
        "purpose": agent.purpose,
        "instructions": agent.instructions,
        "capabilities": list(agent.capabilities),
        "channel": agent.channel,
        "autonomy": agent.autonomy,
        "version": next_version,
        "status": "active",
    }
    db.add(
        AgentVersion(
            id=uuid.uuid4().hex,
            agent_id=agent.id,
            version=next_version,
            snapshot=snapshot,
            created_by=published_by,
        )
    )
    agent.version = next_version
    agent.status = "active"
    agent.published_at = utcnow()
    agent.validation_issues = []
    db.commit()
    db.refresh(agent)
    return agent


def pause_agent(db: OrmSession, *, workspace_id: str, agent_id: str) -> Agent:
    agent = _get_agent_or_404(db, workspace_id=workspace_id, agent_id=agent_id)
    if agent.status != "active":
        raise AgentConflict("Only an active agent can be paused.")
    agent.status = "paused"
    db.commit()
    db.refresh(agent)
    return agent


def duplicate_agent(
    db: OrmSession,
    *,
    workspace_id: str,
    agent_id: str,
    created_by: Optional[str],
) -> Agent:
    source = _get_agent_or_404(db, workspace_id=workspace_id, agent_id=agent_id)

    base = f"Copy of {source.name}"[:110]
    candidate = base
    suffix = 2
    while db.scalar(
        select(Agent).where(
            Agent.workspace_id == workspace_id,
            func.lower(Agent.name) == candidate.lower(),
        )
    ) is not None:
        candidate = f"{base} ({suffix})"
        suffix += 1

    copy = Agent(
        id=f"ag_{uuid.uuid4().hex[:16]}",
        workspace_id=workspace_id,
        name=candidate,
        description=source.description,
        purpose=source.purpose,
        instructions=source.instructions,
        capabilities=list(source.capabilities or []),
        channel=source.channel,
        autonomy=source.autonomy,
        status="draft",
        version=0,
        validation_issues=[],
        created_by=created_by,
    )
    copy.validation_issues = validate_agent(copy, db=db)
    db.add(copy)
    db.commit()
    db.refresh(copy)
    return copy


def list_versions(
    db: OrmSession, *, workspace_id: str, agent_id: str
) -> list[AgentVersion]:
    _get_agent_or_404(db, workspace_id=workspace_id, agent_id=agent_id)
    return list(
        db.scalars(
            select(AgentVersion)
            .where(AgentVersion.agent_id == agent_id)
            .order_by(AgentVersion.version.desc())
        )
    )


def test_agent(agent: Agent, *, message: str) -> dict[str, Any]:
    """Run intent extraction + capability routing, using live Gemini when configured.

    Falls back to PONDO's deterministic rules engine when no LLM key is set.
    """
    rules_provider = ai_provider_registry.get("mock")
    intent = rules_provider.extract_intent(
        message,
        {
            "workspace_id": agent.workspace_id,
            "capabilities": list(agent.capabilities or []),
        },
    )
    intent_type = str(intent.get("intent_type") or "GENERAL")
    capability_id = INTENT_TO_CAPABILITY.get(intent_type, "general_chat")
    entry = CAPABILITY_BY_ID.get(capability_id)
    enabled = capability_id in (agent.capabilities or [])
    available = bool(entry and entry.available)

    source = "rules"
    response_preview: Optional[str] = None
    notes: list[str] = []

    if gemini_provider.is_configured():
        try:
            response_preview = gemini_provider.generate_response(
                (
                    f"Agent Name: {agent.name}\n"
                    f"Purpose: {agent.purpose}\n"
                    f"Enabled Capabilities: {', '.join(agent.capabilities or [])}\n"
                    f"User Test Message: {message}\n\n"
                    "Generate a realistic, concise preview reply matching this agent's "
                    "instructions and capabilities."
                ),
                {"instructions": agent.instructions},
            )
            from ai import grounding
            from ai.tone import detect_user_tone
            ok, reason = grounding.validate_ai_reply(
                response_preview,
                customer_message=message,
                verified_context=f"Agent={agent.name}; Purpose={agent.purpose}; Capabilities={agent.capabilities}",
                allow_booking=False,
                allow_schedule=False,
                allow_handoff=False,
            )
            if not ok:
                response_preview = grounding.safe_abstention(detect_user_tone(message), reason)
                notes.append(f"Grounding guard replaced unverified Gemini claim ({reason}).")
            source = "gemini"
            notes.append(f"Live preview generated via Gemini ({gemini_provider.model_name}).")
        except Exception as exc:
            notes.append(f"Gemini unavailable ({exc}); fell back to rules engine.")

    if source == "rules":
        notes.append("Preview uses PONDO's built-in rules engine — no LLM is configured.")

    if entry is not None and not enabled:
        notes.append(
            f"This agent has not enabled {entry.label}; the runtime would fall "
            "back to Business Q&A."
        )
    if entry is not None and not entry.available:
        notes.append(
            f"{entry.label} needs the {entry.requires_connector} connector, "
            "which is not connected."
        )
    if source == "rules":
        notes.append(
            "A live conversational reply requires a configured LLM provider (Phase 7)."
        )

    return {
        "source": source,
        "intent": intent_type,
        "entities": {
            "location": intent.get("location"),
            "bhk": intent.get("bhk"),
            "budget_lakhs": intent.get("budget_lakhs"),
            "financing": intent.get("financing"),
        },
        "matched_capability": capability_id,
        "capability_enabled": enabled,
        "capability_available": available,
        "tool_available": enabled and available,
        "notes": notes,
        "response_preview": response_preview,
    }
