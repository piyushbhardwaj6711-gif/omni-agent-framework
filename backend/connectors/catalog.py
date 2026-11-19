"""Connector provider manifests.

Phase 4 ships the catalogue and honest status reporting only. No provider
adapter exists yet, so every connector is reported as ``not_available``. The
``REGISTERED_ADAPTERS`` set is the single switch Phase 5 flips when a real
adapter (auth, token storage, webhooks) is implemented — until then PONDO must
never claim a connection, request credentials, or simulate one.

Configuration names are listed as setup documentation only. This module does
not read environment variables and never exposes secret values.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ConnectorManifest:
    id: str
    name: str
    provider: str
    category: str
    description: str
    auth_type: str
    required_configuration: tuple[str, ...]
    scopes: tuple[str, ...]
    capabilities: tuple[str, ...]
    setup_steps: tuple[str, ...]
    docs_url: str


# Providers with a real adapter registered at runtime.
REGISTERED_ADAPTERS: frozenset[str] = frozenset({"whatsapp"})


CONNECTORS: tuple[ConnectorManifest, ...] = (
    ConnectorManifest(
        id="whatsapp",
        name="WhatsApp Business",
        provider="Meta Cloud API",
        category="Messaging",
        description=(
            "Receive customer messages and reply with approved templates "
            "inside the 24-hour service window."
        ),
        auth_type="System-user access token + webhook",
        required_configuration=(
            "ESTATEIQ_WHATSAPP_ACCESS_TOKEN",
            "ESTATEIQ_WHATSAPP_PHONE_NUMBER_ID",
            "ESTATEIQ_WHATSAPP_WABA_ID",
            "ESTATEIQ_WHATSAPP_VERIFY_TOKEN",
            "ESTATEIQ_WHATSAPP_APP_SECRET",
        ),
        scopes=("whatsapp_business_messaging", "whatsapp_business_management"),
        capabilities=(
            "Inbound message webhook",
            "Outbound template messages",
            "Delivery status callbacks",
            "Per-phone-number routing",
        ),
        setup_steps=(
            "Create a Meta app with the WhatsApp product enabled.",
            "Link the WhatsApp Business Account and phone number.",
            "Generate a permanent System User token.",
            "Expose a public HTTPS webhook and verify the callback.",
        ),
        docs_url="https://developers.facebook.com/docs/whatsapp/cloud-api",
    ),
    ConnectorManifest(
        id="gmail",
        name="Gmail",
        provider="Google",
        category="Email",
        description=(
            "Read enquiries and draft replies from a shared inbox. Sending is "
            "a separate grant from reading."
        ),
        auth_type="OAuth 2.0 (offline access)",
        required_configuration=(
            "ESTATEIQ_GOOGLE_CLIENT_ID",
            "ESTATEIQ_GOOGLE_CLIENT_SECRET",
            "ESTATEIQ_GOOGLE_REDIRECT_URI",
        ),
        scopes=("gmail.readonly", "gmail.compose"),
        capabilities=(
            "Read inbound email",
            "Draft replies",
            "Thread context for agents",
            "Send only with an explicit separate grant",
        ),
        setup_steps=(
            "Create a Google Cloud project and OAuth consent screen.",
            "Enable the Gmail API.",
            "Add the backend redirect URI.",
            "Approve least-privilege scopes with a test account first.",
        ),
        docs_url="https://developers.google.com/gmail/api",
    ),
    ConnectorManifest(
        id="google_calendar",
        name="Google Calendar",
        provider="Google",
        category="Scheduling",
        description=(
            "Offer real site-visit slots and record confirmed bookings on the "
            "sales team calendar."
        ),
        auth_type="OAuth 2.0 (offline access)",
        required_configuration=(
            "ESTATEIQ_GOOGLE_CLIENT_ID",
            "ESTATEIQ_GOOGLE_CLIENT_SECRET",
            "ESTATEIQ_GOOGLE_REDIRECT_URI",
        ),
        scopes=("calendar.events",),
        capabilities=(
            "Read availability",
            "Create site-visit events",
            "Send invitations",
        ),
        setup_steps=(
            "Enable the Google Calendar API.",
            "Add calendar scopes to the OAuth consent screen.",
            "Choose the calendar that receives bookings.",
        ),
        docs_url="https://developers.google.com/calendar",
    ),
    ConnectorManifest(
        id="voice",
        name="Voice calls",
        provider="Twilio",
        category="Voice",
        description=(
            "Answer inbound calls, transcribe them and route callers to an "
            "agent with consent and recording disclosure."
        ),
        auth_type="Account SID + auth token",
        required_configuration=(
            "ESTATEIQ_TWILIO_ACCOUNT_SID",
            "ESTATEIQ_TWILIO_AUTH_TOKEN",
            "ESTATEIQ_TWILIO_PHONE_NUMBER",
        ),
        scopes=(),
        capabilities=(
            "Inbound call webhook",
            "Speech-to-text and text-to-speech",
            "Call summaries",
            "Recording with disclosure",
        ),
        setup_steps=(
            "Provision a Twilio phone number with voice enabled.",
            "Configure the inbound webhook URL.",
            "Decide the recording and consent policy.",
        ),
        docs_url="https://www.twilio.com/docs/voice",
    ),
    ConnectorManifest(
        id="google_sheets",
        name="Google Sheets",
        provider="Google",
        category="Data",
        description=(
            "Sync inventory, leads or reporting rows with a spreadsheet the "
            "team already maintains."
        ),
        auth_type="OAuth 2.0 (offline access)",
        required_configuration=(
            "ESTATEIQ_GOOGLE_CLIENT_ID",
            "ESTATEIQ_GOOGLE_CLIENT_SECRET",
            "ESTATEIQ_GOOGLE_REDIRECT_URI",
        ),
        scopes=("spreadsheets.readonly",),
        capabilities=(
            "Read sheet rows",
            "Map columns to workspace fields",
        ),
        setup_steps=(
            "Enable the Google Sheets API.",
            "Share the target sheet with the integration account.",
            "Approve read-only scopes.",
        ),
        docs_url="https://developers.google.com/sheets/api",
    ),
)


CONNECTOR_BY_ID: dict[str, ConnectorManifest] = {
    item.id: item for item in CONNECTORS
}
