"""Transactional email delivery for verification codes.

Production uses Brevo SMTP (``smtp-relay.brevo.com``) by default, but any
standards-compliant SMTP relay works. Delivery is deliberately optional: when
it is not configured, signup and invitations fail with a clear 503 instead of
pretending an email was sent. Codes are never logged or returned by the API.
"""

from __future__ import annotations

import html
import logging
import smtplib
import socket
import ssl
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid, parseaddr
from typing import Optional

from config.settings import settings

logger = logging.getLogger(__name__)

BREVO_SMTP_HOST = "smtp-relay.brevo.com"
SUPPORTED_PROVIDERS = frozenset({"brevo", "smtp"})
_LOCAL_DOMAINS = frozenset({"localhost", "localhost.localdomain", "local"})
_PLACEHOLDER_MARKERS = (
    "changeme",
    "change-me",
    "replace-me",
    "replace_me",
    "your-",
    "your_",
    "placeholder",
)


class EmailNotConfigured(Exception):
    """Raised when no usable SMTP transport is configured."""


class EmailDeliveryError(Exception):
    """Raised when the provider rejects or cannot deliver the message."""


@dataclass(frozen=True)
class SmtpConfig:
    provider: str
    host: str
    port: int
    username: str
    password: str
    use_tls: bool
    use_ssl: bool
    from_header: str
    from_address: str


@dataclass(frozen=True)
class EmailStatus:
    provider: str
    host: str
    port: int
    use_tls: bool
    use_ssl: bool
    configured: bool
    problems: tuple[str, ...]


def _provider() -> str:
    return (settings.email_provider or "").strip().lower()


def _effective_host() -> str:
    configured = (settings.smtp_host or "").strip()
    if configured:
        return configured
    if _provider() == "brevo":
        return BREVO_SMTP_HOST
    return ""


def _is_loopback(host: str) -> bool:
    value = (host or "").strip().lower()
    return value in {"localhost", "::1", "[::1]"} or value.startswith("127.")


def _looks_placeholder(value: str) -> bool:
    lowered = (value or "").strip().lower()
    if not lowered:
        return True
    if lowered in {"password", "secret", "smtp-key", "api-key"}:
        return True
    return any(marker in lowered for marker in _PLACEHOLDER_MARKERS)


def _parse_sender() -> tuple[str, str]:
    """Return ``(display_name, address)`` or ``("", "")`` if invalid."""
    raw = (settings.email_from or "").strip()
    if not raw or "\r" in raw or "\n" in raw:
        return "", ""
    display_name, address = parseaddr(raw)
    address = (address or "").strip()
    if not address or "@" not in address:
        return "", ""
    local, _, domain = address.rpartition("@")
    if not local or not domain or any(ch.isspace() for ch in address):
        return "", ""
    return display_name.strip(), address


def _sender_domain(address: str) -> str:
    return address.rpartition("@")[2].strip().lower()


