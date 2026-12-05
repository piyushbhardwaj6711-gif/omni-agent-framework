"""End-to-end verification of the connector catalogue (Phase 4).

Two throwaway uvicorn instances run against a dedicated SQLite database:

1. Auth-enabled server (port 8016): catalogue shape, honest statuses,
   read permission for owner and viewer, structured 404, and the absence of
   any fake connect endpoint.
2. Demo-mode server (port 8017, auth disabled): the catalogue remains readable
   without a token and reports the same honest statuses.

Verifies that no credential values or simulation flags are exposed. The
developer database (`pondo.db`) is never touched.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import httpx

BACKEND_DIR = Path(__file__).resolve().parent.parent
TEST_DB = BACKEND_DIR / "pondo_connector_test.db"

AUTH_PORT = 8016
DEMO_PORT = 8017
AUTH_BASE = f"http://127.0.0.1:{AUTH_PORT}"
DEMO_BASE = f"http://127.0.0.1:{DEMO_PORT}"

OWNER_EMAIL = "connector.owner@pondo.dev"
OWNER_PASSWORD = "Pondo-Connector-2026"
VIEWER_EMAIL = "connector.viewer@pondo.dev"

JWT_SECRET = "connector-flow-test-secret-not-for-production-0123456789abcdef"

EXPECTED_IDS = {
    "whatsapp",
    "gmail",
    "google_calendar",
    "voice",
    "google_sheets",
}

EXPECTED_FIELDS = {
    "id",
    "name",
    "provider",
    "category",
    "description",
    "auth_type",
    "required_configuration",
    "scopes",
    "capabilities",
    "setup_steps",
    "docs_url",
    "available",
    "connected",
    "status",
    "status_label",
    "unavailable_reason",
}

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
        print(
            f"         expected {expected}, got {response.status_code}: "
            f"{response.text[:300]}"
        )
    return ok


def cleanup_db() -> None:
    for suffix in ("", "-wal", "-shm"):
        path = Path(str(TEST_DB) + suffix)
        for _ in range(10):
            if not path.exists():
                break
            try:
                path.unlink()
                break
            except PermissionError:
                time.sleep(0.3)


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


def auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def start_server(port: int, *, auth: bool) -> subprocess.Popen:
    env = os.environ.copy()
    env.update(
        {
            "ESTATEIQ_DATABASE_URL": "sqlite:///./pondo_connector_test.db",
            "ESTATEIQ_AUTH_REQUIRED": "true" if auth else "false",
            "ESTATEIQ_DEBUG": "false",
            "ESTATEIQ_LOGIN_RATE_LIMIT_PER_IP": "1000",
            "ESTATEIQ_LOGIN_RATE_LIMIT_PER_EMAIL": "1000",
        }
    )
    if auth:
        env["ESTATEIQ_JWT_SECRET"] = JWT_SECRET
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


def seed_viewer() -> None:
    """Add a viewer to the owner's workspace directly in the throwaway DB.

    The public API has no invitation endpoint yet, so this exercises the
    read-only permission path without inventing product UI.
    """
    connection = sqlite3.connect(TEST_DB)
    try:
        row = connection.execute(
            "SELECT password_hash FROM users WHERE email = ?", (OWNER_EMAIL,)
        ).fetchone()
        if row is None:
            raise RuntimeError("Owner row missing; setup did not persist.")
        password_hash = row[0]
        workspace_id = connection.execute(
            "SELECT workspace_id FROM memberships LIMIT 1"
        ).fetchone()[0]
        now = datetime.utcnow().isoformat(sep=" ")
        connection.execute(
            "INSERT INTO users (id, email, name, password_hash, email_verified_at, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                "usr_conn_viewer",
                VIEWER_EMAIL,
                "Connector Viewer",
                password_hash,
                now,
                now,
                now,
            ),
        )
        connection.execute(
            "INSERT INTO memberships (id, workspace_id, user_id, role, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                "mem_conn_viewer",
                workspace_id,
                "usr_conn_viewer",
                "viewer",
                "active",
                now,
            ),
        )
        connection.commit()
    finally:
        connection.close()


def run_auth_tests(client: httpx.Client) -> None:
    print("\n--- 1. Authentication boundary ---")
    status = client.get(f"{AUTH_BASE}/api/auth/status")
    check_status(status, 200, "status endpoint reachable")

    setup = client.post(
        f"{AUTH_BASE}/api/auth/setup",
        json={
            "name": "Connector Owner",
            "email": OWNER_EMAIL,
            "password": OWNER_PASSWORD,
            "workspace_name": "Kohinoor Realtors",
        },
    )
    if not check_status(setup, 201, "owner setup succeeds"):
        return
    token = setup.json()["access_token"]
    owner = auth_header(token)

    unauth = httpx.Client(timeout=15)
    try:
        anon = unauth.get(f"{AUTH_BASE}/api/connectors")
        check(anon.status_code == 401, "catalogue requires authentication")
        anon_detail = unauth.get(f"{AUTH_BASE}/api/connectors/whatsapp")
        check(anon_detail.status_code == 401, "connector detail requires authentication")
    finally:
        unauth.close()

    print("\n--- 2. Catalogue shape & honesty ---")
    catalog = client.get(f"{AUTH_BASE}/api/connectors", headers=owner)
    if not check_status(catalog, 200, "catalogue loads"):
        return
    body = catalog.json()
    connectors = body["connectors"]
    by_id = {item["id"]: item for item in connectors}

    check(body["generated_by"] == "runtime", "catalogue is runtime-generated")
    check(len(connectors) == 5, "five providers are listed")
    check(set(by_id) == EXPECTED_IDS, "provider ids match the approved manifest")
    check(
        all(set(item) == EXPECTED_FIELDS for item in connectors),
        "no unexpected fields are exposed",
    )
    # WhatsApp adapter is now registered — it is available but others are not
    non_wa = [item for item in connectors if item["id"] != "whatsapp"]
    wa_item = by_id["whatsapp"]
    check(
        all(item["available"] is False for item in non_wa),
        "non-WhatsApp adapters are not claimed available",
    )
    check(wa_item["available"] is True, "WhatsApp adapter is available")
    check(
        all(item["connected"] is False for item in connectors),
        "no connector is claimed connected",
    )
    check(
        all(item["status"] == "not_available" for item in non_wa),
        "non-WhatsApp status is not_available",
    )
    check(
        wa_item["status"] in ("not_configured", "connected"),
        "WhatsApp status is not_configured or connected",
    )
    check(
        all(item["status_label"] == "Not built yet" for item in non_wa),
        "non-WhatsApp status labels do not imply readiness",
    )
    check(
        all("adapter is not implemented" in (item.get("unavailable_reason") or "") for item in non_wa),
        "non-WhatsApp providers state the adapter is not implemented",
    )
    check(
        all(item["docs_url"].startswith("https://") for item in connectors),
        "documentation links are real HTTPS URLs",
    )

    whatsapp = by_id["whatsapp"]
    check(
        whatsapp["category"] == "Messaging"
        and whatsapp["provider"] == "Meta Cloud API",
        "WhatsApp is grouped as Meta Cloud API messaging",
    )
    check(
        set(whatsapp["required_configuration"])
        == {
            "ESTATEIQ_WHATSAPP_ACCESS_TOKEN",
            "ESTATEIQ_WHATSAPP_PHONE_NUMBER_ID",
            "ESTATEIQ_WHATSAPP_WABA_ID",
            "ESTATEIQ_WHATSAPP_VERIFY_TOKEN",
            "ESTATEIQ_WHATSAPP_APP_SECRET",
        },
        "WhatsApp lists the exact setup configuration names",
    )
    check(
        "Enterprise" not in whatsapp["auth_type"]
        and "token" in whatsapp["auth_type"].lower(),
        "WhatsApp auth type is described without marketing claims",
    )

    gmail = by_id["gmail"]
    check(
        set(gmail["scopes"]) == {"gmail.readonly", "gmail.compose"},
        "Gmail uses least-privilege read/compose scopes",
    )
    check(
        any("separate" in item.lower() for item in gmail["capabilities"]),
        "Gmail sending is described as a separate grant",
    )

    voice = by_id["voice"]
    check(voice["category"] == "Voice", "Twilio voice is grouped as Voice")
    check(
        "Account SID" in voice["auth_type"],
        "voice auth type names the Twilio credentials",
    )

    categories = {item["category"] for item in connectors}
    check(
        categories == {"Messaging", "Email", "Scheduling", "Voice", "Data"},
        "all five categories are represented",
    )

    raw = catalog.text.lower()
    for forbidden in (
        "simulated_success",
        "simulated",
        "access_token\": \"",
        "auth_token\": \"",
        "client_secret\": \"",
        "connected_at",
    ):
        check(forbidden not in raw, f"response does not contain '{forbidden}'")

    print("\n--- 3. Detail & unknown ids ---")
    detail = client.get(f"{AUTH_BASE}/api/connectors/whatsapp", headers=owner)
    check_status(detail, 200, "connector detail loads")
    check(detail.json() == whatsapp, "detail matches the list entry")

    missing = client.get(f"{AUTH_BASE}/api/connectors/telepathy", headers=owner)
    check_status(missing, 404, "unknown connector returns 404")
    check(
        missing.json()["detail"]["code"] == "connector_not_found",
        "unknown connector returns a machine-readable code",
    )

    unauth_connect = client.post(
        f"{AUTH_BASE}/api/connectors/whatsapp/connect", headers=owner
    )
    check(
        unauth_connect.status_code == 422,
        "connect endpoint requires valid Meta credentials payload",
    )

    print("\n--- 4. Viewer read access ---")
    seed_viewer()
    viewer_client = httpx.Client(timeout=15)
    try:
        login = viewer_client.post(
            f"{AUTH_BASE}/api/auth/login",
            json={"email": VIEWER_EMAIL, "password": OWNER_PASSWORD},
        )
        if not check_status(login, 200, "viewer can sign in"):
            return
        viewer = auth_header(login.json()["access_token"])
        check(
            login.json()["role"] == "viewer",
            "viewer role resolved from membership",
        )
        viewer_catalog = viewer_client.get(
            f"{AUTH_BASE}/api/connectors", headers=viewer
        )
        check_status(viewer_catalog, 200, "viewer can read the catalogue")
        check(
            viewer_catalog.json()["connectors"] == connectors,
            "viewer sees the same honest statuses",
        )
    finally:
        viewer_client.close()


def run_demo_tests(client: httpx.Client) -> None:
    print("\n--- 5. Demo mode (auth disabled) ---")
    catalog = client.get(f"{DEMO_BASE}/api/connectors")
    check_status(catalog, 200, "demo mode catalogue loads without a token")
    connectors = catalog.json()["connectors"]
    check(len(connectors) == 5, "demo mode lists the same providers")
    check(
        all(
            item["connected"] is False
            and (item["available"] is True if item["id"] == "whatsapp" else item["available"] is False)
            for item in connectors
        ),
        "demo mode does not fabricate connections",
    )
    detail = client.get(f"{DEMO_BASE}/api/connectors/gmail")
    check_status(detail, 200, "demo mode detail loads")
    check(
        detail.json()["status"] == "not_available",
        "demo mode detail status stays honest",
    )


def main() -> int:
    cleanup_db()
    print("=" * 58)
    print(" PONDO CONNECTOR CATALOGUE VERIFICATION SUITE")
    print("=" * 58)

    auth_process = start_server(AUTH_PORT, auth=True)
    demo_process = None
    try:
        with httpx.Client(timeout=20) as auth_client:
            wait_for_server(AUTH_BASE, auth_client)
            run_auth_tests(auth_client)

        stop_server(auth_process)
        auth_process = None
        time.sleep(1)

        demo_process = start_server(DEMO_PORT, auth=False)
        with httpx.Client(timeout=20) as demo_client:
            wait_for_server(DEMO_BASE, demo_client)
            run_demo_tests(demo_client)
    finally:
        stop_server(auth_process)
        stop_server(demo_process)
        cleanup_db()

    print("\n" + "=" * 58)
    if failures:
        print(f" {len(failures)} CHECK(S) FAILED")
        for item in failures:
            print(f"  - {item}")
        print("=" * 58)
        return 1
    print(" ALL CONNECTOR CATALOGUE CHECKS PASSED")
    print("=" * 58)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
