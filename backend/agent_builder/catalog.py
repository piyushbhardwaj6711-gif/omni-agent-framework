"""Runtime capability catalogue.

The builder UI can only select capabilities listed here, and honest
availability flags prevent publishing an agent that depends on a connector or
engine that does not exist yet.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class CatalogEntry:
    id: str
    label: str
    description: str
    available: bool
    requires_connector: Optional[str] = None
    kind: str = "capability"


CAPABILITIES: tuple[CatalogEntry, ...] = (
    CatalogEntry(
        id="general_chat",
        label="Business Q&A",
        description=(
            "Answer questions from your workspace data and conversation "
            "context using the built-in reasoning loop."
        ),
        available=True,
        kind="reasoning",
    ),
    CatalogEntry(
        id="property_search",
        label="Property search",
        description=(
            "Match buyers to live inventory with the deterministic "
            "real-estate search tool."
        ),
        available=True,
        kind="tool",
    ),
    CatalogEntry(
        id="emi_calculator",
        label="EMI & affordability",
        description=(
            "Compute loan EMI, affordability and Indian stamp duty with "
            "deterministic calculators."
        ),
        available=True,
        kind="tool",
    ),
    CatalogEntry(
        id="lead_scoring",
        label="Lead scoring",
        description=(
            "Score and rank leads using the calibrated scoring model."
        ),
        available=True,
        kind="tool",
    ),
    CatalogEntry(
        id="site_visit_booking",
        label="Site-visit booking",
        description=(
            "Offer and record site visits. External confirmations stay "
            "approval-gated until the approvals engine ships."
        ),
        available=True,
        kind="tool",
    ),
    CatalogEntry(
        id="negotiation",
        label="Deal negotiation",
        description=(
            "Negotiate prices and counter-offers within strict workspace floor "
            "and target boundaries without exposing confidential minimums."
        ),
        available=True,
        kind="tool",
    ),
    CatalogEntry(
        id="send_whatsapp",
        label="WhatsApp replies",
        description="Reply to customers on WhatsApp Business.",
        available=False,
        requires_connector="whatsapp",
        kind="channel",
    ),
    CatalogEntry(
        id="send_email",
        label="Email replies",
        description="Read and draft email through Gmail.",
        available=False,
        requires_connector="gmail",
        kind="channel",
    ),
)


CHANNELS: tuple[CatalogEntry, ...] = (
    CatalogEntry(
        id="internal_chat",
        label="PONDO chat",
        description="The in-app conversation surface. Available today.",
        available=True,
    ),
    CatalogEntry(
        id="whatsapp",
        label="WhatsApp",
        description="Requires the WhatsApp Business connector.",
        available=False,
        requires_connector="whatsapp",
    ),
    CatalogEntry(
        id="gmail",
        label="Gmail",
        description="Requires the Gmail connector.",
        available=False,
        requires_connector="gmail",
    ),
    CatalogEntry(
        id="voice",
        label="Voice",
        description="Requires the Twilio voice connector.",
        available=False,
        requires_connector="voice",
    ),
)


AUTONOMY: tuple[CatalogEntry, ...] = (
    CatalogEntry(
        id="suggest",
        label="Recommend only",
        description=(
            "Reads data and recommends actions. Never performs external or "
            "irreversible actions."
        ),
        available=True,
    ),
    CatalogEntry(
        id="execute_with_approval",
        label="Execute with approval",
        description=(
            "Would perform actions after human approval. Requires the "
            "approvals engine, which is not built yet."
        ),
        available=False,
    ),
)


CAPABILITY_BY_ID: dict[str, CatalogEntry] = {item.id: item for item in CAPABILITIES}
CHANNEL_BY_ID: dict[str, CatalogEntry] = {item.id: item for item in CHANNELS}
AUTONOMY_BY_ID: dict[str, CatalogEntry] = {item.id: item for item in AUTONOMY}

# Which runtime capability handles each rules-engine intent.
INTENT_TO_CAPABILITY: dict[str, str] = {
    "PROPERTY_SEARCH": "property_search",
    "EMI_INQUIRY": "emi_calculator",
    "SITE_VISIT": "site_visit_booking",
    "GENERAL": "general_chat",
}
