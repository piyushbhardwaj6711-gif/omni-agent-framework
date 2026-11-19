"""Send a real SMTP test message and report configuration problems.

Usage (from ``backend``)::

    .\\.venv\\Scripts\\python.exe tools\\check_email.py you@example.com

This prints the provider, host, port, and TLS mode, but never the username,
password, API key, or message contents. Run it after changing ``.env`` and
restarting the backend.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from auth import email as email_delivery  # noqa: E402


def _smtp_codes(exc: BaseException) -> list[int]:
    codes: list[int] = []
    cause: BaseException | None = exc.__cause__
    while cause is not None:
        code = getattr(cause, "smtp_code", None)
        if isinstance(code, int):
            codes.append(code)
        cause = cause.__cause__
    return codes


def _provider_hint(exc: BaseException) -> str | None:
    """Explain the common Brevo/SMTP rejections without printing secrets."""
    codes = set(_smtp_codes(exc))
    if 535 in codes:
        return (
            "The provider rejected the SMTP login/key (535). For Brevo:\n"
            "  1. Open Settings > SMTP & API > SMTP and copy the Login value.\n"
            "  2. Generate a new SMTP key there and copy it immediately.\n"
            "  3. Put the Login in ESTATEIQ_SMTP_USERNAME and the key in\n"
            "     ESTATEIQ_SMTP_PASSWORD. Do not use your account password or\n"
            "     an API key.\n"
            "  4. Confirm transactional email is active and, if authorized IPs\n"
            "     are enabled, add this machine's public IP in Brevo.\n"
            "  5. Re-run this tool."
        )
    if codes & {550, 553}:
        return (
            "The provider rejected the sender address. Verify the sender or the\n"
            "whole sending domain in Brevo, and make sure ESTATEIQ_EMAIL_FROM is\n"
            "a verified address. Never use the @smtp-brevo.com login as the From\n"
            "address."
        )
    if 421 in codes:
        return (
            "The provider is rate-limiting or temporarily refusing connections.\n"
            "Wait a few minutes and check your Brevo sending limits."
        )
    return None


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Check PONDO SMTP settings and send a test email."
    )
    parser.add_argument(
        "recipient",
        help="Address that should receive the test message.",
    )
    args = parser.parse_args()

    status = email_delivery.email_status()
    print(f"provider: {status.provider}")
    print(f"host: {status.host or '(missing)'}")
    print(f"port: {status.port}")
    print(f"STARTTLS: {status.use_tls}")
    print(f"implicit TLS: {status.use_ssl}")
    print(f"configured: {status.configured}")

    if status.problems:
        print("\nProblems:")
        for problem in status.problems:
            print(f"  - {problem}")
        print("\nNo message was sent.")
        return 2

    try:
        email_delivery.send_test_email(to_email=args.recipient)
    except email_delivery.EmailNotConfigured as exc:
        print(f"\nNot configured: {exc}")
        return 2
    except email_delivery.EmailDeliveryError as exc:
        print(f"\nDelivery failed: {exc}")
        hint = _provider_hint(exc)
        if hint:
            print(f"\n{hint}")
        return 1

    print(f"\nTest message accepted by SMTP for {args.recipient}.")
    print("Check the inbox and the provider's delivery log.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
