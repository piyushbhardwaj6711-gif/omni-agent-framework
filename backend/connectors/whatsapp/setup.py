"""Server-owned setup lifecycle. The existing connection may outlive a failed replacement."""
from sqlalchemy import delete, select, update

from config.settings import settings
from db.base import utcnow
from db.models import WhatsAppSetup, WhatsAppSignupState, Workspace
from .bridge import is_bridge_connection


def record(db, wid, state, *, attempt=None, expires=None, expected=None):
    # Take a write lock even for first setup and on SQLite.
    db.execute(update(Workspace).where(Workspace.id == wid).values(name=Workspace.name))
    row = db.get(WhatsAppSetup, wid, populate_existing=True)
    if expected and (not row or row.attempt_id != expected or row.state != "in_progress"
                     or not row.expires_at or row.expires_at <= utcnow()):
        return False
    if row is None:
        row = WhatsAppSetup(workspace_id=wid)
        db.add(row)
    row.state, row.attempt_id, row.expires_at = state, attempt, expires
    db.execute(delete(WhatsAppSignupState).where(WhatsAppSignupState.workspace_id == wid))
    db.flush()
    return True


def describe(db, wid, conn, *, missing_secret=False):
    row = db.get(WhatsAppSetup, wid, populate_existing=True)
    personal = bool(conn and is_bridge_connection(conn))
    synthetic = settings.environment == "test" or settings.allow_mock_whatsapp
    mode = "synthetic" if synthetic else ("personal_demo" if personal else "meta")
    connected = bool(conn and conn.status == "connected" and not missing_secret
                     and not (personal and settings.is_production))
    if row and row.state == "in_progress":
        state = "in_progress" if row.expires_at > utcnow() else "incomplete"
    elif conn and conn.status == "expired_auth":
        state = "expired_auth"
    elif row and row.state == "failed":
        state = "failed"
    elif connected:
        state = "connected"
    elif missing_secret or (conn and conn.status == "reconnecting"):
        state = "incomplete"
    elif conn and conn.status == "disconnected":
        state = "disconnected"
    elif conn:
        state = "failed"
    else:
        state = "not_started"
    workspace = db.get(Workspace, wid, populate_existing=True)
    return dict(emergency_stop=bool(workspace and workspace.ai_kill_switch),
                tenant_restricted=not workspace or workspace.tenant_restricted,
                automation_paused=bool(conn and conn.automation_paused),
                setup_state=state, integration_mode=mode, live_connected=connected and mode == "meta")
