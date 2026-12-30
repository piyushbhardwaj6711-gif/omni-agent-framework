"""Transport adapter for the local WhatsApp Web (Baileys) Bridge + unified dispatch.

Allows workspaces to link a personal/business WhatsApp number via an 8-digit
pairing code or QR scan while reusing the exact same Inbox, Deals, and AI
pipeline as Meta Cloud API. Migrating later to Official Meta Embedded Signup
only updates the WhatsAppConnection row without touching chat or deal history.
"""

from __future__ import annotations

import atexit
import collections
import json
import logging
import os
import re
import secrets
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlencode, urlparse

import httpx

from config.settings import settings
from .client import WhatsAppApiError, accepted_id, whatsapp_client
from .crypto import TokenCryptoError, decrypt_secret
from .phones import stored_phone

logger = logging.getLogger(__name__)

_BRIDGE_DIR = Path(__file__).resolve().parents[2] / "wa_bridge"
_bridge_process: Optional[subprocess.Popen[Any]] = None
_autostart_lock = threading.Lock()
_last_autostart_attempt = 0.0
_autostart_inflight = False
_EPHEMERAL_BRIDGE_SECRET = secrets.token_urlsafe(32)
_WS_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_REQ_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_ENV_ALLOWLIST = (
    "PATH",
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "TEMP",
    "TMP",
    "HOME",
    "USERPROFILE",
    "APPDATA",
    "LOCALAPPDATA",
    "NODE_ENV",
    "WA_BRIDGE_LOG_LEVEL",
)


def _safe_ws_id(workspace_id: str) -> str:
    ws = str(workspace_id or "").strip()
    if not _WS_ID_RE.fullmatch(ws):
        raise WhatsAppBridgeError("Invalid workspace ID.", status=400)
    return ws


def get_effective_bridge_secret() -> str:
    """Return configured bridge secret, or a process-local ephemeral secret in dev/test."""
    return (settings.whatsapp_bridge_secret or "").strip() or _EPHEMERAL_BRIDGE_SECRET


class WhatsAppBridgeError(Exception):
    def __init__(
        self,
        message: str,
        status: int = 503,
        *,
        status_code: Optional[int] = None,
        retryable: bool = False,
        sent: Optional[bool] = None,
    ):
        super().__init__(message)
        self.status = status_code if status_code is not None else status
        self.retryable = retryable
        self.sent = sent


def is_bridge_connection(conn: Any) -> bool:
    return bool(conn is not None and getattr(conn, "waba_id", None) == "wa_web_bridge")


def _bridge_headers() -> dict[str, str]:
    return {
        "Content-Type": "application/json",
        "X-Bridge-Secret": get_effective_bridge_secret(),
    }


def _bridge_base_url() -> str:
    return (settings.whatsapp_bridge_url or "http://127.0.0.1:8787").rstrip("/")


def _parse_bridge_host_port() -> tuple[str, int]:
    parsed = urlparse(_bridge_base_url())
    host = parsed.hostname or "127.0.0.1"
    if parsed.port is not None:
        port = parsed.port
    elif parsed.scheme == "https":
        port = 443
    elif parsed.scheme == "http":
        port = 80
    else:
        port = 8787
    return host, port


def _sanitize_bridge_error(message: Any, fallback: str) -> str:
    raw = str(message or "").strip()
    if not raw:
        return fallback
    cleaned = re.sub(r"https?://\S+", "[bridge]", raw)
    return cleaned[:240]


def _drain_stderr(proc: subprocess.Popen[Any], buf: collections.deque[str], secret: str) -> None:
    if proc.stderr is None:
        return
    try:
        for raw_line in iter(proc.stderr.readline, b""):
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            if secret:
                line = line.replace(secret, "[REDACTED]")
            buf.append(line[:240])
    except Exception:
        pass
    finally:
        try:
            proc.stderr.close()
        except Exception:
            pass


def is_bridge_installed() -> bool:
    return (_BRIDGE_DIR / "server.mjs").exists() and (_BRIDGE_DIR / "node_modules").exists()


def has_paired_sessions_on_disk() -> bool:
    """Return True if any workspace session dir on disk looks paired (boolean only, zero secrets exposed)."""
    sessions_root = _BRIDGE_DIR / "sessions"
    if not sessions_root.is_dir():
        return False
    try:
        for child in sessions_root.iterdir():
            if not child.is_dir() or not _WS_ID_RE.fullmatch(child.name):
                continue
            creds_file = child / "creds.json"
            if not creds_file.is_file():
                continue
            try:
                data = json.loads(creds_file.read_text(encoding="utf-8"))
                if not isinstance(data, dict):
                    continue
                if data.get("registered") is True:
                    return True
                me = data.get("me") if isinstance(data.get("me"), dict) else {}
                if me.get("id") and data.get("account") and me.get("name") != "~":
                    return True
            except Exception:
                continue
    except OSError:
        return False
    return False


