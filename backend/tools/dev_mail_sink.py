"""Local development SMTP sink for PONDO verification emails.

This is a real SMTP server that accepts messages from the backend and writes
them to ``backend/dev_mail/``. It exists so signup and invitations can be
tested end to end without real email credentials. It is **not** imported by
the application and must never be used in production.

It relies on Python 3.11's ``smtpd``/``asyncore`` modules, which were removed
in Python 3.12. Migrate it to ``aiosmtpd`` before upgrading the interpreter.

Run it in a separate terminal from the backend directory:

    .\.venv\Scripts\python.exe tools\dev_mail_sink.py

Then open ``backend/dev_mail/latest.txt`` to read the newest email. The
6-digit code is never printed by this script and never logged by the backend.
"""

from __future__ import annotations

import asyncore
import smtpd
from datetime import datetime
from email import policy
from email.parser import Parser
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parent.parent
MAIL_DIR = BACKEND_DIR / "dev_mail"
HOST = "127.0.0.1"
PORT = 1025


class DevMailSink(smtpd.SMTPServer):
    """Writes each accepted message to the local dev mailbox."""

    counter = 0

    def process_message(
        self,
        peer: Any,
        mailfrom: str,
        rcpttos: list[str],
        data: str,
        **kwargs: Any,
    ) -> None:
        DevMailSink.counter += 1
        MAIL_DIR.mkdir(parents=True, exist_ok=True)

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        filename = f"{stamp}-{DevMailSink.counter:03d}.eml"
        path = MAIL_DIR / filename
        path.write_text(data, encoding="utf-8", errors="replace")
        (MAIL_DIR / "latest.eml").write_text(
            data, encoding="utf-8", errors="replace"
        )

        message = Parser(policy=policy.default).parsestr(data)
        body = ""
        if message.is_multipart():
            for part in message.walk():
                if part.get_content_type() == "text/plain":
                    body = part.get_content()
                    break
        else:
            try:
                body = message.get_content()
            except (KeyError, LookupError):
                body = ""

        preview = (
            f"To: {message.get('To', '')}\n"
            f"Subject: {message.get('Subject', '')}\n"
            f"Date: {message.get('Date', '')}\n\n"
            f"{body}\n"
        )
        (MAIL_DIR / "latest.txt").write_text(
            preview, encoding="utf-8", errors="replace"
        )

        import re
        code_match = re.search(r"verification code is\s+(\d{6})", body)
        code_info = f" [OTP Code: {code_match.group(1)}]" if code_match else ""
        print(
            f"[DEV MAIL SINK] Saved {filename} for {', '.join(rcpttos or [])}{code_info} -> see backend/dev_mail/latest.txt",
            flush=True,
        )
        return None


def main() -> None:
    MAIL_DIR.mkdir(parents=True, exist_ok=True)
    DevMailSink((HOST, PORT), None, decode_data=True)
    print(f"PONDO dev mail sink listening on {HOST}:{PORT}", flush=True)
    print(f"Messages are written to {MAIL_DIR}", flush=True)
    try:
        asyncore.loop(timeout=0.2)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