def email_configuration_problems() -> list[str]:
    """Return human-readable configuration problems without secret values."""
    provider = _provider()
    if provider not in SUPPORTED_PROVIDERS:
        return [
            "Set ESTATEIQ_EMAIL_PROVIDER to 'brevo' (recommended) or 'smtp'."
        ]

    problems: list[str] = []
    host = _effective_host()

    if provider == "brevo":
        if not host:
            problems.append("Brevo SMTP host is missing.")
        if not (settings.smtp_username or "").strip():
            problems.append(
                "ESTATEIQ_SMTP_USERNAME must be your Brevo account login."
            )
        if _looks_placeholder(settings.smtp_password):
            problems.append(
                "ESTATEIQ_SMTP_PASSWORD must be a Brevo SMTP key, not a placeholder."
            )
    else:
        if not host:
            problems.append("ESTATEIQ_SMTP_HOST is missing.")
        if (
            not (settings.smtp_username or "").strip()
            and not settings.smtp_allow_anonymous
            and not _is_loopback(host)
        ):
            problems.append(
                "ESTATEIQ_SMTP_USERNAME is required unless the relay uses an IP allowlist."
            )
        if (settings.smtp_username or "").strip() and _looks_placeholder(
            settings.smtp_password
        ):
            problems.append("ESTATEIQ_SMTP_PASSWORD is missing or still a placeholder.")

    if not 0 < int(settings.smtp_port) < 65536:
        problems.append("ESTATEIQ_SMTP_PORT must be between 1 and 65535.")
    if settings.smtp_use_tls and settings.smtp_use_ssl:
        problems.append(
            "ESTATEIQ_SMTP_USE_TLS and ESTATEIQ_SMTP_USE_SSL cannot both be true."
        )
    if (
        not settings.smtp_use_tls
        and not settings.smtp_use_ssl
        and not _is_loopback(host)
    ):
        problems.append(
            "SMTP must use STARTTLS or implicit TLS for a non-local host."
        )

    _, address = _parse_sender()
    if not address:
        problems.append(
            "ESTATEIQ_EMAIL_FROM must be a valid address, for example "
            "'PONDO <no-reply@yourdomain.com>'."
        )

    return problems


def production_email_problems() -> list[str]:
    """Additional checks that only apply to a production deployment."""
    problems = email_configuration_problems()
    provider = _provider()
    _, address = _parse_sender()

    if address:
        domain = _sender_domain(address)
        if domain in _LOCAL_DOMAINS or domain.endswith(".local"):
            problems.append(
                "ESTATEIQ_EMAIL_FROM must use a real domain verified with Brevo."
            )

    if provider == "smtp" and not (settings.smtp_username or "").strip():
        if not settings.smtp_allow_anonymous:
            problems.append("Production SMTP requires authentication.")

    return problems


def email_is_configured() -> bool:
    return not email_configuration_problems()


def email_status() -> EmailStatus:
    problems = tuple(email_configuration_problems())
    return EmailStatus(
        provider=_provider() or "(disabled)",
        host=_effective_host(),
        port=int(settings.smtp_port),
        use_tls=bool(settings.smtp_use_tls),
        use_ssl=bool(settings.smtp_use_ssl),
        configured=not problems,
        problems=problems,
    )


def ensure_configured() -> None:
    problems = email_configuration_problems()
    if not problems:
        return
    for problem in problems:
        logger.error("Email configuration problem: %s", problem)
    raise EmailNotConfigured(
        "Email delivery is not configured on this server. Contact the administrator."
    )


def _smtp_config() -> SmtpConfig:
    ensure_configured()
    display_name, address = _parse_sender()
    return SmtpConfig(
        provider=_provider(),
        host=_effective_host(),
        port=int(settings.smtp_port),
        username=(settings.smtp_username or "").strip(),
        password=settings.smtp_password or "",
        use_tls=bool(settings.smtp_use_tls),
        use_ssl=bool(settings.smtp_use_ssl),
        from_header=formataddr((display_name or "PONDO", address)),
        from_address=address,
    )


def _purpose_phrase(purpose: str, workspace_name: Optional[str]) -> str:
    if purpose == "signup":
        return "finish creating your PONDO workspace"
    if purpose == "invite":
        if workspace_name:
            return f"join the {workspace_name} workspace on PONDO"
        return "join a workspace on PONDO"
    return "continue with PONDO"


