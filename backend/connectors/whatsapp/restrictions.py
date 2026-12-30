"""Read independent, durable restrictions from the dispatch transaction."""
from contextlib import contextmanager
from uuid import uuid4
from sqlalchemy import select
from db.base import utcnow
from .client import WhatsAppApiError
from db.models import Workspace, WhatsAppConnection


def workspace_block(db, wid, conn, *, manual=False):
    flags = db.execute(select(Workspace.tenant_restricted, Workspace.ai_kill_switch,
        WhatsAppConnection.automation_paused).join(WhatsAppConnection,
        WhatsAppConnection.workspace_id == Workspace.id).where(
            Workspace.id == wid, WhatsAppConnection.id == conn.id)).first()
    if not flags or flags.tenant_restricted:
        return "tenant_restricted: Messaging is disabled for this workspace."
    from config.settings import settings
    from .bridge import is_bridge_connection
    if settings.is_production and is_bridge_connection(conn):
        return "demo_only: Personal WhatsApp is disabled in production. Connect Meta Cloud API."
    if (not is_bridge_connection(conn) and (settings.is_production or
            (not settings.allow_mock_whatsapp and settings.environment != "test"))
            and not (conn.app_secret_encrypted or (settings.whatsapp_app_secret or "").strip())):
        return "missing_app_secret: Configure webhook verification before sending."
    if flags.ai_kill_switch:
        return "emergency_stop: Messaging is paused by the emergency switch."
    if flags.automation_paused and not manual:
        return "manual_pause: Automation is paused. Resume it explicitly."
    return None


def contact_block(db, customer):
    from .reviews import stopped
    if stopped(db, customer):
        return "customer_opt_out: Contact opted out. No message was sent."
    if customer.unknown_delivery_id:
        return "unknown_delivery: Check provider history before sending again."
    return None


def mark_unknown(customer, source, cause):
    # Keep evidence separate from the outcome of a job/attempt ("failed").
    attempt = str(source)[:128]
    evidence = {"state": "UNKNOWN", "attempt": attempt, "cause": cause,
                "recorded_at": utcnow().isoformat()}
    customer.unknown_delivery_id = attempt
    customer.extra_data = {**(customer.extra_data or {}), "delivery_hold": evidence}
    return evidence


@contextmanager
def dispatch_attempt(db, customer, source):
    """Caller holds the contact lock. Persist uncertainty before releasing it."""
    try:
        yield
    except Exception as exc:
        if isinstance(exc, WhatsAppApiError):
            if exc.code == 190 or exc.status == 401:
                connection = db.scalar(select(WhatsAppConnection).filter_by(workspace_id=customer.workspace_id))
                if connection and connection.status == "connected" and connection.waba_id != "wa_web_bridge":
                    connection.status = "expired_auth"
                    connection.status_details = "Meta access expired. Reconnect WhatsApp."
                    db.commit()
                raise
            code = exc.status or exc.code
            if code and code != 408 and not 500 <= code < 600:
                raise
        mark_unknown(customer, source or uuid4().hex, type(exc).__name__)
        db.commit()
        if isinstance(exc, (TimeoutError, ConnectionError)):
            raise WhatsAppApiError("Delivery UNKNOWN. Check provider history.", 502, transient=False) from exc
        raise
