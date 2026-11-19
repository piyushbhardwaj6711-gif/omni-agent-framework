"""End-to-end verification of signup, email codes, and workspace invitations.

Two throwaway uvicorn instances run against dedicated SQLite databases:

1. Email-enabled server (port 8020) with a local SMTP sink (port 8025).
   Verifies public signup, hashed single-use codes, resend invalidation,
   attempt limits, login blocking before verification, invitation acceptance,
   role-restricted invitations, and member visibility.
2. Server without email configuration (port 8021). Verifies signup and
   invitations fail honestly with ``email_not_configured`` and create no rows.

The developer database (``pondo.db``) is never touched.
"""

from __future__ import annotations

import os
import re
import smtpd
import smtplib
import sqlite3
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from email import policy
from email.parser import Parser
from pathlib import Path
from unittest import mock

import asyncore
import httpx

# The suite runs as a script, so make the backend package importable.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from auth import email as email_delivery
from auth.security import auth_rate_limiter, record_email_issued
from config.production import (
    ProductionConfigError,
    production_configuration_problems,
    validate_production_settings,
)
from config.settings import settings

BACKEND_DIR = Path(__file__).resolve().parent.parent
TEST_DB = BACKEND_DIR / "pondo_signup_test.db"
NO_EMAIL_DB = BACKEND_DIR / "pondo_signup_noemail_test.db"

AUTH_PORT = 8020
NO_EMAIL_PORT = 8021
SMTP_PORT = 8025
AUTH_BASE = f"http://127.0.0.1:{AUTH_PORT}"
NO_EMAIL_BASE = f"http://127.0.0.1:{NO_EMAIL_PORT}"

OWNER_EMAIL = "signup.owner@pondo.dev"
OWNER_PASSWORD = "Pondo-Signup-2026"
TEAMMATE_EMAIL = "signup.teammate@pondo.dev"
VIEWER_EMAIL = "signup.viewer@pondo.dev"
ADMIN_EMAIL = "signup.admin@pondo.dev"
MANAGER_EMAIL = "signup.manager@pondo.dev"
ATTEMPTS_EMAIL = "signup.attempts@pondo.dev"
NO_EMAIL_OWNER = "noemail.owner@pondo.dev"

JWT_SECRET = "signup-flow-test-secret-not-for-production-0123456789abcdef"

failures: list[str] = []
checks_run = 0
sink_messages: list[str] = []


def check(condition: bool, label: str) -> None:
    global checks_run
    checks_run += 1
    if condition:
        print(f"  [PASS] {label}")
    else:
        print(f"  [FAIL] {label}")
        failures.append(label)


def check_status(response: httpx.Response, expected: int, label: str) -> bool:
    ok = response.status_code == expected
    check(ok, label)
    if not ok:
        print(
            f"         expected {expected}, got {response.status_code}: "
            f"{response.text[:300]}"
        )
    return ok