def _build_message(
    *,
    to_email: str,
    code: str,
    purpose: str,
    workspace_name: Optional[str],
    expires_minutes: int,
) -> EmailMessage:
    smtp = _smtp_config()
    phrase = _purpose_phrase(purpose, workspace_name)
    subject = "Your PONDO verification code"
    text = (
        f"Your PONDO verification code is {code}.\n\n"
        f"Use it to {phrase}. It expires in {expires_minutes} minutes.\n\n"
        "If you did not request this email, you can ignore it. "
        "PONDO will never ask you for this code by phone or chat.\n"
    )
    escaped_code = html.escape(code)
    escaped_phrase = html.escape(phrase)
    html_body = f"""<!doctype html>
<html>
  <body style="margin:0;padding:0;background:#171411;font-family:Arial,Helvetica,sans-serif;">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#171411;padding:32px 16px;">
      <tr>
        <td align="center">
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:480px;background:#211b17;border:1px solid #3b3028;border-radius:20px;padding:32px;">
            <tr>
              <td style="color:#f5eee6;font-size:22px;font-weight:700;letter-spacing:-0.02em;padding-bottom:8px;">
                pondo
              </td>
            </tr>
            <tr>
              <td style="color:#a69a90;font-size:14px;line-height:1.6;padding-bottom:24px;">
                Use this code to {escaped_phrase}.
              </td>
            </tr>
            <tr>
              <td align="center" style="background:#171411;border:1px solid #3b3028;border-radius:14px;padding:22px 12px;color:#e8b99a;font-size:34px;font-weight:700;letter-spacing:10px;">
                {escaped_code}
              </td>
            </tr>
            <tr>
              <td style="color:#a69a90;font-size:12px;line-height:1.7;padding-top:22px;">
                This code expires in {expires_minutes} minutes. If you did not
                request it, ignore this email. PONDO will never ask for the code
                by phone or chat.
              </td>
            </tr>
          </table>
        </td>
      </tr>
    </table>
  </body>
</html>"""

    message = _new_message(smtp, to_email, subject)
    message.set_content(text)
    message.add_alternative(html_body, subtype="html")
    return message


def _new_message(
    smtp: SmtpConfig, to_email: str, subject: str
) -> EmailMessage:
    recipient = (to_email or "").strip()
    if not recipient or "\r" in recipient or "\n" in recipient or "@" not in recipient:
        raise EmailDeliveryError("The recipient address is not valid.")
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = smtp.from_header
    message["To"] = recipient
    message["Date"] = formatdate(localtime=False)
    message["Message-ID"] = make_msgid(domain=_sender_domain(smtp.from_address) or None)
    message["Auto-Submitted"] = "auto-generated"
    message["X-Auto-Response-Suppress"] = "All"
    return message


def _build_test_message(to_email: str) -> EmailMessage:
    smtp = _smtp_config()
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    subject = "PONDO email configuration test"
    text = (
        "This is a test message from PONDO.\n\n"
        f"Sent at {stamp}. If you received it, SMTP delivery is working.\n"
        "No verification code is included in this message.\n"
    )
    html_body = f"""<!doctype html>
<html><body style="font-family:Arial,Helvetica,sans-serif;padding:24px;">
  <h2 style="margin:0 0 12px;">PONDO email test</h2>
  <p>This is a test message from PONDO.</p>
  <p>Sent at {html.escape(stamp)}. If you received it, SMTP delivery is working.</p>
  <p style="color:#666;">No verification code is included in this message.</p>
</body></html>"""
    message = _new_message(smtp, to_email, subject)
    message.set_content(text)
    message.add_alternative(html_body, subtype="html")
    return message


_dev_sink = None
_dev_sink_thread: Optional[threading.Thread] = None
_dev_sink_lock = threading.Lock()
_dev_sink_map: dict = {}


