"""WhatsApp Inbox Service — Conversation listing, message history, customer management.

Provides the backend for the 3-panel inbox UI: conversation list (left),
message history (center), and customer context (right).
"""

from __future__ import annotations

import uuid
import logging
from .restrictions import contact_block
from typing import Any, Optional

from sqlalchemy import func, select, or_, desc, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from db.base import utcnow
from db.models import (
    Agent,
    WhatsAppConnection,
    WhatsAppConversation,
    WhatsAppCustomer,
    WhatsAppMessage,
    AgentExecution,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

def _conv_to_dict(
    conv: WhatsAppConversation,
    customer: Optional[WhatsAppCustomer] = None,
    agent_name: Optional[str] = None,
    holds: Optional[list[str]] = None,
) -> dict[str, Any]:
    """Serialize a conversation for the inbox API."""
    if holds is None and customer:
        from sqlalchemy.orm import object_session
        from .reviews import stopped
        session = object_session(customer)
        if session is not None:
            holds = ["Opted out"] if stopped(session, customer) else []

    return {
        "id": conv.id,
        "workspace_id": conv.workspace_id,
        "customer_id": conv.customer_id,
        "customer_name": customer.name if customer else "",
        "customer_phone": customer.phone if customer else "",
        "opted_out": "Opted out" in holds if holds is not None else None,
        "unknown_delivery": bool(customer and customer.unknown_delivery_id),
        "agent_id": conv.agent_id,
        "agent_name": agent_name or ("PONDO AI Sales Agent" if not conv.agent_id else ""),
        "status": conv.status,
        "handler_type": conv.handler_type,
        "handled_by_user_id": conv.handled_by_user_id,
        "subject": conv.subject,
        "unread_count": conv.unread_count,
        "message_count": conv.message_count,
        "last_message_preview": conv.last_message_preview,
        "last_message_at": conv.last_message_at.isoformat() if conv.last_message_at else None,
        "created_at": conv.created_at.isoformat() if conv.created_at else None,
        "updated_at": conv.updated_at.isoformat() if conv.updated_at else None,
    }


def _msg_to_dict(msg: WhatsAppMessage) -> dict[str, Any]:
    """Serialize a WhatsApp message."""
    extra = msg.extra_data or {}
    return {
        "id": msg.id,
        "direction": msg.direction,
        "from_phone": msg.from_phone,
        "to_phone": msg.to_phone,
        "message_type": msg.message_type,
        "body": msg.body,
        "status": "unknown" if (msg.extra_data or {}).get("delivery_state") == "UNKNOWN" else msg.status,
        "delivery_state": (msg.extra_data or {}).get("delivery_state", msg.status),
        "error_code": msg.error_code,
        "error_message": msg.error_message,
        "sender_type": extra.get("sender_type") or ("customer" if msg.direction == "inbound" else "ai"),
        "agent_name": extra.get("agent_name"),
        "conversation_id": msg.conversation_id,
        "created_at": msg.created_at.isoformat() if msg.created_at else None,
    }


def _customer_to_dict(cust: WhatsAppCustomer) -> dict[str, Any]:
    """Serialize a WhatsApp customer."""
    return {
        "id": cust.id,
        "phone": cust.phone,
        "name": cust.name,
        "profile_name": cust.profile_name,
        "email": cust.email,
        "notes": cust.notes,
        "tags": cust.tags,
        "first_seen_at": cust.first_seen_at.isoformat() if cust.first_seen_at else None,
        "last_seen_at": cust.last_seen_at.isoformat() if cust.last_seen_at else None,
    }


# ---------------------------------------------------------------------------
# Conversation queries
# ---------------------------------------------------------------------------


def list_conversations(
    db: Session,
    workspace_id: str,
    *,
    status_filter: Optional[str] = None,
    handler_filter: Optional[str] = None,
    unread_only: bool = False,
    search_query: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """List conversations for the inbox with filters and search."""
    query = (
        select(WhatsAppConversation)
        .where(WhatsAppConversation.workspace_id == workspace_id)
    )

    if status_filter and status_filter != "all":
        query = query.where(WhatsAppConversation.status == status_filter)
    if handler_filter and handler_filter != "all":
        query = query.where(WhatsAppConversation.handler_type == handler_filter)
    if unread_only:
        query = query.where(WhatsAppConversation.unread_count > 0)

    # For search, join with customer to search by name or phone
    if search_query:
        q_clean = search_query.strip()[:100]
        query = query.join(
            WhatsAppCustomer,
            (WhatsAppConversation.customer_id == WhatsAppCustomer.id)
            & (WhatsAppCustomer.workspace_id == workspace_id),
        ).where(
            or_(
                WhatsAppCustomer.name.icontains(q_clean, autoescape=True),
                WhatsAppCustomer.phone.icontains(q_clean, autoescape=True),
                WhatsAppConversation.last_message_preview.icontains(q_clean, autoescape=True),
            )
        )

    # Count total
    count_query = select(func.count()).select_from(query.subquery())
    total = db.scalar(count_query) or 0

    # Fetch paginated and sorted by last message
    conversations = list(
        db.scalars(
            query.order_by(
                desc(WhatsAppConversation.last_message_at),
                desc(WhatsAppConversation.created_at),
            )
            .limit(limit)
            .offset(offset)
        )
    )

    # Batch-load customers & agents for all conversations
    customer_ids = list({c.customer_id for c in conversations})
    customers_map: dict[str, WhatsAppCustomer] = {}
    if customer_ids:
        for cust in db.scalars(
            select(WhatsAppCustomer).where(
                WhatsAppCustomer.id.in_(customer_ids),
                WhatsAppCustomer.workspace_id == workspace_id,
            )
        ):
            customers_map[cust.id] = cust

    agent_ids = list({c.agent_id for c in conversations if c.agent_id})
    agents_map: dict[str, str] = {}
    if agent_ids:
        for ag in db.scalars(
            select(Agent).where(Agent.id.in_(agent_ids), Agent.workspace_id == workspace_id)
        ):
            agents_map[ag.id] = ag.name

    from application.lead_summary import restrictions, phone_key
    phones = {cid: phone_key(c.phone) for cid,c in customers_map.items()}
    holds, _ = restrictions(db, workspace_id, set(phones.values()))
    return {
        "conversations": [
            _conv_to_dict(
                c,
                customers_map.get(c.customer_id),
                agents_map.get(c.agent_id) if c.agent_id else None,
                holds.get(phones.get(c.customer_id)),
            )
            for c in conversations
        ],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


def get_conversation(
    db: Session, workspace_id: str, conversation_id: str
) -> Optional[dict[str, Any]]:
    """Get a single conversation with customer data."""
    conv = db.scalar(
        select(WhatsAppConversation).where(
            WhatsAppConversation.id == conversation_id,
            WhatsAppConversation.workspace_id == workspace_id,
        )
    )
    if conv is None:
        return None

    customer = db.scalar(select(WhatsAppCustomer).filter_by(id=conv.customer_id, workspace_id=workspace_id))
    agent = db.scalar(select(Agent).filter_by(id=conv.agent_id, workspace_id=workspace_id)) if conv.agent_id else None
    data = _conv_to_dict(conv, customer, agent.name if agent else None)
    from . import deals
    data["active_deal"] = deals.get_deal_summary_for_conversation(db, workspace_id, conversation_id)
    return data


def assign_conversation_agent(
    db: Session, workspace_id: str, conversation_id: str, agent_id: Optional[str]
) -> Optional[dict[str, Any]]:
    """Assign or clear the AI agent bound to a specific conversation."""
    conv = db.scalar(
        select(WhatsAppConversation).where(
            WhatsAppConversation.id == conversation_id,
            WhatsAppConversation.workspace_id == workspace_id,
        )
    )
    if conv is None:
        return None

    agent_name: Optional[str] = None
    if agent_id:
        agent = db.scalar(
            select(Agent).where(Agent.id == agent_id, Agent.workspace_id == workspace_id)
        )
        if agent is None:
            return None
        conv.agent_id = agent.id
        agent_name = agent.name
    else:
        conv.agent_id = None

    conv.updated_at = utcnow()
    db.commit()
    db.refresh(conv)

    customer = db.scalar(select(WhatsAppCustomer).filter_by(id=conv.customer_id, workspace_id=workspace_id))
    return _conv_to_dict(conv, customer, agent_name)


def get_conversation_messages(
    db: Session,
    workspace_id: str,
    conversation_id: str,
    *,
    limit: int = 100,
    before: Optional[str] = None,
) -> dict[str, Any]:
    """Get messages for a conversation, paginated."""
    query = (
        select(WhatsAppMessage)
        .where(
            WhatsAppMessage.workspace_id == workspace_id,
            WhatsAppMessage.conversation_id == conversation_id,
        )
    )

    if before:
        cursor = db.scalar(query.where(WhatsAppMessage.id == before))
        if cursor:
            query = query.where((WhatsAppMessage.created_at < cursor.created_at) |
                                ((WhatsAppMessage.created_at == cursor.created_at) & (WhatsAppMessage.id < before)))
    messages = list(db.scalars(query.order_by(
        WhatsAppMessage.created_at.desc(), WhatsAppMessage.id.desc()
    ).limit(limit)))
    messages.reverse()

    return {
        "messages": [_msg_to_dict(m) for m in messages],
        "count": len(messages),
    }


def get_customer(
    db: Session, workspace_id: str, customer_id: str
) -> Optional[dict[str, Any]]:
    """Get customer details with conversation history."""
    customer = db.scalar(
        select(WhatsAppCustomer).where(
            WhatsAppCustomer.id == customer_id,
            WhatsAppCustomer.workspace_id == workspace_id,
        )
    )
    if customer is None:
        return None

    # Get conversation count
    conv_count = db.scalar(
        select(func.count()).where(
            WhatsAppConversation.customer_id == customer_id,
            WhatsAppConversation.workspace_id == workspace_id,
        )
    ) or 0

    # Get total messages
    msg_count = db.scalar(
        select(func.count()).where(
            WhatsAppMessage.workspace_id == workspace_id,
            WhatsAppMessage.conversation_id.in_(
                select(WhatsAppConversation.id).where(
                    WhatsAppConversation.customer_id == customer_id,
                    WhatsAppConversation.workspace_id == workspace_id,
                )
            ),
        )
    ) or 0

    result = _customer_to_dict(customer)
    result["conversation_count"] = conv_count
    result["total_messages"] = msg_count
    return result


def update_customer(
    db: Session, workspace_id: str, customer_id: str, updates: dict[str, Any]
) -> Optional[dict[str, Any]]:
    """Update customer metadata (name, notes, tags)."""
    customer = db.scalar(
        select(WhatsAppCustomer).where(
            WhatsAppCustomer.id == customer_id,
            WhatsAppCustomer.workspace_id == workspace_id,
        )
    )
    if customer is None:
        return None

    if "name" in updates:
        customer.name = str(updates["name"]).strip()
    if "notes" in updates:
        customer.notes = str(updates["notes"]).strip()
    if "tags" in updates:
        customer.tags = list(updates["tags"])
    if "email" in updates:
        customer.email = str(updates["email"]).strip() or None

    db.commit()
    db.refresh(customer)
    return _customer_to_dict(customer)


# ---------------------------------------------------------------------------
# Customer/Conversation resolution for inbound messages
# ---------------------------------------------------------------------------


def normalize_phone_digits(phone: str) -> str:
    """Canonicalize a stored phone or phone-addressed WhatsApp JID."""
    from .phones import stored_phone
    raw = str(phone or "").strip()
    if raw.endswith("@s.whatsapp.net"):
        raw = raw.split("@", 1)[0].split(":", 1)[0]
    return stored_phone(raw)[1:]


def get_or_create_customer(
    db: Session, workspace_id: str, phone: str, name: str = ""
) -> WhatsAppCustomer:
    """Find or create a single customer per canonical phone number within a workspace."""
    canonical = normalize_phone_digits(phone)
    candidates = [canonical, "+" + canonical, phone.strip()]

    customer = db.scalar(
        select(WhatsAppCustomer).where(
            WhatsAppCustomer.workspace_id == workspace_id,
            WhatsAppCustomer.phone.in_(candidates),
        )
    )
    if customer is not None:
        customer.last_seen_at = utcnow()
        if canonical and customer.phone != canonical:
            # Keep canonical format cleanly unless it would collide
            existing_canon = db.scalar(
                select(WhatsAppCustomer).where(
                    WhatsAppCustomer.workspace_id == workspace_id,
                    WhatsAppCustomer.phone == canonical,
                    WhatsAppCustomer.id != customer.id,
                )
            )
            if existing_canon is None:
                customer.phone = canonical
        if name and (not customer.name or customer.name.startswith("WhatsApp ")):
            customer.name = name
        db.commit()
        return customer

    customer = WhatsAppCustomer(
        id=f"wcust-{uuid.uuid4().hex[:12]}",
        workspace_id=workspace_id,
        phone=canonical,
        name=name or f"WhatsApp {canonical[-4:]}",
        first_seen_at=utcnow(),
        last_seen_at=utcnow(),
    )
    db.add(customer)
    try:
        db.commit()
    except IntegrityError:
        # An inbound webhook can win the same workspace/phone insert during outreach.
        db.rollback()
        winner = db.scalar(select(WhatsAppCustomer).filter_by(workspace_id=workspace_id, phone=canonical))
        if winner is None:
            raise
        return winner
    db.refresh(customer)
    return customer


def get_or_create_conversation(
    db: Session,
    workspace_id: str,
    connection_id: str,
    customer_id: str,
    agent_id: Optional[str] = None,
    *, reopen: bool = True,
) -> WhatsAppConversation:
    """Enforce strictly ONE WhatsApp conversation per customer/number within a workspace."""
    lookup = (
        select(WhatsAppConversation)
        .where(
            WhatsAppConversation.workspace_id == workspace_id,
            WhatsAppConversation.customer_id == customer_id,
        )
        .order_by(desc(WhatsAppConversation.updated_at), desc(WhatsAppConversation.created_at))
    )
    conv = db.scalar(lookup)
    if conv is None:
        # Lock the existing parent, not the missing thread. Two first messages
        # can both observe no conversation before one transaction inserts it.
        if not db.execute(update(WhatsAppCustomer).where(
                WhatsAppCustomer.id == customer_id, WhatsAppCustomer.workspace_id == workspace_id
        ).values(last_seen_at=WhatsAppCustomer.last_seen_at)).rowcount:
            raise ValueError("Contact does not belong to this workspace.")
        conv = db.scalar(lookup)
    if conv is not None:
        changed = False
        if connection_id and conv.connection_id != connection_id:
            conv.connection_id = connection_id
            changed = True
        if reopen and conv.status == "closed" and not conv.operator_message_id:
            conv.status = "active"
            conv.handler_type = "ai"
            changed = True
        if changed:
            conv.updated_at = utcnow()
            db.commit()
        return conv

    conv = WhatsAppConversation(
        id=f"wconv-{uuid.uuid4().hex[:12]}",
        workspace_id=workspace_id,
        connection_id=connection_id,
        customer_id=customer_id,
        agent_id=agent_id,
        status="active",
        handler_type="ai",
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return conv


def update_conversation_on_message(
    db: Session, conv: WhatsAppConversation, msg: WhatsAppMessage, *, commit: bool = True
) -> None:
    """Update conversation metadata after a new message."""
    conv.message_count = (conv.message_count or 0) + 1
    preview = (msg.body or "")[:255]
    conv.last_message_preview = preview
    conv.last_message_at = msg.created_at or utcnow()
    if msg.direction == "inbound":
        conv.unread_count = (conv.unread_count or 0) + 1
    conv.updated_at = utcnow()
    if commit:
        db.commit()


def mark_conversation_read(
    db: Session, workspace_id: str, conversation_id: str
) -> bool:
    """Mark all messages in a conversation as read."""
    conv = db.scalar(
        select(WhatsAppConversation).where(
            WhatsAppConversation.id == conversation_id,
            WhatsAppConversation.workspace_id == workspace_id,
        )
    )
    if conv is None:
        return False
    conv.unread_count = 0
    conv.updated_at = utcnow()
    db.commit()
    return True


# ---------------------------------------------------------------------------
# Human Handoff
# ---------------------------------------------------------------------------


def handoff_to_human(
    db: Session, workspace_id: str, conversation_id: str, user_id: str
) -> Optional[dict[str, Any]]:
    """Transfer a conversation to a human operator — pause AI."""
    conv = db.scalar(
        select(WhatsAppConversation).where(
            WhatsAppConversation.id == conversation_id,
            WhatsAppConversation.workspace_id == workspace_id,
        )
    )
    if conv is None:
        return None

    from .reviews import lock_contact
    customer=db.scalar(select(WhatsAppCustomer).filter_by(workspace_id=workspace_id,id=conv.customer_id))
    if customer is None:
        return None
    lock_contact(db,customer)
    db.refresh(conv)
    conv.handler_type = "human"
    conv.status = "human_handling"
    conv.handled_by_user_id = user_id
    conv.updated_at = utcnow()
    db.commit()
    db.refresh(conv)

    customer = db.scalar(select(WhatsAppCustomer).filter_by(id=conv.customer_id, workspace_id=workspace_id))
    agent = db.scalar(select(Agent).filter_by(id=conv.agent_id, workspace_id=workspace_id)) if conv.agent_id else None
    data = _conv_to_dict(conv, customer, agent.name if agent else None)
    from . import deals
    data["active_deal"] = deals.get_deal_summary_for_conversation(db, workspace_id, conversation_id)
    return data


def handoff_to_ai(
    db: Session, workspace_id: str, conversation_id: str
) -> Optional[dict[str, Any]]:
    """Return a conversation to AI handling — resume AI."""
    conv = db.scalar(
        select(WhatsAppConversation).where(
            WhatsAppConversation.id == conversation_id,
            WhatsAppConversation.workspace_id == workspace_id,
        )
    )
    if conv is None:
        return None

    from . import reviews
    customer = db.scalar(select(WhatsAppCustomer).filter_by(id=conv.customer_id, workspace_id=workspace_id))
    if not customer or customer.workspace_id != workspace_id:
        return None
    reviews.lock_contact(db, customer)
    db.refresh(conv)
    if block := contact_block(db, customer):
        raise ValueError(block)
    if conv.operator_message_id:
        raise ValueError("Answer the customer's pending question in this chat before resuming AI.")
    conv.handler_type = "ai"
    conv.status = "active"
    conv.handled_by_user_id = None
    conv.updated_at = utcnow()
    db.commit()
    db.refresh(conv)

    customer = db.scalar(select(WhatsAppCustomer).filter_by(id=conv.customer_id, workspace_id=workspace_id))
    agent = db.scalar(select(Agent).filter_by(id=conv.agent_id, workspace_id=workspace_id)) if conv.agent_id else None
    data = _conv_to_dict(conv, customer, agent.name if agent else None)
    from . import deals
    data["active_deal"] = deals.get_deal_summary_for_conversation(db, workspace_id, conversation_id)
    return data


def pause_ai_conversation(
    db: Session, workspace_id: str, conversation_id: str
) -> Optional[dict[str, Any]]:
    """Pause automated AI replies on this conversation without closing it."""
    conv = db.scalar(
        select(WhatsAppConversation).where(
            WhatsAppConversation.id == conversation_id,
            WhatsAppConversation.workspace_id == workspace_id,
        )
    )
    if conv is None:
        return None

    conv.handler_type = "paused"
    conv.status = "paused"
    conv.updated_at = utcnow()
    db.commit()
    db.refresh(conv)

    customer = db.scalar(select(WhatsAppCustomer).filter_by(id=conv.customer_id, workspace_id=workspace_id))
    agent = db.scalar(select(Agent).filter_by(id=conv.agent_id, workspace_id=workspace_id)) if conv.agent_id else None
    data = _conv_to_dict(conv, customer, agent.name if agent else None)
    from . import deals
    data["active_deal"] = deals.get_deal_summary_for_conversation(db, workspace_id, conversation_id)
    return data


def close_conversation(
    db: Session, workspace_id: str, conversation_id: str
) -> Optional[dict[str, Any]]:
    """Close a conversation."""
    conv = db.scalar(
        select(WhatsAppConversation).where(
            WhatsAppConversation.id == conversation_id,
            WhatsAppConversation.workspace_id == workspace_id,
        )
    )
    if conv is None:
        return None

    conv.status = "closed"
    conv.handler_type = "paused"
    conv.updated_at = utcnow()
    db.commit()
    db.refresh(conv)

    customer = db.scalar(select(WhatsAppCustomer).filter_by(id=conv.customer_id, workspace_id=workspace_id))
    agent = db.scalar(select(Agent).filter_by(id=conv.agent_id, workspace_id=workspace_id)) if conv.agent_id else None
    data = _conv_to_dict(conv, customer, agent.name if agent else None)
    from . import deals
    data["active_deal"] = deals.get_deal_summary_for_conversation(db, workspace_id, conversation_id)
    return data


def is_human_handled(db: Session, conversation_id: str, workspace_id: str) -> bool:
    """Check if conversation is currently handled by a human (AI should not respond)."""
    conv = db.scalar(
        select(WhatsAppConversation).filter_by(id=conversation_id, workspace_id=workspace_id)
    )
    if conv is None:
        return True
    return bool(conv.operator_message_id) or conv.handler_type == "human" or conv.status in ("human_handling", "paused", "closed")


# ---------------------------------------------------------------------------
# Agent Execution Logging
# ---------------------------------------------------------------------------


def log_agent_execution(
    db: Session,
    *,
    workspace_id: str,
    conversation_id: str,
    agent_id: Optional[str],
    trigger_message_id: str,
    tool_name: Optional[str] = None,
    intent: str = "GENERAL",
    input_data: Optional[dict] = None,
    output_data: Optional[dict] = None,
    success: bool = True,
    error_message: Optional[str] = None,
    duration_ms: Optional[int] = None,
    response_text: str = "",
) -> AgentExecution:
    """Record an AI agent tool execution for audit."""
    execution = AgentExecution(
        id=f"aexec-{uuid.uuid4().hex[:12]}",
        workspace_id=workspace_id,
        conversation_id=conversation_id,
        agent_id=agent_id,
        trigger_message_id=trigger_message_id,
        tool_name=tool_name,
        intent=intent,
        input_data=input_data or {},
        output_data=output_data or {},
        success=success,
        error_message=error_message,
        duration_ms=duration_ms,
        response_text=response_text,
        created_at=utcnow(),
    )
    db.add(execution)
    db.commit()
    return execution


def get_conversation_executions(
    db: Session, workspace_id: str, conversation_id: str
) -> list[dict[str, Any]]:
    """Get agent execution records for a conversation."""
    executions = list(
        db.scalars(
            select(AgentExecution)
            .where(
                AgentExecution.workspace_id == workspace_id,
                AgentExecution.conversation_id == conversation_id,
            )
            .order_by(AgentExecution.created_at.desc())
            .limit(50)
        )
    )
    return [
        {
            "id": e.id,
            "agent_id": e.agent_id,
            "tool_name": e.tool_name,
            "intent": e.intent,
            "success": e.success,
            "error_message": e.error_message,
            "duration_ms": e.duration_ms,
            "response_text": e.response_text[:200],
            "created_at": e.created_at.isoformat() if e.created_at else None,
        }
        for e in executions
    ]


# ---------------------------------------------------------------------------
# Send manual message (human operator)
# ---------------------------------------------------------------------------


def send_human_message(
    db: Session,
    workspace_id: str,
    conversation_id: str,
    message_text: str,
) -> Optional[dict[str, Any]]:
    """Send a message as a human operator in a conversation.

    Returns the outbound message dict or None if the conversation doesn't exist.
    The WhatsApp delivery is handled by the caller (router) using the WA client.
    """
    conv = db.scalar(
        select(WhatsAppConversation).where(
            WhatsAppConversation.id == conversation_id,
            WhatsAppConversation.workspace_id == workspace_id,
        )
    )
    if conv is None:
        return None

    customer = db.scalar(select(WhatsAppCustomer).filter_by(id=conv.customer_id, workspace_id=workspace_id))
    if customer is None or customer.workspace_id != workspace_id:
        return None

    # Get connection for this conversation
    connection = db.scalar(select(WhatsAppConnection).filter_by(id=conv.connection_id, workspace_id=workspace_id))
    if connection is None or connection.workspace_id != workspace_id or connection.status != "connected":
        return None

    return {
        "conversation_id": conversation_id,
        "customer_phone": customer.phone,
        "connection_id": connection.id,
        "phone_number_id": connection.phone_number_id,
        "message_text": message_text,
    }


# ---------------------------------------------------------------------------
# Inbox statistics
# ---------------------------------------------------------------------------


def get_inbox_stats(db: Session, workspace_id: str) -> dict[str, Any]:
    """Get inbox statistics for the workspace."""
    total = db.scalar(
        select(func.count()).where(
            WhatsAppConversation.workspace_id == workspace_id,
        )
    ) or 0

    active = db.scalar(
        select(func.count()).where(
            WhatsAppConversation.workspace_id == workspace_id,
            WhatsAppConversation.status == "active",
        )
    ) or 0

    human_handling = db.scalar(
        select(func.count()).where(
            WhatsAppConversation.workspace_id == workspace_id,
            WhatsAppConversation.status == "human_handling",
        )
    ) or 0

    total_unread = db.scalar(
        select(func.sum(WhatsAppConversation.unread_count)).where(
            WhatsAppConversation.workspace_id == workspace_id,
        )
    ) or 0

    total_customers = db.scalar(
        select(func.count()).where(
            WhatsAppCustomer.workspace_id == workspace_id,
        )
    ) or 0

    total_messages = db.scalar(
        select(func.count()).where(
            WhatsAppMessage.workspace_id == workspace_id,
        )
    ) or 0

    return {
        "total_conversations": total,
        "active_conversations": active,
        "human_handling": human_handling,
        "total_unread": total_unread,
        "total_customers": total_customers,
        "total_messages": total_messages,
    }