def cleanup_db(path: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        target = Path(str(path) + suffix)
        for _ in range(10):
            if not target.exists():
                break
            try:
                target.unlink()
                break
            except PermissionError:
                time.sleep(0.3)


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def wait_for_server(base: str, client: httpx.Client) -> None:
    deadline = time.time() + 40
    while time.time() < deadline:
        try:
            if client.get(f"{base}/health", timeout=1.0).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    raise RuntimeError(f"Test server {base} did not become healthy in time.")


def wait_for_messages(count: int, timeout: float = 12.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if len(sink_messages) >= count:
            return True
        time.sleep(0.05)
    return False


def extract_code(raw: str) -> str | None:
    message = Parser(policy=policy.default).parsestr(raw)
    plain: str | None = None
    if message.is_multipart():
        for part in message.walk():
            if part.get_content_type() == "text/plain":
                plain = part.get_content()
                break
    else:
        try:
            plain = message.get_content()
        except (KeyError, LookupError):
            plain = None

    if plain:
        match = re.search(r"verification code is\s+(\d{6})", plain)
        if match:
            return match.group(1)

    match = re.search(r"verification code is[^0-9]{0,40}(\d{6})", raw)
    return match.group(1) if match else None


def start_server(
    port: int, db_filename: str, *, email_enabled: bool
) -> subprocess.Popen:
    env = os.environ.copy()
    env.update(
        {
            "ESTATEIQ_DATABASE_URL": f"sqlite:///./{db_filename}",
            "ESTATEIQ_AUTH_REQUIRED": "true",
            "ESTATEIQ_JWT_SECRET": JWT_SECRET,
            "ESTATEIQ_DEBUG": "false",
            "ESTATEIQ_LOGIN_RATE_LIMIT_PER_IP": "1000",
            "ESTATEIQ_LOGIN_RATE_LIMIT_PER_EMAIL": "1000",
            "ESTATEIQ_RESEND_COOLDOWN_SECONDS": "5",
        }
    )
    if email_enabled:
        env.update(
            {
                "ESTATEIQ_EMAIL_PROVIDER": "smtp",
                "ESTATEIQ_EMAIL_FROM": "PONDO <no-reply@pondo.test>",
                "ESTATEIQ_SMTP_HOST": "127.0.0.1",
                "ESTATEIQ_SMTP_PORT": str(SMTP_PORT),
                "ESTATEIQ_SMTP_USERNAME": "",
                "ESTATEIQ_SMTP_PASSWORD": "",
                "ESTATEIQ_SMTP_USE_TLS": "false",
                "ESTATEIQ_SMTP_USE_SSL": "false",
            }
        )
    else:
        # Empty strings override any local .env SMTP settings so this server
        # genuinely has no email transport.
        env.update(
            {
                "ESTATEIQ_EMAIL_PROVIDER": "",
                "ESTATEIQ_SMTP_HOST": "",
                "ESTATEIQ_EMAIL_FROM": "",
            }
        )

    return subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=str(BACKEND_DIR),
        env=env,
    )


def stop_server(process: subprocess.Popen | None) -> None:
    if process is None:
        return
    try:
        process.terminate()
        process.wait(timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        try:
            process.kill()
        except OSError:
            pass


class SmtpSink(smtpd.SMTPServer):
    def process_message(self, peer, mailfrom, rcpttos, data, **kwargs):
        sink_messages.append(data)
        return None


def start_sink() -> SmtpSink:
    server = SmtpSink(("127.0.0.1", SMTP_PORT), None, decode_data=True)
    thread = threading.Thread(
        target=asyncore.loop, kwargs={"timeout": 0.2}, daemon=True
    )
    thread.start()
    return server


@contextmanager
def override_settings(**values):
    """Temporarily override the settings singleton for an in-process check."""
    original = {key: getattr(settings, key) for key in values}
    try:
        for key, value in values.items():
            setattr(settings, key, value)
        yield
    finally:
        for key, value in original.items():
            setattr(settings, key, value)


class CapturingSmtp:
    """Minimal SMTP double that records how Brevo would be contacted."""

    instances: list["CapturingSmtp"] = []

    def __init__(self, host, port, timeout=None, context=None) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self.starttls_called = False
        self.logged_in: tuple[str, str] | None = None
        self.sent = None
        CapturingSmtp.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc_info) -> bool:
        return False

    def ehlo(self) -> None:
        return None

    def starttls(self, context=None) -> None:
        self.starttls_called = True

    def login(self, username: str, password: str) -> None:
        self.logged_in = (username, password)

    def send_message(self, message) -> None:
        self.sent = message


def run_email_transport_tests() -> None:
    """Provider configuration, failure mapping, and production guards."""
    print("\n--- 0. SMTP / Brevo / production configuration ---")
    probe_code = "123456"

    local_smtp = {
        "email_provider": "smtp",
        "email_from": "PONDO <no-reply@pondo.test>",
        "smtp_host": "127.0.0.1",
        "smtp_port": 1,
        "smtp_username": "",
        "smtp_password": "",
        "smtp_use_tls": False,
        "smtp_use_ssl": False,
        "smtp_allow_anonymous": False,
    }

    # Unreachable transport: honest error, no code or secret in logs.
    with override_settings(**local_smtp):
        with mock.patch.object(email_delivery.logger, "error") as log_error:
            try:
                email_delivery.send_verification_code(
                    to_email="delivery.probe@pondo.dev",
                    code=probe_code,
                    purpose="signup",
                )
            except email_delivery.EmailDeliveryError as exc:
                check(True, "unreachable SMTP raises EmailDeliveryError")
                check(
                    probe_code not in str(exc),
                    "delivery error never contains the code",
                )
            else:
                check(False, "unreachable SMTP raises EmailDeliveryError")
            logged = " ".join(
                str(part)
                for call in log_error.call_args_list
                for part in call.args
            )
            check(
                probe_code not in logged,
                "delivery logs never contain the code",
            )

        class RejectingSmtp:
            def __init__(self, *args, **kwargs) -> None:
                pass

            def __enter__(self):
                return self

            def __exit__(self, *exc_info) -> bool:
                return False

            def ehlo(self) -> None:
                return None

            def login(self, username: str, password: str) -> None:
                raise smtplib.SMTPAuthenticationError(535, b"invalid credentials")

            def send_message(self, message) -> None:
                raise AssertionError("message must not be sent after auth failure")

        settings.smtp_username = "fake-user"
        settings.smtp_password = "fake-password"
        with mock.patch.object(email_delivery.logger, "error") as log_error:
            with mock.patch.object(email_delivery.smtplib, "SMTP", RejectingSmtp):
                try:
                    email_delivery.send_verification_code(
                        to_email="delivery.probe@pondo.dev",
                        code=probe_code,
                        purpose="signup",
                    )
                except email_delivery.EmailDeliveryError as exc:
                    check(True, "SMTP auth failure raises EmailDeliveryError")
                    check(
                        probe_code not in str(exc),
                        "auth failure never contains the code",
                    )
                    check(
                        "fake-password" not in str(exc),
                        "auth failure never contains the password",
                    )
                else:
                    check(False, "SMTP auth failure raises EmailDeliveryError")
            logged = " ".join(
                str(part)
                for call in log_error.call_args_list
                for part in call.args
            )
            check(
                "fake-password" not in logged and probe_code not in logged,
                "auth-failure logs never contain the code or password",
            )

    # Brevo defaults: host is filled in, STARTTLS and login are used.
    brevo_settings = {
        "email_provider": "brevo",
        "email_from": "PONDO <no-reply@pondo.dev>",
        "smtp_host": "",
        "smtp_port": 587,
        "smtp_username": "owner@pondo.dev",
        "smtp_password": "xsmtpsib-test-key-123",
        "smtp_use_tls": True,
        "smtp_use_ssl": False,
        "smtp_allow_anonymous": False,
    }
    CapturingSmtp.instances.clear()
    with override_settings(**brevo_settings):
        status = email_delivery.email_status()
        check(
            status.configured and status.host == email_delivery.BREVO_SMTP_HOST,
            "Brevo provider resolves smtp-relay.brevo.com automatically",
        )
        check(
            status.port == 587 and status.use_tls and not status.use_ssl,
            "Brevo defaults to port 587 with STARTTLS",
        )
        with mock.patch.object(email_delivery.smtplib, "SMTP", CapturingSmtp):
            email_delivery.send_verification_code(
                to_email="brevo.probe@pondo.dev",
                code=probe_code,
                purpose="signup",
            )
        instance = CapturingSmtp.instances[-1]
        check(
            instance.host == email_delivery.BREVO_SMTP_HOST
            and instance.port == 587,
            "Brevo message goes to the relay on 587",
        )
        check(instance.starttls_called, "Brevo message upgrades to STARTTLS")
        check(
            instance.logged_in
            == ("owner@pondo.dev", "xsmtpsib-test-key-123"),
            "Brevo message authenticates with the SMTP login and key",
        )
        check(
            instance.sent is not None
            and instance.sent["To"] == "brevo.probe@pondo.dev"
            and probe_code not in str(instance.sent["Subject"]),
            "Brevo message has the right recipient and no code in the subject",
        )

        # Missing and placeholder credentials are rejected before connecting.
        settings.smtp_username = ""
        settings.smtp_password = ""
        problems = email_delivery.email_configuration_problems()
        check(
            not email_delivery.email_is_configured(),
            "Brevo without credentials is not considered configured",
        )
        check(
            any("USERNAME" in problem for problem in problems),
            "missing Brevo username is reported",
        )
        check(
            any("PASSWORD" in problem for problem in problems),
            "missing Brevo key is reported",
        )

        settings.smtp_username = "owner@pondo.dev"
        settings.smtp_password = "your-brevo-smtp-key"
        check(
            not email_delivery.email_is_configured(),
            "placeholder Brevo key is rejected",
        )

        settings.email_from = "PONDO <no-reply@pondo.dev>\nBcc: evil@pondo.dev"
        check(
            not email_delivery.email_is_configured(),
            "header injection in EMAIL_FROM is rejected",
        )

    # Production guard: development defaults and an unconfigured mailbox fail.
    bad_production = {
        "environment": "production",
        "debug": True,
        "auth_required": False,
        "jwt_secret": "short",
        "cookie_secure": False,
        "cors_origins": ["*"],
        "database_url": "sqlite:///./unsafe.db",
        "allow_sqlite_in_production": False,
        "email_provider": "",
        "email_from": "PONDO <no-reply@localhost>",
        "resend_cooldown_seconds": 0,
    }
    with override_settings(**bad_production):
        problems = production_configuration_problems()
        check(
            any("DEBUG" in problem for problem in problems),
            "production rejects debug mode",
        )
        check(
            any("AUTH_REQUIRED" in problem for problem in problems),
            "production requires auth_required",
        )
        check(
            any("JWT_SECRET" in problem for problem in problems),
            "production requires a strong JWT secret",
        )
        check(
            any("COOKIE_SECURE" in problem for problem in problems),
            "production requires secure cookies",
        )
        check(
            any("CORS" in problem for problem in problems),
            "production rejects wildcard CORS",
        )
        check(
            any("SQLite" in problem for problem in problems),
            "production rejects SQLite by default",
        )
        check(
            any("RESEND_COOLDOWN" in problem for problem in problems),
            "production requires the resend cooldown",
        )
        check(
            any("EMAIL_PROVIDER" in problem for problem in problems),
            "production requires email delivery",
        )
        try:
            validate_production_settings()
        except ProductionConfigError as exc:
            check(
                "Production configuration is incomplete" in str(exc),
                "production validation fails fast with an actionable message",
            )
        else:
            check(False, "production validation fails fast with an actionable message")

    good_production = {
        "environment": "production",
        "debug": False,
        "auth_required": True,
        "jwt_secret": "a" * 64,
        "email_code_secret": "",
        "cookie_secure": True,
        "cors_origins": ["https://app.pondo.dev"],
        "database_url": "postgresql+psycopg://pondo:strong@db:5432/pondo",
        "allow_sqlite_in_production": False,
        "access_token_minutes": 15,
        "refresh_token_days": 30,
        "email_code_ttl_minutes": 10,
        "email_code_max_attempts": 5,
        "resend_cooldown_seconds": 30,
        "email_provider": "brevo",
        "email_from": "PONDO <no-reply@pondo.dev>",
        "smtp_host": "",
        "smtp_port": 587,
        "smtp_username": "owner@pondo.dev",
        "smtp_password": "xsmtpsib-test-key-123",
        "smtp_use_tls": True,
        "smtp_use_ssl": False,
        "smtp_allow_anonymous": False,
    }
    with override_settings(**good_production):
        problems = production_configuration_problems()
        check(
            problems == [],
            f"hardened Brevo production settings pass validation ({problems})",
        )
        try:
            validate_production_settings()
        except ProductionConfigError as exc:
            check(False, f"valid production settings start cleanly: {exc}")
        else:
            check(True, "valid production settings start cleanly")

    # The server-side cooldown is independent of the UI countdown.
    cooldown_email = "cooldown.unit@pondo.dev"
    cooldown_key = f"resend:cooldown:signup:{cooldown_email}"
    with override_settings(resend_cooldown_seconds=60):
        auth_rate_limiter.reset(cooldown_key)
        record_email_issued("signup", cooldown_email)
        check(
            not auth_rate_limiter.allow(cooldown_key, 1, 60),
            "an issued email starts the server-side resend cooldown",
        )
        auth_rate_limiter.reset(cooldown_key)


def run_email_tests(client: httpx.Client) -> None:
    # ------------------------------------------------------- public signup
    print("\n--- 1. Public signup with email verification ---")
    status = client.get(f"{AUTH_BASE}/api/auth/status")
    check_status(status, 200, "status endpoint reachable")
    check(status.json()["setup_required"] is True, "empty database needs setup")

    weak = client.post(
        f"{AUTH_BASE}/api/auth/signup",
        json={
            "name": "Weak Password",
            "email": OWNER_EMAIL,
            "password": "short",
            "workspace_name": "Signup Test Co",
        },
    )
    check_status(weak, 422, "weak signup password rejected with 422")
    check(
        weak.json().get("detail", {}).get("code") == "weak_password",
        "weak password returns structured code",
    )

    signup = client.post(
        f"{AUTH_BASE}/api/auth/signup",
        json={
            "name": "Signup Owner",
            "email": OWNER_EMAIL,
            "password": OWNER_PASSWORD,
            "workspace_name": "Signup Test Co",
        },
    )
    if not check_status(signup, 202, "public signup accepted with 202"):
        return
    immediate_resend = client.post(
        f"{AUTH_BASE}/api/auth/resend-verification",
        json={"email": OWNER_EMAIL, "purpose": "signup"},
    )
    check_status(immediate_resend, 429, "immediate resend is blocked by the cooldown")
    check(
        immediate_resend.json().get("detail", {}).get("code") == "resend_too_soon",
        "cooldown rejection returns resend_too_soon",
    )
    check(
        immediate_resend.headers.get("Retry-After") == "5",
        "cooldown response includes Retry-After",
    )
    body = signup.json()
    check(body.get("status") == "verification_required", "signup reports verification_required")
    check(body.get("email") == OWNER_EMAIL, "signup echoes normalized email")
    check(body.get("purpose") == "signup", "signup challenge purpose is signup")
    check(body.get("expires_in") == 600, "signup challenge reports 10-minute TTL")
    check("code" not in body, "signup response never contains the code")
    check("password" not in body, "signup response never contains the password")

    check(wait_for_messages(1), "verification email delivered to SMTP sink")
    raw = sink_messages[0]
    message = Parser(policy=policy.default).parsestr(raw)
    check("PONDO verification code" in message["Subject"], "email subject mentions the code")
    check(message["To"] == OWNER_EMAIL, "email addressed to the signing-up user")
    check("no-reply@pondo.test" in message["From"], "email from address is configured sender")
    code = extract_code(raw)
    if not code:
        check(False, "6-digit code found in the email body")
        return
    check(re.fullmatch(r"\d{6}", code) is not None, "email contains a 6-digit code")
    check(code not in signup.text, "code is never returned by the API")

    # ------------------------------------------------------- stored hash
    print("\n--- 2. Code storage and account state ---")
    connection = sqlite3.connect(TEST_DB)
    try:
        user_row = connection.execute(
            "SELECT id, email_verified_at FROM users WHERE email = ?",
            (OWNER_EMAIL,),
        ).fetchone()
        check(user_row is not None, "pending user row created")
        check(user_row[1] is None, "user is unverified before the code is entered")
        membership_row = connection.execute(
            "SELECT role, status FROM memberships WHERE user_id = ?",
            (user_row[0],),
        ).fetchone()
        check(membership_row == ("owner", "pending"), "owner membership starts pending")
        hash_row = connection.execute(
            "SELECT code_hash, attempts, consumed_at FROM email_verifications "
            "WHERE email = ? AND purpose = 'signup'",
            (OWNER_EMAIL,),
        ).fetchone()
        check(hash_row is not None, "verification record stored")
        check(hash_row[0] != code, "plaintext code is not stored")
        check(
            len(hash_row[0]) == 64
            and all(ch in "0123456789abcdef" for ch in hash_row[0]),
            "stored code is an HMAC-SHA256 hex digest",
        )
        check(hash_row[1] == 0 and hash_row[2] is None, "code starts unused with zero attempts")
    finally:
        connection.close()

    # ------------------------------------------------------- login blocked
    print("\n--- 3. Login blocked before verification ---")
    blocked = client.post(
        f"{AUTH_BASE}/api/auth/login",
        json={"email": OWNER_EMAIL, "password": OWNER_PASSWORD},
    )
    check_status(blocked, 403, "unverified login rejected with 403")
    check(
        blocked.json().get("detail", {}).get("code") == "email_not_verified",
        "unverified login returns email_not_verified",
    )

    # ------------------------------------------------------- verification
    print("\n--- 4. Code verification ---")
    wrong_code = "000000" if code != "000000" else "111111"
    wrong = client.post(
        f"{AUTH_BASE}/api/auth/verify-email",
        json={"email": OWNER_EMAIL, "code": wrong_code},
    )
    check_status(wrong, 400, "wrong code rejected with 400")
    check(
        wrong.json().get("detail", {}).get("code") == "invalid_code",
        "wrong code returns invalid_code",
    )

    verified = client.post(
        f"{AUTH_BASE}/api/auth/verify-email",
        json={"email": OWNER_EMAIL, "code": code},
    )
    if not check_status(verified, 200, "correct code verifies the account"):
        return
    session = verified.json()
    check(session["user"]["email_verified"] is True, "response marks email verified")
    check(session["role"] == "owner", "signup owner receives the owner role")
    check(session["workspace"]["name"] == "Signup Test Co", "workspace name matches signup")
    check("access_token" in session, "verification issues an access token")
    check(
        client.cookies.get("pondo_refresh") is not None,
        "verification sets the httpOnly refresh cookie",
    )
    check(
        client.cookies.get("pondo_csrf") is not None,
        "verification sets the CSRF cookie",
    )

    replay = client.post(
        f"{AUTH_BASE}/api/auth/verify-email",
        json={"email": OWNER_EMAIL, "code": code},
    )
    check_status(replay, 409, "used code cannot verify an already-verified account")
    check(
        replay.json().get("detail", {}).get("code") == "already_verified",
        "replay returns already_verified",
    )

    duplicate = client.post(
        f"{AUTH_BASE}/api/auth/signup",
        json={
            "name": "Duplicate",
            "email": OWNER_EMAIL,
            "password": OWNER_PASSWORD,
            "workspace_name": "Another Co",
        },
    )
    check_status(duplicate, 409, "signup with a verified email is rejected")
    check(
        duplicate.json().get("detail", {}).get("code") == "email_in_use",
        "duplicate signup returns email_in_use",
    )

    owner_headers = auth_header(session["access_token"])
    owner_workspace_id = session["workspace"]["id"]

    # ------------------------------------------------------- members
    print("\n--- 5. Workspace members ---")
    members = client.get(
        f"{AUTH_BASE}/api/workspaces/current/members", headers=owner_headers
    )
    check_status(members, 200, "owner can list members")
    member_list = members.json()["members"]
    check(len(member_list) == 1, "only the owner is a member after signup")
    check(member_list[0]["email"] == OWNER_EMAIL, "member list shows the owner")
    check(member_list[0]["status"] == "active", "owner membership is active")
    check(member_list[0]["email_verified"] is True, "owner is marked verified")

    # ------------------------------------------------------- invitations
    print("\n--- 6. Invitations and role restrictions ---")
    invitations = client.get(
        f"{AUTH_BASE}/api/workspaces/current/invitations", headers=owner_headers
    )
    check_status(invitations, 200, "owner can list pending invitations")
    check(invitations.json()["invitations"] == [], "no pending invitations initially")

    owner_role = client.post(
        f"{AUTH_BASE}/api/workspaces/current/invitations",
        json={"email": "owner2@pondo.dev", "role": "owner"},
        headers=owner_headers,
    )
    check_status(owner_role, 422, "owner role cannot be granted by invitation")

    team_invite = client.post(
        f"{AUTH_BASE}/api/workspaces/current/invitations",
        json={"email": TEAMMATE_EMAIL, "role": "employee"},
        headers=owner_headers,
    )
    if not check_status(team_invite, 201, "owner can invite an employee"):
        return
    team_body = team_invite.json()
    check(team_body["invitation"]["status"] == "pending", "invitation starts pending")
    check(team_body["invitation"]["role"] == "employee", "invitation stores the role")
    check(team_body["expires_in"] == 600, "invitation code reports a 10-minute TTL")
    check(wait_for_messages(2), "invitation email delivered")
    team_code = extract_code(sink_messages[1])
    check(team_code is not None, "invitation email contains a code")

    pending = client.get(
        f"{AUTH_BASE}/api/workspaces/current/invitations", headers=owner_headers
    )
    pending_list = pending.json()["invitations"]
    check(len(pending_list) == 1, "pending invitation appears in the list")
    check(pending_list[0]["email"] == TEAMMATE_EMAIL, "pending invitation lists the address")

    members_after_invite = client.get(
        f"{AUTH_BASE}/api/workspaces/current/members", headers=owner_headers
    )
    check(
        len(members_after_invite.json()["members"]) == 1,
        "inviting does not create a member before acceptance",
    )

    # ------------------------------------------------------- accept invite
    print("\n--- 7. Accepting an invitation ---")
    if team_code:
        bad_accept = client.post(
            f"{AUTH_BASE}/api/auth/accept-invitation",
            json={
                "email": TEAMMATE_EMAIL,
                "code": "000000" if team_code != "000000" else "111111",
                "name": "Signup Teammate",
                "password": "Pondo-Teammate-2026",
            },
        )
        check_status(bad_accept, 400, "wrong invitation code is rejected")

        accepted = client.post(
            f"{AUTH_BASE}/api/auth/accept-invitation",
            json={
                "email": TEAMMATE_EMAIL,
                "code": team_code,
                "name": "Signup Teammate",
                "password": "Pondo-Teammate-2026",
            },
        )
        if check_status(accepted, 200, "invitation code creates the account"):
            teammate = accepted.json()
            check(teammate["role"] == "employee", "invited member receives the invited role")
            check(
                teammate["workspace"]["id"] == owner_workspace_id,
                "invited member joins the owner's workspace",
            )
            check(
                teammate["user"]["id"] != session["user"]["id"],
                "invitation creates a separate user",
            )

        reaccept = client.post(
            f"{AUTH_BASE}/api/auth/accept-invitation",
            json={
                "email": TEAMMATE_EMAIL,
                "code": team_code,
                "name": "Signup Teammate",
                "password": "Pondo-Teammate-2026",
            },
        )
        check_status(reaccept, 404, "accepted invitation cannot be reused")
        check(
            reaccept.json().get("detail", {}).get("code") == "invitation_not_found",
            "reused invitation returns invitation_not_found",
        )

        members_now = client.get(
            f"{AUTH_BASE}/api/workspaces/current/members", headers=owner_headers
        )
        emails = {member["email"] for member in members_now.json()["members"]}
        check(TEAMMATE_EMAIL in emails, "accepted member appears in the workspace")
        teammate_row = next(
            member
            for member in members_now.json()["members"]
            if member["email"] == TEAMMATE_EMAIL
        )
        check(teammate_row["role"] == "employee", "accepted member keeps the employee role")
        check(teammate_row["email_verified"] is True, "accepted member is verified")

    # ------------------------------------------------------- resend
    print("\n--- 8. Resend behavior ---")
    before = len(sink_messages)
    unknown_resend = client.post(
        f"{AUTH_BASE}/api/auth/resend-verification",
        json={"email": "unknown.person@pondo.dev", "purpose": "signup"},
    )
    check_status(unknown_resend, 202, "resend for unknown email returns the same 202")
    unknown_again = client.post(
        f"{AUTH_BASE}/api/auth/resend-verification",
        json={"email": "unknown.person@pondo.dev", "purpose": "signup"},
    )
    check_status(
        unknown_again,
        429,
        "second resend for an unknown email also hits the cooldown",
    )
    check(
        unknown_again.json().get("detail", {}).get("code") == "resend_too_soon",
        "unknown-email cooldown is indistinguishable from a real account",
    )
    time.sleep(0.5)
    check(
        len(sink_messages) == before,
        "resend for unknown email sends nothing (no enumeration)",
    )

    # ------------------------------------------------------- viewer + admin
    print("\n--- 9. Invitation RBAC ---")
    viewer_invite = client.post(
        f"{AUTH_BASE}/api/workspaces/current/invitations",
        json={"email": VIEWER_EMAIL, "role": "viewer"},
        headers=owner_headers,
    )
    if not check_status(viewer_invite, 201, "owner can invite a viewer"):
        return
    check(wait_for_messages(before + 1), "viewer invitation email delivered")
    viewer_code = extract_code(sink_messages[before])

    viewer_accept = client.post(
        f"{AUTH_BASE}/api/auth/accept-invitation",
        json={
            "email": VIEWER_EMAIL,
            "code": viewer_code,
            "name": "Signup Viewer",
            "password": "Pondo-Viewer-2026",
        },
    )
    if not check_status(viewer_accept, 200, "viewer accepts the invitation"):
        return
    viewer_headers = auth_header(viewer_accept.json()["access_token"])

    viewer_members = client.get(
        f"{AUTH_BASE}/api/workspaces/current/members", headers=viewer_headers
    )
    check_status(viewer_members, 200, "viewer can read the member list")
    viewer_invites = client.get(
        f"{AUTH_BASE}/api/workspaces/current/invitations", headers=viewer_headers
    )
    check_status(viewer_invites, 403, "viewer cannot list invitations")
    viewer_create = client.post(
        f"{AUTH_BASE}/api/workspaces/current/invitations",
        json={"email": "nope@pondo.dev", "role": "employee"},
        headers=viewer_headers,
    )
    check_status(viewer_create, 403, "viewer cannot create invitations")
    check(
        viewer_create.json().get("detail", {}).get("code") == "permission_denied",
        "viewer rejection returns permission_denied",
    )

    # Admin cannot grant admin; admins can invite managers.
    admin_invite = client.post(
        f"{AUTH_BASE}/api/workspaces/current/invitations",
        json={"email": ADMIN_EMAIL, "role": "admin"},
        headers=owner_headers,
    )
    if not check_status(admin_invite, 201, "owner can invite an admin"):
        return
    check(wait_for_messages(before + 2), "admin invitation email delivered")
    admin_code = extract_code(sink_messages[before + 1])
    admin_accept = client.post(
        f"{AUTH_BASE}/api/auth/accept-invitation",
        json={
            "email": ADMIN_EMAIL,
            "code": admin_code,
            "name": "Signup Admin",
            "password": "Pondo-Admin-2026",
        },
    )
    if not check_status(admin_accept, 200, "admin accepts the invitation"):
        return
    admin_headers = auth_header(admin_accept.json()["access_token"])

    admin_grant_admin = client.post(
        f"{AUTH_BASE}/api/workspaces/current/invitations",
        json={"email": "admin2@pondo.dev", "role": "admin"},
        headers=admin_headers,
    )
    check_status(admin_grant_admin, 403, "admin cannot invite another admin")
    check(
        admin_grant_admin.json().get("detail", {}).get("code") == "invalid_role",
        "admin role escalation returns invalid_role",
    )

    # ------------------------------------------------------- resend invite
    print("\n--- 10. Resend invalidates the previous code ---")
    manager_invite = client.post(
        f"{AUTH_BASE}/api/workspaces/current/invitations",
        json={"email": MANAGER_EMAIL, "role": "manager"},
        headers=admin_headers,
    )
    if not check_status(manager_invite, 201, "admin can invite a manager"):
        return
    check(wait_for_messages(before + 3), "manager invitation email delivered")
    old_manager_code = extract_code(sink_messages[before + 2])

    early_manager_resend = client.post(
        f"{AUTH_BASE}/api/auth/resend-verification",
        json={"email": MANAGER_EMAIL, "purpose": "invite"},
    )
    check_status(
        early_manager_resend,
        429,
        "invitation resend is blocked during the cooldown",
    )
    check(
        early_manager_resend.json().get("detail", {}).get("code")
        == "resend_too_soon",
        "invitation cooldown returns resend_too_soon",
    )
    time.sleep(5.2)

    resend_invite = client.post(
        f"{AUTH_BASE}/api/auth/resend-verification",
        json={"email": MANAGER_EMAIL, "purpose": "invite"},
    )
    check_status(resend_invite, 202, "invitation code can be resent after cooldown")
    check(wait_for_messages(before + 4), "resent invitation email delivered")
    new_manager_code = extract_code(sink_messages[before + 3])
    check(new_manager_code is not None, "resent invitation contains a code")

    stale_accept = client.post(
        f"{AUTH_BASE}/api/auth/accept-invitation",
        json={
            "email": MANAGER_EMAIL,
            "code": old_manager_code,
            "name": "Signup Manager",
            "password": "Pondo-Manager-2026",
        },
    )
    check_status(stale_accept, 400, "old invitation code stops working after resend")

    manager_accept = client.post(
        f"{AUTH_BASE}/api/auth/accept-invitation",
        json={
            "email": MANAGER_EMAIL,
            "code": new_manager_code,
            "name": "Signup Manager",
            "password": "Pondo-Manager-2026",
        },
    )
    check_status(manager_accept, 200, "resent invitation code works")

    # ------------------------------------------------------- attempts
    print("\n--- 11. Verification attempt limit ---")
    attempts_signup = client.post(
        f"{AUTH_BASE}/api/auth/signup",
        json={
            "name": "Attempts User",
            "email": ATTEMPTS_EMAIL,
            "password": "Pondo-Attempts-2026",
            "workspace_name": "Attempts Co",
        },
    )
    if not check_status(attempts_signup, 202, "signup accepted for attempt-limit test"):
        return
    check(wait_for_messages(before + 5), "attempt-limit email delivered")
    attempts_code = extract_code(sink_messages[before + 4])
    wrong = "000000" if attempts_code != "000000" else "111111"

    final_attempt = None
    for index in range(5):
        response = client.post(
            f"{AUTH_BASE}/api/auth/verify-email",
            json={"email": ATTEMPTS_EMAIL, "code": wrong},
        )
        if index < 4:
            check_status(response, 400, f"wrong attempt {index + 1} rejected")
        else:
            final_attempt = response

    if final_attempt is not None:
        check_status(final_attempt, 400, "fifth wrong attempt rejected")
        check(
            final_attempt.json().get("detail", {}).get("code")
            == "too_many_attempts",
            "fifth wrong attempt consumes the code",
        )

    locked = client.post(
        f"{AUTH_BASE}/api/auth/verify-email",
        json={"email": ATTEMPTS_EMAIL, "code": attempts_code},
    )
    check_status(locked, 400, "correct code fails after the attempt limit")
    check(
        locked.json().get("detail", {}).get("code") == "invalid_code",
        "consumed code is rejected as invalid",
    )

    # ------------------------------------------------------- expired code
    print("\n--- 12. Expired code is rejected ---")
    expired_email = "signup.expired@pondo.dev"
    before_expired = len(sink_messages)
    expired_signup = client.post(
        f"{AUTH_BASE}/api/auth/signup",
        json={
            "name": "Expired User",
            "email": expired_email,
            "password": "Pondo-Expired-2026",
            "workspace_name": "Expired Co",
        },
    )
    if not check_status(expired_signup, 202, "signup accepted for expiry test"):
        return
    check(wait_for_messages(before_expired + 1), "expiry test email delivered")
    expired_code = extract_code(sink_messages[before_expired])
    connection = sqlite3.connect(TEST_DB)
    try:
        connection.execute(
            "UPDATE email_verifications SET expires_at = ? "
            "WHERE email = ? AND purpose = 'signup'",
            ("2000-01-01 00:00:00", expired_email),
        )
        connection.commit()
    finally:
        connection.close()

    expired = client.post(
        f"{AUTH_BASE}/api/auth/verify-email",
        json={"email": expired_email, "code": expired_code},
    )
    check_status(expired, 400, "expired code rejected with 400")
    check(
        expired.json().get("detail", {}).get("code") == "code_expired",
        "expired code returns code_expired",
    )
    expired_retry = client.post(
        f"{AUTH_BASE}/api/auth/verify-email",
        json={"email": expired_email, "code": expired_code},
    )
    check_status(expired_retry, 400, "expired code cannot be retried")
    check(
        expired_retry.json().get("detail", {}).get("code") == "invalid_code",
        "expired code is consumed after the first attempt",
    )

    # ------------------------------------------------------- concurrency
    print("\n--- 13. Concurrent verification is single-use ---")
    concurrent_email = "signup.concurrent@pondo.dev"
    before_concurrent = len(sink_messages)
    concurrent_signup = client.post(
        f"{AUTH_BASE}/api/auth/signup",
        json={
            "name": "Concurrent User",
            "email": concurrent_email,
            "password": "Pondo-Concurrent-2026",
            "workspace_name": "Concurrent Co",
        },
    )
    if not check_status(concurrent_signup, 202, "signup accepted for concurrency test"):
        return
    check(wait_for_messages(before_concurrent + 1), "concurrency test email delivered")
    concurrent_code = extract_code(sink_messages[before_concurrent])

    def attempt_verification() -> int:
        with httpx.Client(timeout=30) as worker:
            response = worker.post(
                f"{AUTH_BASE}/api/auth/verify-email",
                json={"email": concurrent_email, "code": concurrent_code},
            )
            return response.status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: attempt_verification(), range(2)))

    check(
        statuses.count(200) == 1,
        f"exactly one of two concurrent verifications succeeds (got {statuses})",
    )
    check(
        all(code in (200, 409) for code in statuses),
        "the losing request fails cleanly with 409",
    )
    connection = sqlite3.connect(TEST_DB)
    try:
        verified_count = connection.execute(
            "SELECT COUNT(*) FROM users WHERE email = ? "
            "AND email_verified_at IS NOT NULL",
            (concurrent_email,),
        ).fetchone()[0]
        consume_count = connection.execute(
            "SELECT COUNT(*) FROM email_verifications WHERE email = ? "
            "AND purpose = 'signup' AND consumed_at IS NOT NULL",
            (concurrent_email,),
        ).fetchone()[0]
    finally:
        connection.close()
    check(verified_count == 1, "concurrent verification verifies the account once")
    check(consume_count == 1, "concurrent verification consumes the code once")