def ensure_dev_mail_sink_running() -> bool:
    """Ensure a local SMTP sink is listening on loopback during development.

    Only operates when ``settings.is_production`` is False, ``email_provider``
    is "smtp", and the host is a loopback address (e.g. 127.0.0.1). If a server
    is already listening on that port (such as an external dev_mail_sink.py or
    test fixture), this is a no-op. Returns True if a sink is available.
    """
    global _dev_sink, _dev_sink_thread, _dev_sink_map
    if settings.is_production:
        return False
    if _provider() != "smtp":
        return False
    host = _effective_host()
    if not _is_loopback(host):
        return False

    port = int(settings.smtp_port)

    # First probe if the port is already open and accepting connections
    try:
        with socket.create_connection((host, port), timeout=0.3):
            return True
    except (OSError, ConnectionRefusedError):
        pass

    with _dev_sink_lock:
        # Re-check after acquiring lock
        try:
            with socket.create_connection((host, port), timeout=0.3):
                return True
        except (OSError, ConnectionRefusedError):
            pass

        try:
            from tools.dev_mail_sink import DevMailSink
            import asyncore

            _dev_sink_map.clear()
            _dev_sink = DevMailSink(
                (host, port), None, decode_data=True, map=_dev_sink_map
            )
            _dev_sink_thread = threading.Thread(
                target=asyncore.loop,
                kwargs={"timeout": 0.2, "map": _dev_sink_map},
                daemon=True,
                name="dev-mail-sink",
            )
            _dev_sink_thread.start()
            logger.info("Local development SMTP sink active on %s:%d", host, port)
            return True
        except Exception as exc:
            logger.warning(
                "Could not auto-start local dev mail sink on %s:%d: %s",
                host,
                port,
                exc,
            )
            return False


def stop_dev_mail_sink() -> None:
    """Cleanly stop the embedded development SMTP sink if one was started."""
    global _dev_sink, _dev_sink_thread, _dev_sink_map
    with _dev_sink_lock:
        if _dev_sink is not None:
            try:
                _dev_sink.close()
            except Exception:
                pass
            _dev_sink = None
            _dev_sink_thread = None
            _dev_sink_map.clear()


def _deliver(smtp: SmtpConfig, message: EmailMessage) -> None:
    try:
        if smtp.use_ssl:
            context = ssl.create_default_context()
            with smtplib.SMTP_SSL(
                smtp.host,
                smtp.port,
                timeout=settings.email_timeout_seconds,
                context=context,
            ) as server:
                server.ehlo()
                if smtp.username:
                    server.login(smtp.username, smtp.password)
                server.send_message(message)
            return

        with smtplib.SMTP(
            smtp.host,
            smtp.port,
            timeout=settings.email_timeout_seconds,
        ) as server:
            server.ehlo()
            if smtp.use_tls:
                server.starttls(context=ssl.create_default_context())
                server.ehlo()
            if smtp.username:
                server.login(smtp.username, smtp.password)
            server.send_message(message)
    except smtplib.SMTPAuthenticationError as exc:
        logger.error(
            "SMTP authentication failed for provider=%s (code=%s)",
            smtp.provider,
            getattr(exc, "smtp_code", "unknown"),
        )
        raise EmailDeliveryError(
            "We could not send the verification email. Try again in a moment."
        ) from exc
    except (OSError, smtplib.SMTPException) as exc:
        logger.error(
            "SMTP delivery failed for provider=%s (%s)",
            smtp.provider,
            type(exc).__name__,
        )
        raise EmailDeliveryError(
            "We could not send the verification email. Try again in a moment."
        ) from exc


def send_verification_code(
    *,
    to_email: str,
    code: str,
    purpose: str,
    workspace_name: Optional[str] = None,
    expires_minutes: Optional[int] = None,
) -> None:
    """Send a 6-digit code over the configured SMTP transport.

    Raises :class:`EmailNotConfigured` or :class:`EmailDeliveryError`. The code
    is never included in exceptions or logs.
    """
    smtp = _smtp_config()
    minutes = expires_minutes or settings.email_code_ttl_minutes
    message = _build_message(
        to_email=to_email,
        code=code,
        purpose=purpose,
        workspace_name=workspace_name,
        expires_minutes=minutes,
    )
    _deliver(smtp, message)


def send_test_email(*, to_email: str) -> None:
    """Send a non-secret configuration test message."""
    smtp = _smtp_config()
    _deliver(smtp, _build_test_message(to_email))
