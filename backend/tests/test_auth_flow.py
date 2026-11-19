"""End-to-end verification of authentication, RBAC, and workspace isolation.

Runs a dedicated uvicorn instance against a throwaway SQLite database so the
developer database is never touched. Covers:

1.  First-run status + setup (weak password rejected, duplicate setup blocked)
2.  Unauthenticated access denied (including X-Tenant-ID spoofing)
3.  Login / wrong password
4.  Authenticated access to existing business endpoints
5.  Client-supplied X-Tenant-ID ignored when authenticated
6.  Session listing and revocation
7.  Refresh-token rotation + replay detection (family revocation)
8.  Password change revoking other sessions
9.  Logout invalidating the refresh session
10. Audit trail persistence
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import httpx

BACKEND_DIR = Path(__file__).resolve().parent.parent
TEST_DB = BACKEND_DIR / "pondo_auth_test.db"
PORT = 8011
BASE = f"http://127.0.0.1:{PORT}"

OWNER_EMAIL = "owner@pondo.dev"
OWNER_PASSWORD = "Pondo-Test-2026"
NEW_PASSWORD = "Pondo-Test-2027"

JWT_SECRET = "auth-flow-test-secret-not-for-production-0123456789abcdef"

failures: list[str] = []


def check(condition: bool, label: str) -> None:
    if condition:
        print(f"  [PASS] {label}")
    else:
        print(f"  [FAIL] {label}")
        failures.append(label)


def check_status(response: httpx.Response, expected: int, label: str) -> bool:
    ok = response.status_code == expected
    check(ok, label)
    if not ok:
        print(f"         expected {expected}, got {response.status_code}: {response.text[:300]}")
    return ok


def cleanup_db() -> None:
    for suffix in ("", "-wal", "-shm"):
        path = Path(str(TEST_DB) + suffix)
        for attempt in range(10):
            if not path.exists():
                break
            try:
                path.unlink()
                break
            except PermissionError:
                time.sleep(0.3)


def wait_for_server(client: httpx.Client) -> None:
    deadline = time.time() + 40
    while time.time() < deadline:
        try:
            response = client.get(f"{BASE}/health", timeout=1.0)
            if response.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.3)
    raise RuntimeError("Test server did not become healthy in time.")


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def csrf_headers(client: httpx.Client) -> dict[str, str]:
    token = client.cookies.get("pondo_csrf")
    return {"X-CSRF-Token": token} if token else {}


def login(client: httpx.Client, password: str = OWNER_PASSWORD) -> httpx.Response:
    return client.post(
        f"{BASE}/api/auth/login",
        json={"email": OWNER_EMAIL, "password": password},
    )


def run_tests(client: httpx.Client) -> None:
    # ---------------------------------------------------------------- status
    print("\n--- 1. Status & first-run setup ---")
    status = client.get(f"{BASE}/api/auth/status")
    check(status.status_code == 200, "status endpoint reachable")
    body = status.json()
    check(body["auth_required"] is True, "auth_required is true")
    check(body["database_ready"] is True, "database ready")
    check(body["setup_required"] is True, "setup required on empty database")

    weak = client.post(
        f"{BASE}/api/auth/setup",
        json={
            "name": "Piyush Sharma",
            "email": OWNER_EMAIL,
            "password": "short",
            "workspace_name": "Kohinoor Realtors",
        },
    )
    check_status(weak, 422, "weak password rejected with 422")

    setup = client.post(
        f"{BASE}/api/auth/setup",
        json={
            "name": "Piyush Sharma",
            "email": OWNER_EMAIL,
            "password": OWNER_PASSWORD,
            "workspace_name": "Kohinoor Realtors",
        },
    )
    check_status(setup, 201, "first-run setup succeeds")
    setup_body = setup.json()
    token = setup_body.get("access_token", "")
    check(bool(token), "setup returns an access token")
    check(setup_body.get("role") == "owner", "setup user is owner")
    check(
        setup_body.get("workspace", {}).get("id") == "demo-tenant-001",
        "owner linked to existing demo workspace",
    )
    check(
        "agents:publish" in setup_body.get("permissions", []),
        "owner permissions include agents:publish",
    )
    check(
        client.cookies.get("pondo_refresh") is not None,
        "httpOnly refresh cookie issued",
    )
    check(
        client.cookies.get("pondo_csrf") is not None,
        "CSRF cookie issued",
    )

    duplicate = client.post(
        f"{BASE}/api/auth/setup",
        json={
            "name": "Attacker",
            "email": "attacker@pondo.dev",
            "password": "Attacker-Pass-2026",
        },
    )
    check(duplicate.status_code == 409, "second setup blocked with 409")

    # ------------------------------------------------------- unauthenticated
    print("\n--- 2. Unauthenticated access is denied ---")
    anon = httpx.Client(timeout=15)
    try:
        for path in ("/api/leads", "/api/dashboard"):
            response = anon.get(f"{BASE}{path}")
            check(response.status_code == 401, f"{path} requires a token")
        spoof = anon.get(
            f"{BASE}/api/leads", headers={"X-Tenant-ID": "attacker-tenant"}
        )
        check(
            spoof.status_code == 401,
            "X-Tenant-ID alone cannot access leads",
        )
        invalid = anon.get(
            f"{BASE}/api/leads",
            headers={"Authorization": "Bearer not-a-real-token"},
        )
        check(invalid.status_code == 401, "invalid bearer token rejected")
    finally:
        anon.close()

    # ---------------------------------------------------------------- login
    print("\n--- 3. Login ---")
    wrong_client = httpx.Client(timeout=15)
    try:
        wrong = login(wrong_client, "Wrong-Password-9")
        check(wrong.status_code == 401, "wrong password rejected")
        check(
            wrong.json()["detail"]["code"] == "invalid_credentials",
            "wrong password uses generic error code",
        )
    finally:
        wrong_client.close()

    # ---------------------------------------------------- authenticated data
    print("\n--- 4. Authenticated business endpoints ---")
    leads = client.get(f"{BASE}/api/leads", headers=auth_header(token))
    check(leads.status_code == 200, "leads endpoint accessible with token")
    lead_rows = leads.json() if leads.status_code == 200 else []
    check(len(lead_rows) == 4, f"4 seeded leads visible ({len(lead_rows)} returned)")
    dashboard = client.get(f"{BASE}/api/dashboard", headers=auth_header(token))
    check(dashboard.status_code == 200, "dashboard accessible with token")

    spoofed = client.get(
        f"{BASE}/api/leads",
        headers={**auth_header(token), "X-Tenant-ID": "attacker-tenant"},
    )
    check(spoofed.status_code == 200, "valid token still works with spoof header")
    check(
        spoofed.headers.get("X-Tenant-ID") == "demo-tenant-001",
        "client tenant header ignored; token workspace enforced",
    )

    me = client.get(f"{BASE}/api/auth/me", headers=auth_header(token))
    check(me.status_code == 200, "me endpoint accessible")
    me_body = me.json()
    check(me_body["user"]["email"] == OWNER_EMAIL, "me returns the signed-in user")
    check(me_body["role"] == "owner", "me returns the workspace role")

    # -------------------------------------------------------------- sessions
    print("\n--- 5. Session management ---")
    second = httpx.Client(timeout=15)
    try:
        second_login = login(second)
        check(second_login.status_code == 200, "second device can sign in")
        second_token = second_login.json()["access_token"]

        listing = client.get(
            f"{BASE}/api/auth/sessions", headers=auth_header(token)
        )
        check(listing.status_code == 200, "session list accessible")
        sessions = listing.json().get("sessions", [])
        check(len(sessions) >= 2, "session list shows both devices")
        current_flags = [s["current"] for s in sessions]
        check(current_flags.count(True) == 1, "exactly one session marked current")

        target = next(s for s in sessions if not s["current"])
        revoked = client.delete(
            f"{BASE}/api/auth/sessions/{target['id']}",
            headers=auth_header(token),
        )
        check(revoked.status_code == 200, "revoke another session succeeds")

        blocked = second.get(
            f"{BASE}/api/leads", headers=auth_header(second_token)
        )
        check(
            blocked.status_code == 200,
            "existing access token remains valid until expiry (expected JWT behaviour)",
        )
        blocked_refresh = second.post(
            f"{BASE}/api/auth/refresh", headers=csrf_headers(second)
        )
        check(
            blocked_refresh.status_code == 401,
            "revoked session cannot refresh",
        )
    finally:
        second.close()

    # -------------------------------------------------- refresh + replay
    print("\n--- 6. Refresh rotation & replay detection ---")
    old_refresh = client.cookies.get("pondo_refresh")
    old_csrf = client.cookies.get("pondo_csrf")
    rotated = client.post(
        f"{BASE}/api/auth/refresh", headers={"X-CSRF-Token": old_csrf}
    )
    check(rotated.status_code == 200, "refresh rotation succeeds")
    rotated_body = rotated.json() if rotated.status_code == 200 else {}
    new_token = rotated_body.get("access_token", "")
    check(bool(new_token) and new_token != token, "rotation issues a new access token")
    check(
        client.cookies.get("pondo_refresh") != old_refresh,
        "refresh token rotated",
    )

    replay = httpx.Client(timeout=15)
    try:
        replay.cookies.set("pondo_refresh", old_refresh, path="/api/auth")
        replay.cookies.set("pondo_csrf", old_csrf, path="/api/auth")
        reused = replay.post(
            f"{BASE}/api/auth/refresh", headers={"X-CSRF-Token": old_csrf}
        )
    finally:
        replay.close()
    check(reused.status_code == 401, "replayed refresh token rejected")
    check(
        reused.json()["detail"]["code"] == "refresh_reuse",
        "replay detected as refresh_reuse",
    )

    family_dead = client.post(
        f"{BASE}/api/auth/refresh", headers=csrf_headers(client)
    )
    check(
        family_dead.status_code == 401,
        "replay revokes the whole token family",
    )

    # Re-login for the remaining tests.
    relogin = login(client)
    check(relogin.status_code == 200, "re-login after family revocation")
    token = relogin.json()["access_token"]

    # ----------------------------------------------------- password change
    print("\n--- 7. Password change ---")
    other = httpx.Client(timeout=15)
    try:
        other_login = login(other)
        check(other_login.status_code == 200, "other device signed in")
        other_token = other_login.json()["access_token"]

        wrong_current = client.post(
            f"{BASE}/api/auth/change-password",
            headers=auth_header(token),
            json={
                "current_password": "Not-The-Password-1",
                "new_password": NEW_PASSWORD,
            },
        )
        check(wrong_current.status_code == 400, "wrong current password rejected")

        changed = client.post(
            f"{BASE}/api/auth/change-password",
            headers=auth_header(token),
            json={
                "current_password": OWNER_PASSWORD,
                "new_password": NEW_PASSWORD,
            },
        )
        check(changed.status_code == 200, "password change succeeds")
        check(
            changed.json().get("revoked_sessions", 0) >= 1,
            "other sessions revoked on password change",
        )

        other_refresh = other.post(
            f"{BASE}/api/auth/refresh", headers=csrf_headers(other)
        )
        check(
            other_refresh.status_code == 401,
            "revoked device cannot refresh after password change",
        )

        old_password_client = httpx.Client(timeout=15)
        try:
            old_login = login(old_password_client)
        finally:
            old_password_client.close()
        check(old_login.status_code == 401, "old password no longer works")
    finally:
        other.close()

    # ------------------------------------------------------------- logout
    print("\n--- 8. Logout ---")
    logout = client.post(
        f"{BASE}/api/auth/logout", headers=csrf_headers(client)
    )
    check(logout.status_code == 200, "logout succeeds")
    after_logout = client.post(
        f"{BASE}/api/auth/refresh", headers=csrf_headers(client)
    )
    check(after_logout.status_code == 401, "refresh blocked after logout")


def check_audit_trail() -> None:
    print("\n--- 9. Audit trail ---")
    connection = sqlite3.connect(TEST_DB)
    try:
        events = {
            row[0]
            for row in connection.execute(
                "SELECT DISTINCT event FROM auth_audit_logs"
            )
        }
        for expected in (
            "workspace_setup",
            "login_success",
            "login_failed",
            "refresh_rotated",
            "refresh_reuse",
            "session_revoked",
            "password_changed",
            "logout",
        ):
            check(expected in events, f"audit event recorded: {expected}")
        rows = connection.execute(
            "SELECT COUNT(*) FROM auth_audit_logs"
        ).fetchone()[0]
        check(rows > 0, f"audit table has {rows} rows")
    finally:
        connection.close()


def main() -> int:
    cleanup_db()
    env = os.environ.copy()
    env.update(
        {
            "ESTATEIQ_DATABASE_URL": "sqlite:///./pondo_auth_test.db",
            "ESTATEIQ_AUTH_REQUIRED": "true",
            "ESTATEIQ_JWT_SECRET": JWT_SECRET,
            "ESTATEIQ_LOGIN_RATE_LIMIT_PER_IP": "1000",
            "ESTATEIQ_LOGIN_RATE_LIMIT_PER_EMAIL": "1000",
            "ESTATEIQ_DEBUG": "false",
        }
    )

    print("=" * 58)
    print(" PONDO AUTH / RBAC / ISOLATION VERIFICATION SUITE")
    print("=" * 58)

    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(PORT),
            "--log-level",
            "warning",
        ],
        cwd=str(BACKEND_DIR),
        env=env,
    )

    try:
        with httpx.Client(timeout=20) as client:
            wait_for_server(client)
            run_tests(client)
        process.terminate()
        process.wait(timeout=15)
        process = None  # type: ignore[assignment]
        check_audit_trail()
    finally:
        if process is not None:
            try:
                process.terminate()
            except OSError:
                pass
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
        cleanup_db()

    print("\n" + "=" * 58)
    if failures:
        print(f" {len(failures)} CHECK(S) FAILED")
        for item in failures:
            print(f"  - {item}")
        print("=" * 58)
        return 1
    print(" ALL AUTH VERIFICATION CHECKS PASSED")
    print("=" * 58)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
