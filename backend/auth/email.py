"""Transactional email delivery for verification codes.

Only SMTP is supported because it works with Resend, SES, Postmark, Gmail and
self-hosted relays without adding a vendor SDK. Delivery is deliberately
optional: when it is not configured, signup and invitations fail with a clear
503 instead of pretending an email was sent. Codes are never logged.
"""

from __future__ import annotations

import html
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, parseaddr
from typing import Optional

from config.settings import settings


class EmailNotConfigured(Exception):
    """Raised when no usable SMTP transport is configured."""


class EmailDeliveryError(Exception):
    """Raised when the provider rejects or cannot deliver the message."""


def email_is_configured() -> bool:
    provider = (settings.email_provider or "").strip().lower()
    return (
        provider == "smtp"
        and bool((settings.smtp_host or "").strip())
        and bool((settings.email_from or "").strip())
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

    message = EmailMessage()
    message["Subject"] = subject
    display_name, address = parseaddr(settings.email_from)
    message["From"] = formataddr((display_name or "PONDO", address or settings.email_from))
    message["To"] = to_email
    message.set_content(text)
    message.add_alternative(html_body, subtype="html")
    return message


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
    if not email_is_configured():
        raise EmailNotConfigured(
            "Email delivery is not configured. Add the ESTATEIQ_SMTP_* settings "
            "before creating an account or inviting a teammate."
        )

    minutes = expires_minutes or settings.email_code_ttl_minutes
    message = _build_message(
        to_email=to_email,
        code=code,
        purpose=purpose,
        workspace_name=workspace_name,
        expires_minutes=minutes,
    )

    try:
        if settings.smtp_use_ssl:
            context = ssl.create_default_context()
            with smtplib.SMTP_SSL(
                settings.smtp_host,
                settings.smtp_port,
                timeout=15,
                context=context,
            ) as server:
                if settings.smtp_username:
                    server.login(settings.smtp_username, settings.smtp_password)
                server.send_message(message)
        else:
            with smtplib.SMTP(
                settings.smtp_host,
                settings.smtp_port,
                timeout=15,
            ) as server:
                server.ehlo()
                if settings.smtp_use_tls:
                    server.starttls(context=ssl.create_default_context())
                    server.ehlo()
                if settings.smtp_username:
                    server.login(settings.smtp_username, settings.smtp_password)
                server.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        raise EmailDeliveryError(
            "We could not send the verification email. Try again in a moment."
        ) from exc