def stop_bridge_if_owned() -> None:
    """Cleanly stop the local WhatsApp helper process if this backend process spawned it."""
    global _bridge_process
    with _startup_lock:
        proc = _bridge_process
        _bridge_process = None
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=2.0)
    except Exception:
        pass


atexit.register(stop_bridge_if_owned)


def _is_test_runtime() -> bool:
    return bool(
        os.environ.get("PYTEST_CURRENT_TEST")
        or (settings.environment or "").strip().lower() == "test"
    )


def kick_bridge_autostart(on_ready: Optional[Any] = None, *, cooldown_seconds: float = 20.0) -> bool:
    """Non-blocking throttled auto-start for the local WhatsApp helper outside tests."""
    global _last_autostart_attempt, _autostart_inflight
    if not settings.whatsapp_bridge_autostart or _is_test_runtime():
        return False
    if not is_bridge_installed():
        return False
    now = time.monotonic()
    with _autostart_lock:
        if _autostart_inflight or (now - _last_autostart_attempt) < cooldown_seconds:
            return False
        _autostart_inflight = True
        _last_autostart_attempt = now

    def _runner() -> None:
        global _autostart_inflight
        try:
            ensure_bridge_running()
            if callable(on_ready):
                on_ready()
        except Exception as exc:
            logger.debug("Background WhatsApp startup skipped/failed cause=%s", type(exc).__name__)
        finally:
            with _autostart_lock:
                _autostart_inflight = False

    threading.Thread(target=_runner, name="wa-bridge-autostart", daemon=True).start()
    return True


def _check_health(timeout: float = 1.5) -> bool:
    try:
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            res = client.get(f"{_bridge_base_url()}/health")
            return res.status_code == 200
    except Exception:
        return False


_startup_lock = threading.Lock()


def _require_bridge_auth() -> None:
    if settings.is_production:
        raise WhatsAppBridgeError("Personal WhatsApp is demo-only. Use Meta Cloud API in production.")
    if settings.environment == "test" or settings.allow_mock_whatsapp:
        raise WhatsAppBridgeError("Live bridge disabled in synthetic mode.", status=403, sent=False)


def ensure_bridge_running() -> None:
    _require_bridge_auth()
    if _check_health():
        return
    with _startup_lock:
        _start_if_needed()


def _start_if_needed() -> None:
    """Start the local Node Baileys bridge on demand in dev when not already running."""
    global _bridge_process

    if _check_health():
        return

    if not settings.whatsapp_bridge_autostart or _is_test_runtime():
        raise WhatsAppBridgeError(
            "WhatsApp isn't running right now. Please try again in a moment."
        )

    if not is_bridge_installed():
        raise WhatsAppBridgeError(
            "WhatsApp linking isn't ready on this server yet. Please finish setup and try again."
        )

    host, port = _parse_bridge_host_port()
    bridge_secret = get_effective_bridge_secret()
    env: dict[str, str] = {}
    for key in _ENV_ALLOWLIST:
        val = os.environ.get(key)
        if val is not None:
            env[key] = val
    env["WA_BRIDGE_HOST"] = host
    env["WA_BRIDGE_PORT"] = str(port)
    env["WA_BRIDGE_SECRET"] = bridge_secret
    backend_url = (os.environ.get("PONDO_BACKEND_URL") or getattr(settings, "public_base_url", "") or "").strip()
    if backend_url:
        env["PONDO_BACKEND_URL"] = backend_url

    stderr_lines: collections.deque[str] = collections.deque(maxlen=40)
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.Popen(
            ["node", "server.mjs"],
            cwd=str(_BRIDGE_DIR),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            creationflags=creationflags,
        )
        _bridge_process = proc
        threading.Thread(
            target=_drain_stderr,
            args=(proc, stderr_lines, bridge_secret),
            daemon=True,
        ).start()
    except Exception as exc:
        logger.warning("Failed to launch WhatsApp Web bridge cause=%s", type(exc).__name__)
        raise WhatsAppBridgeError("Couldn't start WhatsApp linking right now. Please try again.") from exc

    deadline = time.time() + 6.0
    while time.time() < deadline:
        if _check_health(timeout=1.0):
            return
        if proc.poll() is not None:
            break
        time.sleep(0.35)

    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2.0)
    except Exception:
        pass
    finally:
        if _bridge_process is proc:
            _bridge_process = None

    if stderr_lines:
        logger.warning("WhatsApp Web bridge failed startup stderr=%s", " | ".join(stderr_lines))
    raise WhatsAppBridgeError("WhatsApp is taking longer than usual to start. Please try again in a few seconds.")