def run_no_email_tests(client: httpx.Client) -> None:
    print("\n--- 14. Honest failure without email configuration ---")
    status = client.get(f"{NO_EMAIL_BASE}/api/auth/status")
    check_status(status, 200, "no-email server reachable")

    signup = client.post(
        f"{NO_EMAIL_BASE}/api/auth/signup",
        json={
            "name": "No Email Owner",
            "email": NO_EMAIL_OWNER,
            "password": "Pondo-NoEmail-2026",
            "workspace_name": "No Email Co",
        },
    )
    check_status(signup, 503, "signup fails honestly without email configured")
    check(
        signup.json().get("detail", {}).get("code") == "email_not_configured",
        "signup returns email_not_configured",
    )
    connection = sqlite3.connect(NO_EMAIL_DB)
    try:
        users = connection.execute(
            "SELECT COUNT(*) FROM users WHERE email = ?", (NO_EMAIL_OWNER,)
        ).fetchone()[0]
        check(users == 0, "failed signup creates no user row")
    finally:
        connection.close()

    setup = client.post(
        f"{NO_EMAIL_BASE}/api/auth/setup",
        json={
            "name": "No Email Owner",
            "email": NO_EMAIL_OWNER,
            "password": "Pondo-NoEmail-2026",
            "workspace_name": "No Email Co",
        },
    )
    if not check_status(setup, 201, "first-run setup still works without email"):
        return
    headers = auth_header(setup.json()["access_token"])

    invite = client.post(
        f"{NO_EMAIL_BASE}/api/workspaces/current/invitations",
        json={"email": "teammate@pondo.dev", "role": "employee"},
        headers=headers,
    )
    check_status(invite, 503, "invitation fails honestly without email configured")
    check(
        invite.json().get("detail", {}).get("code") == "email_not_configured",
        "invitation returns email_not_configured",
    )
    connection = sqlite3.connect(NO_EMAIL_DB)
    try:
        invitations = connection.execute(
            "SELECT COUNT(*) FROM invitations"
        ).fetchone()[0]
        check(invitations == 0, "failed invitation creates no invitation row")
    finally:
        connection.close()


