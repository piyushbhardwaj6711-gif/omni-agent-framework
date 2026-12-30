"""Meta WhatsApp Business Cloud API Client (Graph API v21.0).

Handles verified message delivery, template messaging, credential verification,
and error code mapping without external third-party SDK dependencies.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from http.client import HTTPException
from typing import Any, Optional
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from config.settings import settings
from .phones import stored_phone

logger = logging.getLogger(__name__)

GRAPH_API_VERSION = "v21.0"
GRAPH_API_BASE = f"https://graph.facebook.com/{GRAPH_API_VERSION}"


class WhatsAppApiError(Exception):
    """Structured error returned by Meta Graph API."""

    def __init__(
        self,
        message: str,
        code: int = 0,
        subcode: Optional[int] = None,
        fbtrace_id: Optional[str] = None,
        *,
        status: int = 0,
        retry_after: float = 0,
        transient: Optional[bool] = None,
    ) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after
        default_retry = (
            code in (0, 4, 17, 32, 613, 130429, 131016, 131056, 408, 429)
            or status in (408, 429) or 500 <= (status or code) < 600
        )
        self.transient = default_retry if transient is None else transient
        self.message = message
        self.code = code
        self.subcode = subcode
        self.fbtrace_id = fbtrace_id

    def __str__(self) -> str:
        # Keep numeric code/subcode as structured attributes for logging & retries;
        # never leak raw "(code=503)" developer jargon into user-facing error text.
        return self.message


def _clean_phone(phone: str) -> str:
    try:
        return stored_phone(phone)[1:]
    except ValueError as exc:
        raise WhatsAppApiError(str(exc), code=400) from exc


def actionable_error(exc: WhatsAppApiError) -> str:
    if exc.code in (190, 401, 403) or exc.status in (401, 403):
        return "WhatsApp authorization expired or was denied. Reconnect in Connectors and check permissions."
    if exc.code == 131047:
        return "The reply window is closed. Send an approved WhatsApp template instead."
    if exc.code in (429, 130429, 131056) or exc.status == 429:
        return "WhatsApp is rate limiting sends. Wait before trying again."
    return exc.message[:240]


def accepted_id(response: dict[str, Any]) -> str:
    messages = response.get("messages") if isinstance(response, dict) else None
    item = messages[0] if isinstance(messages, list) and messages else None
    mid = item.get("id") if isinstance(item, dict) else None
    if not isinstance(mid, str) or not mid.strip() or len(mid) > 128:
        logger.error("WhatsApp provider response omitted a valid message ID")
        raise WhatsAppApiError("WhatsApp did not confirm delivery. Check the chat before retrying.",
                               code=502, transient=False)
    return mid.strip()


def _allow_mock_shortcuts() -> bool:
    """Explicit opt-in flag required for offline mock token/code shortcuts."""
    return bool(
        not settings.is_production
        and getattr(settings, "allow_mock_whatsapp", False)
    )


def require_live_transport() -> None:
    # Mock shortcuts only recognize certain fake tokens. Other tokens must never
    # fall through to the real graph or media endpoint in a simulated workspace.
    if settings.environment == "test" or settings.allow_mock_whatsapp:
        raise WhatsAppApiError("Live WhatsApp transport disabled in synthetic mode.", 403, transient=False)


class WhatsAppCloudClient:
    """Official Meta Cloud API HTTP Client."""

    def __init__(self, timeout: int = 15) -> None:
        self.timeout = timeout

    def _execute_request(
        self,
        url: str,
        method: str = "GET",
        headers: Optional[dict[str, str]] = None,
        data: Optional[dict[str, Any]] = None,
        form_data: Optional[dict[str, str]] = None,
    ) -> dict[str, Any]:
        if url.startswith(GRAPH_API_BASE + "/"):
            require_live_transport()
        req_headers = {"User-Agent": "PONDO-Platform/1.0", **(headers or {})}
        body_bytes: Optional[bytes] = None

        if form_data is not None:
            body_bytes = urlencode(form_data).encode("utf-8")
            req_headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif data is not None:
            body_bytes = json.dumps(data).encode("utf-8")
            req_headers["Content-Type"] = "application/json"

        req = Request(url, data=body_bytes, headers=req_headers, method=method)

        try:
            with urlopen(req, timeout=self.timeout) as resp:
                resp_bytes = resp.read()
                return json.loads(resp_bytes.decode("utf-8")) if resp_bytes else {}
        except HTTPError as exc:
            if method == "POST" and (exc.code == 408 or exc.code >= 500):
                # A gateway may have lost the response after the provider accepted.
                raise WhatsAppApiError(
                    "Send unconfirmed. Check the WhatsApp chat before retrying.",
                    code=502, status=exc.code, transient=False,
                ) from exc
            error_body = exc.read().decode("utf-8", errors="replace")
            retry_after = (exc.headers or {}).get("Retry-After", "")
            transient = None
            msg = f"Meta API HTTP {exc.code}"
            code = exc.code
            subcode = None
            trace_id = None
            try:
                parsed = json.loads(error_body)
                err_dict = parsed.get("error", {})
                msg = err_dict.get("message") or msg
                code = int(err_dict.get("code") or code)
                if err_dict.get("is_transient") is True:
                    transient = True
                subcode = err_dict.get("error_subcode")
                trace_id = err_dict.get("fbtrace_id")
            except Exception:
                pass
            raise WhatsAppApiError(
                message=msg, code=code, subcode=subcode, fbtrace_id=trace_id,
                status=exc.code, transient=transient, retry_after=float(retry_after) if retry_after.isdigit() else 0,
            ) from exc
        except (OSError, HTTPException, ValueError) as exc:
            # urlopen wraps connection failures in URLError. A read timeout after
            # posting is ambiguous and blindly replaying it could charge twice.
            cause = exc.reason if isinstance(exc, URLError) else exc
            ambiguous = method == "POST" and not isinstance(cause, ConnectionRefusedError)
            msg = ("WhatsApp did not confirm the send. Check the chat before retrying."
                   if ambiguous else "Cannot reach WhatsApp. Check the connection and try again.")
            raise WhatsAppApiError(msg, transient=not ambiguous) from exc

    def _execute_with_retry(
        self,
        url: str,
        method: str = "GET",
        headers: Optional[dict[str, str]] = None,
        data: Optional[dict[str, Any]] = None,
        form_data: Optional[dict[str, str]] = None,
        max_attempts: int = 3,
    ) -> dict[str, Any]:
        """Only retry POST after explicit throttling or a refused connection."""
        last_exc: Optional[WhatsAppApiError] = None
        for attempt in range(max_attempts):
            try:
                return self._execute_request(
                    url, method=method, headers=headers, data=data, form_data=form_data
                )
            except WhatsAppApiError as exc:
                last_exc = exc
                logger.warning("Meta %s attempt=%s/%s status=%s code=%s subcode=%s trace=%s cause=%s",
                               method, attempt+1, max_attempts, exc.status, exc.code, exc.subcode,
                               exc.fbtrace_id, type(exc.__cause__).__name__)
                safe_retry = (method != "POST" or exc.status == 429 or
                              isinstance(getattr(exc.__cause__, "reason", exc.__cause__), ConnectionRefusedError))
                if safe_retry and exc.transient and attempt < max_attempts - 1 and exc.retry_after <= 5:
                    time.sleep(max(exc.retry_after, 0.5 * (2**attempt)))
                    continue
                raise
        if last_exc:
            raise last_exc
        raise WhatsAppApiError("Request failed after retries")

    @staticmethod
    def _safe_graph_id(value: str, label: str = "ID") -> str:
        import re as _re
        cleaned = str(value or "").strip()
        if not _re.fullmatch(r"[A-Za-z0-9_-]{1,64}", cleaned):
            raise ValueError(f"Invalid Meta Graph {label}.")
        return cleaned

    def verify_credentials(
        self, phone_number_id: str, access_token: str
    ) -> dict[str, Any]:
        """Verify phone number ID and system user token with Meta.

        Returns verified phone metadata (display phone number, verified name).
        """
        phone_number_id = self._safe_graph_id(phone_number_id, "phone_number_id")
        if _allow_mock_shortcuts() and (access_token.startswith("test_token_") or access_token == "mock_token"):
            return {
                "id": phone_number_id,
                "display_phone_number": "+91 99999 88888",
                "verified_name": "PONDO AI Test",
                "quality_rating": "GREEN",
            }

        url = f"{GRAPH_API_BASE}/{phone_number_id}?fields=display_phone_number,verified_name,quality_rating,code_verification_status,account_mode"
        headers = {"Authorization": f"Bearer {access_token}"}
        return self._execute_with_retry(url, method="GET", headers=headers)

    def exchange_embedded_signup_code(
        self,
        *,
        code: str,
        app_id: str,
        app_secret: str,
        redirect_uri: Optional[str] = None,
    ) -> dict[str, Any]:
        """Exchange Meta Embedded Signup OAuth code via POST form body."""
        if _allow_mock_shortcuts() and code.startswith("test_code_"):
            return {
                "access_token": f"test_token_{code}",
                "token_type": "bearer",
            }
        form: dict[str, str] = {
            "client_id": app_id,
            "client_secret": app_secret,
            "code": code,
        }
        if redirect_uri:
            form["redirect_uri"] = redirect_uri
        url = f"{GRAPH_API_BASE}/oauth/access_token"
        return self._execute_with_retry(url, method="POST", form_data=form)

    def subscribe_app_to_waba(self, *, waba_id: str, access_token: str) -> bool:
        """Subscribe our Meta App to the WABA's webhook events."""
        waba_id = self._safe_graph_id(waba_id, "waba_id")
        if _allow_mock_shortcuts() and (access_token.startswith("test_token_") or access_token == "mock_token"):
            return True
        url = f"{GRAPH_API_BASE}/{waba_id}/subscribed_apps"
        headers = {"Authorization": f"Bearer {access_token}"}
        res = self._execute_with_retry(url, method="POST", headers=headers, data={})
        return bool(res.get("success", True))

    def unsubscribe_app_from_waba(self, *, waba_id: str, access_token: str) -> bool:
        """Best-effort unsubscribe of our Meta App from the WABA's webhook events."""
        waba_id = self._safe_graph_id(waba_id, "waba_id")
        if _allow_mock_shortcuts() and (access_token.startswith("test_token_") or access_token == "mock_token"):
            return True
        url = f"{GRAPH_API_BASE}/{waba_id}/subscribed_apps"
        headers = {"Authorization": f"Bearer {access_token}"}
        res = self._execute_with_retry(url, method="DELETE", headers=headers, max_attempts=2)
        return bool(res.get("success", True))

    def fetch_waba_phone_numbers(
        self, *, waba_id: str, access_token: str
    ) -> list[dict[str, Any]]:
        """List WhatsApp Business phone numbers registered under a WABA."""
        waba_id = self._safe_graph_id(waba_id, "waba_id")
        if _allow_mock_shortcuts() and (access_token.startswith("test_token_") or access_token == "mock_token"):
            return [
                {
                    "id": "PHONE_EMBEDDED_TEST",
                    "display_phone_number": "+91 99999 88888",
                    "verified_name": "PONDO AI Test",
                    "quality_rating": "GREEN",
                }
            ]
        url = f"{GRAPH_API_BASE}/{waba_id}/phone_numbers?fields=id,display_phone_number,verified_name,quality_rating,code_verification_status"
        headers = {"Authorization": f"Bearer {access_token}"}
        res = self._execute_with_retry(url, method="GET", headers=headers)
        return list(res.get("data", []))

    def fetch_message_templates(
        self, *, waba_id: str, access_token: str
    ) -> list[dict[str, Any]]:
        """List approved WhatsApp message templates for this WABA."""
        waba_id = self._safe_graph_id(waba_id, "waba_id")
        if _allow_mock_shortcuts() and (access_token.startswith("test_token_") or access_token == "mock_token"):
            return [
                {
                    "name": "hello_world",
                    "language": "en_US",
                    "status": "APPROVED",
                    "category": "UTILITY",
                }
            ]
        url = f"{GRAPH_API_BASE}/{waba_id}/message_templates?fields=name,language,status,category&limit=50"
        headers = {"Authorization": f"Bearer {access_token}"}
        res = self._execute_with_retry(url, method="GET", headers=headers)
        return list(res.get("data", []))

    def send_text_message(
        self,
        *,
        phone_number_id: str,
        access_token: str,
        to_phone: str,
        message: str,
    ) -> dict[str, Any]:
        """Send a standard text message inside the customer care window."""
        phone_number_id = self._safe_graph_id(phone_number_id, "phone_number_id")
        target = _clean_phone(to_phone)
        if not target:
            raise ValueError("Recipient phone number cannot be empty.")
        if not message or not message.strip():
            raise ValueError("Message body cannot be empty.")

        if _allow_mock_shortcuts() and (access_token.startswith("test_token_") or access_token == "mock_token"):
            return {
                "messaging_product": "whatsapp",
                "contacts": [{"input": target, "wa_id": target}],
                "messages": [{"id": f"wamid.mock_{uuid.uuid4().hex}"}],
            }

        url = f"{GRAPH_API_BASE}/{phone_number_id}/messages"
        headers = {"Authorization": f"Bearer {access_token}"}
        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": target,
            "type": "text",
            "text": {
                "preview_url": False,
                "body": message.strip(),
            },
        }
        return self._execute_with_retry(
            url, method="POST", headers=headers, data=payload
        )

    def send_document(self, *, phone_number_id, access_token, to_phone, pdf, filename):
        import httpx
        target=_clean_phone(to_phone)
        if not target or not pdf.startswith(b"%PDF-") or len(pdf)>15*1024*1024:
            raise ValueError("Choose a PDF up to 15 MB.")
        base=f"{GRAPH_API_BASE}/{self._safe_graph_id(phone_number_id)}"
        headers={"Authorization":f"Bearer {access_token}"}
        require_live_transport()
        upload=httpx.post(base+"/media",headers=headers,data={"messaging_product":"whatsapp","type":"application/pdf"},
            files={"file":(filename,pdf,"application/pdf")},timeout=self.timeout,follow_redirects=False)
        upload.raise_for_status()
        key=self._safe_graph_id(upload.json()["id"])
        return self._execute_with_retry(base+"/messages",method="POST",headers=headers,data={
            "messaging_product":"whatsapp","to":target,"type":"document","document":{"id":key,"filename":filename}})

    def send_template_message(
        self,
        *,
        phone_number_id: str,
        access_token: str,
        to_phone: str,
        template_name: str,
        language_code: str = "en",
        components: Optional[list[dict[str, Any]]] = None,
    ) -> dict[str, Any]:
        """Send an approved WhatsApp template message."""
        phone_number_id = self._safe_graph_id(phone_number_id, "phone_number_id")
        target = _clean_phone(to_phone)
        if not target:
            raise ValueError("Recipient phone number cannot be empty.")

        if _allow_mock_shortcuts() and (access_token.startswith("test_token_") or access_token == "mock_token"):
            return {
                "messaging_product": "whatsapp",
                "contacts": [{"input": target, "wa_id": target}],
                "messages": [{"id": f"wamid.mock_tpl_{uuid.uuid4().hex}"}],
            }

        url = f"{GRAPH_API_BASE}/{phone_number_id}/messages"
        headers = {"Authorization": f"Bearer {access_token}"}
        template_obj: dict[str, Any] = {
            "name": template_name,
            "language": {"code": language_code},
        }
        if components:
            template_obj["components"] = components

        payload = {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": target,
            "type": "template",
            "template": template_obj,
        }
        return self._execute_with_retry(
            url, method="POST", headers=headers, data=payload
        )

    def mark_message_read(
        self,
        *,
        phone_number_id: str,
        access_token: str,
        message_id: str,
    ) -> bool:
        """Mark a received message as read (blue checkmarks)."""
        phone_number_id = self._safe_graph_id(phone_number_id, "phone_number_id")
        if _allow_mock_shortcuts() and (access_token.startswith("test_token_") or access_token == "mock_token"):
            return True

        url = f"{GRAPH_API_BASE}/{phone_number_id}/messages"
        headers = {"Authorization": f"Bearer {access_token}"}
        payload = {
            "messaging_product": "whatsapp",
            "status": "read",
            "message_id": message_id,
        }
        try:
            res = self._execute_request(url, method="POST", headers=headers, data=payload)
            return res.get("success", True)
        except Exception as exc:
            logger.warning("Failed to mark WhatsApp message %s as read: %s", message_id, exc)
            return False


# Singleton client
whatsapp_client = WhatsAppCloudClient()