def _request(
    method: str,
    path: str,
    *,
    json_body: Optional[dict[str, Any]] = None,
    timeout: float = 15.0,
    autostart: bool = False,
) -> dict[str, Any]:
    _require_bridge_auth()
    if autostart:
        ensure_bridge_running()

    url = f"{_bridge_base_url()}{path}"
    payload = {} if (json_body is None and method.upper() in ("POST", "PUT", "PATCH")) else json_body
    try:
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            res = client.request(
                method,
                url,
                headers=_bridge_headers(),
                json=payload,
            )
    except httpx.HTTPError as exc:
        logger.warning("WhatsApp Web bridge request failed method=%s cause=%s", method, type(exc).__name__)
        raise WhatsAppBridgeError(
            "Couldn't reach WhatsApp right now. Please wait a moment and try again."
        ) from exc

    try:
        data = res.json()
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}

    if res.status_code >= 400:
        raise WhatsAppBridgeError(
            _sanitize_bridge_error(data.get("error"), "WhatsApp couldn't complete that request right now. Please try again."),
            res.status_code,
            retryable=bool(data.get("retryable", False)),
            sent=data.get("sent") if isinstance(data.get("sent"), bool) else None,
        )
    return data


def start_session(
    workspace_id: str,
    *,
    phone_number: str = "",
    mode: str = "pairing",
    reset: bool = True,
) -> dict[str, Any]:
    ws = _safe_ws_id(workspace_id)
    return _request(
        "POST",
        f"/sessions/{ws}/start",
        json_body={"phoneNumber": phone_number, "mode": mode, "reset": bool(reset)},
        timeout=20.0,
        autostart=True,
    )


def get_session_status(workspace_id: str) -> dict[str, Any]:
    ws = _safe_ws_id(workspace_id)
    return _request(
        "GET",
        f"/sessions/{ws}/status",
        timeout=5.0,
        autostart=False,
    )


def list_contacts(workspace_id: str, *, query: str = "", limit: int = 200) -> list[dict[str, Any]]:
    """Return synced personal WhatsApp contacts for this workspace (empty if offline)."""
    ws = _safe_ws_id(workspace_id)
    qs = urlencode({"q": (query or "").strip()[:100], "limit": max(1, min(500, int(limit)))})
    try:
        data = _request(
            "GET",
            f"/sessions/{ws}/contacts?{qs}",
            timeout=4.0,
            autostart=False,
        )
        rows = data.get("contacts")
        return rows if isinstance(rows, list) else []
    except WhatsAppBridgeError:
        return []


def get_recent_history(workspace_id: str, *, phone: str, limit: int = 13) -> list[dict[str, Any]]:
    """Return read-only cached recent WhatsApp messages for tone/context analysis."""
    ws = _safe_ws_id(workspace_id)
    digits = "".join(c for c in str(phone or "") if c.isdigit())
    if not digits:
        return []
    qs = urlencode({"phone": digits, "limit": max(1, min(30, int(limit)))})
    try:
        data = _request(
            "GET",
            f"/sessions/{ws}/history?{qs}",
            timeout=4.0,
            autostart=False,
        )
        rows = data.get("messages")
        return rows if isinstance(rows, list) else []
    except WhatsAppBridgeError:
        return []


def _wait_until_connected(workspace_id: str, *, timeout_seconds: float = 16.0) -> str:
    """Wait briefly for a reconnecting/initializing Baileys session to reach 'connected'."""
    deadline = time.time() + timeout_seconds
    last_status = "unknown"
    while time.time() < deadline:
        try:
            snap = get_session_status(workspace_id)
            last_status = str(snap.get("status") or "unknown")
            if last_status == "connected":
                return "connected"
            if last_status in ("disconnected", "error", "expired"):
                return last_status
        except WhatsAppBridgeError:
            last_status = "unreachable"
        time.sleep(1.0)
    return last_status


