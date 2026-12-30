"""Connector catalogue service.

Phase 4 has no adapters and no per-workspace connection records, so status is
derived entirely from code registration. This avoids fabricating a connection
row that no provider could have authorised.
"""

from __future__ import annotations

from typing import Optional
from sqlalchemy.orm import Session

from connectors.catalog import (
    CONNECTOR_BY_ID,
    CONNECTORS,
    REGISTERED_ADAPTERS,
    ConnectorManifest,
)
from connectors.schemas import ConnectorOut
from config.settings import settings
from db.models import WhatsAppConnection


class ConnectorNotFound(Exception):
    def __init__(self) -> None:
        super().__init__("Connector not found.")
        self.message = "Connector not found."


def _to_out(
    manifest: ConnectorManifest,
    db: Optional[Session] = None,
    workspace_id: Optional[str] = None,
) -> ConnectorOut:
    available = manifest.id in REGISTERED_ADAPTERS
    connected = False
    status = "not_configured" if available else "not_available"
    status_label = "Not connected" if available else "Coming later"

    if manifest.id == "whatsapp" and db is not None and workspace_id:
        conn = db.query(WhatsAppConnection).filter_by(workspace_id=workspace_id).first()
        live_override = None
        if conn is not None and conn.waba_id == "wa_web_bridge":
            from connectors.whatsapp import service as whatsapp_service
            live_override = whatsapp_service._reconcile_live_bridge_status(db, conn, workspace_id)
        if live_override == "reconnecting":
            status = "reconnecting"
            status_label = "Reconnecting…"
        elif conn and conn.status == "connected":
            connected = True
            status = "connected"
            status_label = "Connected"
        elif conn and conn.status == "error":
            status = "error"
            status_label = "Needs attention"

    return ConnectorOut(
        id=manifest.id,
        name=manifest.name,
        provider=manifest.provider,
        category=manifest.category,
        description=manifest.description,
        auth_type=manifest.auth_type,
        required_configuration=list(manifest.required_configuration),
        scopes=list(manifest.scopes),
        capabilities=list(manifest.capabilities),
        setup_steps=list(manifest.setup_steps),
        docs_url=manifest.docs_url,
        available=available,
        connected=connected,
        status=status,
        status_label=status_label,
        unavailable_reason=(
            None
            if available
            else (
                f"The {manifest.name} adapter is not implemented yet. "
                "No credentials are requested or stored."
            )
        ),
    )


def list_connectors(
    db: Optional[Session] = None, workspace_id: Optional[str] = None
) -> list[ConnectorOut]:
    return [_to_out(manifest, db=db, workspace_id=workspace_id) for manifest in CONNECTORS
            if settings.feature_advanced_studio or manifest.id in REGISTERED_ADAPTERS]


def get_connector(
    connector_id: str,
    db: Optional[Session] = None,
    workspace_id: Optional[str] = None,
) -> ConnectorOut:
    manifest: Optional[ConnectorManifest] = CONNECTOR_BY_ID.get(connector_id)
    if manifest is None or (not settings.feature_advanced_studio and connector_id not in REGISTERED_ADAPTERS):
        raise ConnectorNotFound()
    return _to_out(manifest, db=db, workspace_id=workspace_id)