def main() -> int:
    cleanup_db(TEST_DB)
    cleanup_db(NO_EMAIL_DB)
    sink = start_sink()
    process = None
    no_email_process = None

    print("=" * 62)
    print(" PONDO SIGNUP / EMAIL CODE / INVITATION VERIFICATION SUITE")
    print("=" * 62)

    try:
        run_email_transport_tests()
        process = start_server(AUTH_PORT, TEST_DB.name, email_enabled=True)
        no_email_process = start_server(
            NO_EMAIL_PORT, NO_EMAIL_DB.name, email_enabled=False
        )

        with httpx.Client(timeout=25) as client:
            wait_for_server(AUTH_BASE, client)
            wait_for_server(NO_EMAIL_BASE, client)
            run_email_tests(client)
            run_no_email_tests(client)

        stop_server(process)
        process = None
        stop_server(no_email_process)
        no_email_process = None
    finally:
        stop_server(process)
        stop_server(no_email_process)
        sink.close()
        cleanup_db(TEST_DB)
        cleanup_db(NO_EMAIL_DB)

    print("\n" + "=" * 62)
    if failures:
        print(f" {len(failures)} OF {checks_run} CHECK(S) FAILED")
        for item in failures:
            print(f"  - {item}")
        print("=" * 62)
        return 1
    print(f" ALL {checks_run} SIGNUP / EMAIL / INVITATION CHECKS PASSED")
    print("=" * 62)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