def send_text_message(
    workspace_id: str,
    *,
    to_phone: str,
    message: str,
    request_id: Optional[str] = None,
) -> dict[str, Any]:
    ws = _safe_ws_id(workspace_id)
    if request_id is None:
        req_id = uuid.uuid4().hex
    else:
        req_id = str(request_id).strip()
        if not _REQ_ID_RE.fullmatch(req_id):
            raise WhatsAppApiError("Invalid request ID.", 400)
    waited_for_reconnect = False
    for attempt in range(3):
        try:
            res = _request(
                "POST", f"/sessions/{ws}/send",
                json_body={"toPhone": stored_phone(to_phone)[1:], "message": message, "requestId": req_id},
                timeout=15.0, autostart=True,
            )
            return {"messaging_product": "wa_web_bridge", "messages": [{"id": res.get("messageId")}]}
        except WhatsAppBridgeError as exc:
            logger.warning(
                "Bridge send workspace=%s request=%s attempt=%s status=%s retryable=%s sent=%s cause=%s",
                ws, req_id, attempt + 1, exc.status, exc.retryable, exc.sent,
                type(exc.__cause__).__name__,
            )
            if exc.status == 409:
                raise WhatsAppApiError("Your WhatsApp is not connected. Open Connectors to link your phone again.", 409) from exc
            # Safe retry ONLY when the bridge explicitly confirmed nothing was dispatched yet (sent=False)
            # while reconnecting/initializing — never retry an ambiguous post-send timeout!
            is_pre_send_reconnecting = (
                exc.status == 503
                and exc.sent is False
            )
            if is_pre_send_reconnecting and not waited_for_reconnect:
                waited_for_reconnect = True
                st = _wait_until_connected(ws, timeout_seconds=16.0)
                if st == "connected":
                    continue
                if st in ("disconnected", "error", "expired"):
                    raise WhatsAppApiError("Your WhatsApp disconnected while reconnecting. Open Connectors to link it again.", 409) from exc
                raise WhatsAppApiError("WhatsApp is still reconnecting — nothing was sent yet. Please wait a few seconds and try again.", 503) from exc
            if is_pre_send_reconnecting:
                raise WhatsAppApiError("WhatsApp is still reconnecting — nothing was sent yet. Please wait a few seconds and try again.", 503) from exc
            if exc.status != 429 or attempt == 2:
                raise WhatsAppApiError("WhatsApp couldn't confirm whether that message went through. Please check the chat on your phone before trying again.",
                                        exc.status) from exc
            time.sleep(0.5 * 2**attempt)
    raise AssertionError("Unreachable")


def disconnect_session(workspace_id: str) -> dict[str, Any]:
    ws = _safe_ws_id(workspace_id)
    return _request(
        "POST",
        f"/sessions/{ws}/disconnect",
        json_body={},
        timeout=8.0,
        autostart=False,
    )


# ---------------------------------------------------------------------------
# Unified Outbound Dispatchers (Meta Cloud API OR Personal WhatsApp Bridge)
# ---------------------------------------------------------------------------


def _target(phone: str) -> str:
    try:
        return stored_phone(phone)[1:]
    except ValueError as exc:
        raise WhatsAppApiError(str(exc), 400) from exc


def _token(conn: Any) -> str:
    try:
        return decrypt_secret(conn.access_token_encrypted)
    except (RuntimeError, TokenCryptoError) as exc:
        raise WhatsAppApiError("Reconnect WhatsApp to refresh credentials.", 401) from exc


def dispatch_whatsapp_text(conn: Any, *, to_phone: str, message: str) -> dict[str, Any]:
    target = _target(to_phone)
    if not message.strip() or len(message.strip()) > 4096:
        raise WhatsAppApiError("Enter a message of 1 to 4096 characters.", 400)
    if is_bridge_connection(conn):
        resp = send_text_message(conn.workspace_id, to_phone=target, message=message.strip())
    else:
        resp = whatsapp_client.send_text_message(
            phone_number_id=conn.phone_number_id, access_token=_token(conn),
            to_phone=target, message=message.strip(),
        )
    accepted_id(resp)
    return resp


def dispatch_whatsapp_template_or_text(
    conn: Any,
    *,
    to_phone: str,
    template_name: str,
    language_code: str,
    fallback_text: str,
    components: Optional[list[dict[str, Any]]] = None,
) -> tuple[dict[str, Any], str]:
    """Send a template on Meta Cloud API, or direct friendly text on Personal Bridge."""
    if is_bridge_connection(conn):
        resp = dispatch_whatsapp_text(conn, to_phone=to_phone, message=fallback_text)
        return resp, "text"

    target = _target(to_phone)
    access_token = _token(conn)
    resp = whatsapp_client.send_template_message(
        phone_number_id=conn.phone_number_id,
        access_token=access_token,
        to_phone=target,
        template_name=template_name,
        language_code=language_code,
        components=components,
    )
    accepted_id(resp)
    return resp, "template"
