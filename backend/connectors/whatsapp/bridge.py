"""Transport adapter for the local WhatsApp Web (Baileys) Bridge + unified dispatch.

Allows workspaces to link a personal/business WhatsApp number via an 8-digit
pairing code or QR scan while reusing the exact same Inbox, Deals, and AI
pipeline as Meta Cloud API. Migrating later to Official Meta Embedded Signup
only updates the WhatsAppConnection row without touching chat or deal history.
"""

from __future__ import annotations

import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Optional

import httpx

from config.settings import settings
from .client import WhatsAppApiError, whatsapp_client
from .crypto import decrypt_secret

logger = logging.getLogger(__name__)

_BRIDGE_DIR = Path(__file__).resolve().parents[2] / "wa_bridge"
_bridge_process: Optional[subprocess.Popen[Any]] = None


class WhatsAppBridgeError(Exception):
    """Raised when the local WhatsApp Web bridge is unavailable or returns an error."""


def is_bridge_connection(conn: Any) -> bool:
    return bool(conn is not None and getattr(conn, "waba_id", None) == "wa_web_bridge")


def _bridge_headers() -> dict[str, str]:
    headers: dict[str, str] = {"Content-Type": "application/json"}
    secret = (settings.whatsapp_bridge_secret or "").strip()
    if secret:
        headers["X-Bridge-Secret"] = secret
    return headers


def _bridge_base_url() -> str:
    return (settings.whatsapp_bridge_url or "http://127.0.0.1:8787").rstrip("/")


def is_bridge_installed() -> bool:
    return (_BRIDGE_DIR / "server.mjs").exists() and (_BRIDGE_DIR / "node_modules").exists()


def _check_health(timeout: float = 1.5) -> bool:
    try:
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            res = client.get(f"{_bridge_base_url()}/health")
            return res.status_code == 200
    except Exception:
        return False


def ensure_bridge_running() -> None:
    """Start the local Node Baileys bridge on demand in dev when not already running."""
    global _bridge_process

    if _check_health():
        return

    if not settings.whatsapp_bridge_autostart:
        raise WhatsAppBridgeError(
            "WhatsApp Web bridge is not running on "
            f"{_bridge_base_url()}. Start it with: cd backend/wa_bridge && npm start"
        )

    if not is_bridge_installed():
        raise WhatsAppBridgeError(
            "WhatsApp Web bridge dependencies are missing. Run 'npm install' in backend/wa_bridge."
        )

    env = dict(os.environ)
    env.setdefault("WA_BRIDGE_HOST", "127.0.0.1")
    env.setdefault("WA_BRIDGE_PORT", "8787")
    if settings.whatsapp_bridge_secret:
        env["WA_BRIDGE_SECRET"] = settings.whatsapp_bridge_secret

    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        _bridge_process = subprocess.Popen(
            ["node", "server.mjs"],
            cwd=str(_BRIDGE_DIR),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )
    except Exception as exc:
        raise WhatsAppBridgeError(f"Failed to launch WhatsApp Web bridge: {exc}") from exc

    deadline = time.time() + 6.0
    while time.time() < deadline:
        if _check_health(timeout=1.0):
            return
        time.sleep(0.35)

    raise WhatsAppBridgeError("WhatsApp Web bridge started but did not become ready in time.")


def _request(
    method: str,
    path: str,
    *,
    json_body: Optional[dict[str, Any]] = None,
    timeout: float = 15.0,
    autostart: bool = False,
) -> dict[str, Any]:
    if autostart:
        ensure_bridge_running()

    url = f"{_bridge_base_url()}{path}"
    try:
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            res = client.request(
                method,
                url,
                headers=_bridge_headers(),
                json=json_body,
            )
    except httpx.HTTPError as exc:
        raise WhatsAppBridgeError(
            f"WhatsApp Web bridge unreachable ({exc}). Ensure bridge service is running."
        ) from exc

    try:
        data = res.json()
    except Exception:
        data = {"error": res.text}

    if res.status_code >= 400:
        raise WhatsAppBridgeError(
            str(data.get("error") or f"Bridge HTTP {res.status_code}")
        )
    return data


def start_session(
    workspace_id: str,
    *,
    phone_number: str = "",
    mode: str = "pairing",
    reset: bool = True,
) -> dict[str, Any]:
    return _request(
        "POST",
        f"/sessions/{workspace_id}/start",
        json_body={"phoneNumber": phone_number, "mode": mode, "reset": reset},
        timeout=20.0,
        autostart=True,
    )


def get_session_status(workspace_id: str) -> dict[str, Any]:
    return _request(
        "GET",
        f"/sessions/{workspace_id}/status",
        timeout=5.0,
        autostart=False,
    )


def send_text_message(workspace_id: str, *, to_phone: str, message: str) -> dict[str, Any]:
    res = _request(
        "POST",
        f"/sessions/{workspace_id}/send",
        json_body={"toPhone": to_phone, "message": message},
        timeout=15.0,
        autostart=True,
    )
    msg_id = str(res.get("messageId") or "")
    return {
        "messaging_product": "wa_web_bridge",
        "messages": [{"id": msg_id}] if msg_id else [],
    }


def disconnect_session(workspace_id: str) -> dict[str, Any]:
    return _request(
        "POST",
        f"/sessions/{workspace_id}/disconnect",
        json_body={},
        timeout=8.0,
        autostart=False,
    )


# ---------------------------------------------------------------------------
# Unified Outbound Dispatchers (Meta Cloud API OR Personal WhatsApp Bridge)
# ---------------------------------------------------------------------------


def dispatch_whatsapp_text(conn: Any, *, to_phone: str, message: str) -> dict[str, Any]:
    """Send an outbound WhatsApp text via the workspace's active transport."""
    if is_bridge_connection(conn):
        try:
            return send_text_message(
                conn.workspace_id,
                to_phone=to_phone,
                message=message,
            )
        except WhatsAppBridgeError as exc:
            raise WhatsAppApiError(str(exc), code=502) from exc

    access_token = decrypt_secret(conn.access_token_encrypted)
    return whatsapp_client.send_text_message(
        phone_number_id=conn.phone_number_id,
        access_token=access_token,
        to_phone=to_phone,
        message=message,
    )


def dispatch_whatsapp_template_or_text(
    conn: Any,
    *,
    to_phone: str,
    template_name: str,
    language_code: str,
    fallback_text: str,
) -> tuple[dict[str, Any], str]:
    """Send a template on Meta Cloud API, or direct friendly text on Personal Bridge."""
    if is_bridge_connection(conn):
        resp = dispatch_whatsapp_text(conn, to_phone=to_phone, message=fallback_text)
        return resp, "text"

    access_token = decrypt_secret(conn.access_token_encrypted)
    resp = whatsapp_client.send_template_message(
        phone_number_id=conn.phone_number_id,
        access_token=access_token,
        to_phone=to_phone,
        template_name=template_name,
        language_code=language_code,
    )
    return resp, "template"
