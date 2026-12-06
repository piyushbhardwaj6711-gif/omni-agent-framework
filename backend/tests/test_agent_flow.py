"""End-to-end verification of the Agent Builder (Phase 3).

Runs two throwaway uvicorn instances against a dedicated SQLite database:

1. Auth-enabled server (port 8012): catalogue honesty, agent CRUD, name
   conflicts, draft validation, publish/pause/versioning, test preview,
   workspace isolation, and viewer RBAC.
2. Demo-mode server (port 8013, auth disabled): the Phase 3 fallback path
   still serves the demo workspace without a token.

The developer database (`pondo.db`) is never touched.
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
TEST_DB = BACKEND_DIR / "pondo_agent_test.db"

AUTH_PORT = 8012
DEMO_PORT = 8013
AUTH_BASE = f"http://127.0.0.1:{AUTH_PORT}"
DEMO_BASE = f"http://127.0.0.1:{DEMO_PORT}"

OWNER_EMAIL = "agent.owner@pondo.dev"
OWNER_PASSWORD = "Pondo-Agent-2026"
VIEWER_EMAIL = "agent.viewer@pondo.dev"

JWT_SECRET = "agent-flow-test-secret-not-for-production-0123456789abcdef"

VALID_DRAFT = {
    "name": "Buyer Qualification Agent",
    "description": "Qualifies inbound buyers, shortlists inventory and books site visits.",
    "purpose": "Qualify inbound buyers and book site visits.",
    "instructions": (
        "You are a warm, concise buyer qualification agent. Use only workspace "
        "inventory and deterministic calculators. Escalate price exceptions, "
        "legal questions and complaints to a human."
    ),
    "capabilities": ["property_search", "emi_calculator"],
    "channel": "internal_chat",
    "autonomy": "suggest",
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
            "ESTATEIQ_DATABASE_URL": "sqlite:///./pondo_agent_test.db",
            "ESTATEIQ_AUTH_REQUIRED": "true" if auth else "false",
            "ESTATEIQ_DEBUG": "false",
            "ESTATEIQ_LOGIN_RATE_LIMIT_PER_IP": "1000",
            "ESTATEIQ_LOGIN_RATE_LIMIT_PER_EMAIL": "1000",
            "ESTATEIQ_GEMINI_API_KEY": "",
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


def seed_second_workspace() -> None:
    """Add a viewer in another workspace directly to the throwaway DB.

    The public API has no invitation endpoint yet, so this exercises the
    server-side isolation and RBAC code paths without inventing product UI.
    """
    connection = sqlite3.connect(TEST_DB)
    try:
        row = connection.execute(
            "SELECT password_hash FROM users WHERE email = ?", (OWNER_EMAIL,)
        ).fetchone()
        if row is None:
            raise RuntimeError("Owner row missing; setup did not persist.")
        password_hash = row[0]
        now = datetime.utcnow().isoformat(sep=" ")
        connection.execute(
            "INSERT INTO workspaces (id, name, slug, industry, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            ("ws-second-realty", "Second Realty", "second-realty", "real_estate", now),
        )
        connection.execute(
            "INSERT INTO users (id, email, name, password_hash, email_verified_at, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("usr_viewer_test", VIEWER_EMAIL, "Viewer User", password_hash, now, now, now),
        )
        connection.execute(
            "INSERT INTO memberships (id, workspace_id, user_id, role, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (
                "mem_viewer_test",
                "ws-second-realty",
                "usr_viewer_test",
                "viewer",
                "active",
                now,
            ),
        )
        connection.commit()
    finally:
        connection.close()


def run_auth_tests(client: httpx.Client) -> None:
    print("\n--- 1. Setup & catalogue ---")
    status = client.get(f"{AUTH_BASE}/api/auth/status")
    check_status(status, 200, "status endpoint reachable")

    setup = client.post(
        f"{AUTH_BASE}/api/auth/setup",
        json={
            "name": "Agent Owner",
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
        anon = unauth.get(f"{AUTH_BASE}/api/agents")
        check(anon.status_code == 401, "agents list requires authentication")
        anon_catalog = unauth.get(f"{AUTH_BASE}/api/agents/catalog")
        check(anon_catalog.status_code == 401, "catalogue requires authentication")
    finally:
        unauth.close()

    catalog = client.get(f"{AUTH_BASE}/api/agents/catalog", headers=owner)
    if not check_status(catalog, 200, "catalogue loads"):
        return
    body = catalog.json()
    capabilities = {item["id"]: item for item in body["capabilities"]}
    channels = {item["id"]: item for item in body["channels"]}
    autonomy = {item["id"]: item for item in body["autonomy"]}

    check(body["industry"] == "real_estate", "catalogue reports workspace industry")
    check(body["generated_by"] == "runtime", "catalogue is runtime-generated")
    check(
        capabilities["property_search"]["available"] is True,
        "property search is honestly available",
    )
    check(
        capabilities["send_whatsapp"]["available"] is False
        and capabilities["send_whatsapp"]["requires_connector"] == "whatsapp",
        "WhatsApp capability marked unavailable with connector",
    )
    check(
        channels["whatsapp"]["available"] is False,
        "WhatsApp channel marked unavailable",
    )
    check(
        autonomy["execute_with_approval"]["available"] is False,
        "execute-with-approval marked unavailable",
    )

    print("\n--- 2. Agent CRUD & validation ---")
    empty = client.get(f"{AUTH_BASE}/api/agents", headers=owner)
    check_status(empty, 200, "empty agent list loads")
    check(empty.json()["agents"] == [], "new workspace has no agents")

    incomplete = client.post(
        f"{AUTH_BASE}/api/agents",
        headers=owner,
        json={"name": "Incomplete Agent"},
    )
    if not check_status(incomplete, 201, "minimal draft can be saved"):
        return
    incomplete_body = incomplete.json()
    incomplete_id = incomplete_body["id"]
    check(incomplete_body["status"] == "draft", "new agent starts as draft")
    check(incomplete_body["version"] == 0, "new agent starts at version 0")
    check(
        incomplete_body["validation"]["valid"] is False
        and len(incomplete_body["validation"]["issues"]) >= 3,
        "incomplete draft reports validation issues",
    )

    duplicate = client.post(
        f"{AUTH_BASE}/api/agents",
        headers=owner,
        json={**VALID_DRAFT, "name": "incomplete agent"},
    )
    check_status(duplicate, 409, "duplicate name rejected (case-insensitive)")

    blocked_publish = client.post(
        f"{AUTH_BASE}/api/agents/{incomplete_id}/publish", headers=owner
    )
    check_status(blocked_publish, 422, "publishing an incomplete draft is blocked")
    detail = blocked_publish.json()["detail"]
    check(
        detail.get("code") == "validation_failed" and detail.get("issues"),
        "publish failure returns machine-readable issues",
    )

    unconnected = client.patch(
        f"{AUTH_BASE}/api/agents/{incomplete_id}",
        headers=owner,
        json={"capabilities": ["send_whatsapp"]},
    )
    check_status(unconnected, 200, "draft can hold an unavailable capability")
    validation = client.post(
        f"{AUTH_BASE}/api/agents/{incomplete_id}/validate", headers=owner
    )
    check_status(validation, 200, "validate endpoint reachable")
    messages = " ".join(item["message"] for item in validation.json()["issues"])
    check(
        "whatsapp" in messages.lower() and "connector" in messages.lower(),
        "unavailable capability names the missing connector",
    )

    created = client.post(
        f"{AUTH_BASE}/api/agents", headers=owner, json=VALID_DRAFT
    )
    if not check_status(created, 201, "valid agent created"):
        return
    agent = created.json()
    agent_id = agent["id"]
    check(agent["validation"]["valid"] is True, "valid draft passes validation")

    updated = client.patch(
        f"{AUTH_BASE}/api/agents/{agent_id}",
        headers=owner,
        json={"purpose": "Qualify buyers, estimate EMI and book site visits."},
    )
    check_status(updated, 200, "draft can be updated")
    check(
        updated.json()["purpose"].startswith("Qualify buyers, estimate EMI"),
        "update persists",
    )

    print("\n--- 3. Publish, pause & versioning ---")
    published = client.post(
        f"{AUTH_BASE}/api/agents/{agent_id}/publish", headers=owner
    )
    if not check_status(published, 200, "publish succeeds"):
        return
    published_body = published.json()
    check(published_body["status"] == "active", "published agent is active")
    check(published_body["version"] == 1, "publish increments version to 1")
    check(
        published_body["published_at"] is not None, "publish timestamp recorded"
    )

    edit_active = client.patch(
        f"{AUTH_BASE}/api/agents/{agent_id}",
        headers=owner,
        json={"purpose": "Changed while active."},
    )
    check_status(edit_active, 409, "active agent cannot be edited")

    delete_active = client.delete(
        f"{AUTH_BASE}/api/agents/{agent_id}", headers=owner
    )
    check_status(delete_active, 409, "active agent cannot be deleted")

    versions = client.get(
        f"{AUTH_BASE}/api/agents/{agent_id}/versions", headers=owner
    )
    check_status(versions, 200, "version history loads")
    rows = versions.json()["versions"]
    check(len(rows) == 1, "publish created one immutable version")
    check(
        rows[0]["version"] == 1
        and rows[0]["snapshot"]["name"] == VALID_DRAFT["name"]
        and rows[0]["snapshot"]["capabilities"] == VALID_DRAFT["capabilities"],
        "version snapshot captures the published configuration",
    )

    paused = client.post(f"{AUTH_BASE}/api/agents/{agent_id}/pause", headers=owner)
    check_status(paused, 200, "active agent can be paused")
    check(paused.json()["status"] == "paused", "paused status persisted")

    resumed = client.post(f"{AUTH_BASE}/api/agents/{agent_id}/publish", headers=owner)
    check_status(resumed, 200, "paused agent can be republished")
    check(resumed.json()["version"] == 2, "republish increments version to 2")

    versions = client.get(
        f"{AUTH_BASE}/api/agents/{agent_id}/versions", headers=owner
    )
    check(len(versions.json()["versions"]) == 2, "second snapshot stored")

    duplicate_ok = client.post(
        f"{AUTH_BASE}/api/agents/{agent_id}/duplicate", headers=owner
    )
    check_status(duplicate_ok, 200, "agent can be duplicated")
    copy = duplicate_ok.json()
    check(copy["id"] != agent_id, "duplicate has its own id")
    check(copy["status"] == "draft" and copy["version"] == 0, "duplicate is a fresh draft")
    check(
        copy["name"].startswith("Copy of "), "duplicate name is clearly marked"
    )

    deleted = client.delete(f"{AUTH_BASE}/api/agents/{copy['id']}", headers=owner)
    check_status(deleted, 200, "draft can be deleted")
    gone = client.get(f"{AUTH_BASE}/api/agents/{copy['id']}", headers=owner)
    check_status(gone, 404, "deleted agent returns 404")

    print("\n--- 4. Test preview (real rules engine) ---")
    emi = client.post(
        f"{AUTH_BASE}/api/agents/{agent_id}/test",
        headers=owner,
        json={"message": "EMI kitna hoga for a 60 lakh loan?"},
    )
    if check_status(emi, 200, "test preview runs"):
        emi_body = emi.json()
        check(emi_body["source"] == "rules", "preview reports the rules engine")
        check(emi_body["intent"] == "EMI_INQUIRY", "EMI intent detected")
        check(
            emi_body["matched_capability"] == "emi_calculator",
            "EMI intent routes to the EMI capability",
        )
        check(emi_body["tool_available"] is True, "enabled tool reported available")
        check(
            any("no LLM" in note for note in emi_body["notes"]),
            "preview states no LLM is configured",
        )

    search = client.post(
        f"{AUTH_BASE}/api/agents/{agent_id}/test",
        headers=owner,
        json={"message": "3BHK in Baner under 90 lakhs"},
    )
    check_status(search, 200, "property-search preview runs")
    check(
        search.json()["intent"] == "PROPERTY_SEARCH"
        and search.json()["matched_capability"] == "property_search",
        "property intent routes to property search",
    )
    check(
        search.json()["entities"]["location"] == "Baner",
        "entities are extracted from the message",
    )

    chat_only = client.post(
        f"{AUTH_BASE}/api/agents",
        headers=owner,
        json={**VALID_DRAFT, "name": "Chat Only Agent", "capabilities": ["general_chat"]},
    )
    chat_only_id = chat_only.json()["id"]
    routing = client.post(
        f"{AUTH_BASE}/api/agents/{chat_only_id}/test",
        headers=owner,
        json={"message": "3BHK in Baner under 90 lakhs"},
    )
    check_status(routing, 200, "routing preview works for chat-only agent")
    check(
        routing.json()["capability_enabled"] is False
        and routing.json()["tool_available"] is False,
        "disabled capability is reported, not silently executed",
    )

    missing = client.get(f"{AUTH_BASE}/api/agents/ag_missing", headers=owner)
    check_status(missing, 404, "unknown agent returns 404")

    print("\n--- 5. Workspace isolation & viewer RBAC ---")
    seed_second_workspace()
    viewer_client = httpx.Client(timeout=15)
    try:
        viewer_login = viewer_client.post(
            f"{AUTH_BASE}/api/auth/login",
            json={"email": VIEWER_EMAIL, "password": OWNER_PASSWORD},
        )
        if not check_status(viewer_login, 200, "viewer can sign in"):
            return
        viewer = auth_header(viewer_login.json()["access_token"])
        check(
            viewer_login.json()["role"] == "viewer",
            "viewer role resolved from membership",
        )

        viewer_list = viewer_client.get(f"{AUTH_BASE}/api/agents", headers=viewer)
        check_status(viewer_list, 200, "viewer can list agents")
        check(
            viewer_list.json()["agents"] == [],
            "viewer sees no agents from another workspace",
        )

        cross = viewer_client.get(
            f"{AUTH_BASE}/api/agents/{agent_id}", headers=viewer
        )
        check_status(cross, 404, "agent from another workspace is not visible")

        write_denied = viewer_client.post(
            f"{AUTH_BASE}/api/agents", headers=viewer, json=VALID_DRAFT
        )
        check_status(write_denied, 403, "viewer cannot create agents")
        check(
            write_denied.json()["detail"]["code"] == "permission_denied",
            "denial names the permission code",
        )

        publish_denied = viewer_client.post(
            f"{AUTH_BASE}/api/agents/{agent_id}/publish", headers=viewer
        )
        check_status(publish_denied, 403, "viewer cannot publish agents")

        delete_denied = viewer_client.delete(
            f"{AUTH_BASE}/api/agents/{agent_id}", headers=viewer
        )
        check_status(delete_denied, 403, "viewer cannot delete agents")
    finally:
        viewer_client.close()


def run_demo_tests(client: httpx.Client) -> None:
    print("\n--- 6. Demo mode (auth disabled) ---")
    catalog = client.get(f"{DEMO_BASE}/api/agents/catalog")
    check_status(catalog, 200, "demo mode catalogue loads without a token")
    check(
        catalog.json().get("industry") == "real_estate",
        "demo catalogue resolves the demo workspace",
    )

    listing = client.get(f"{DEMO_BASE}/api/agents")
    check_status(listing, 200, "demo mode agent list loads")
    before = len(listing.json()["agents"])

    created = client.post(
        f"{DEMO_BASE}/api/agents", json={**VALID_DRAFT, "name": "Demo Mode Agent"}
    )
    check_status(created, 201, "demo mode can create an agent")
    if created.status_code == 201:
        demo_id = created.json()["id"]
        published = client.post(f"{DEMO_BASE}/api/agents/{demo_id}/publish")
        check_status(published, 200, "demo mode can publish an agent")
        paused = client.post(f"{DEMO_BASE}/api/agents/{demo_id}/pause")
        check_status(paused, 200, "demo mode can pause an agent")
        deleted = client.delete(f"{DEMO_BASE}/api/agents/{demo_id}")
        check_status(deleted, 200, "demo mode can delete a paused agent")
    after = client.get(f"{DEMO_BASE}/api/agents").json()["agents"]
    check(len(after) == before, "demo mode list returns to its baseline")


def main() -> int:
    cleanup_db()
    print("=" * 58)
    print(" PONDO AGENT BUILDER VERIFICATION SUITE")
    print("=" * 58)

    auth_process = start_server(AUTH_PORT, auth=True)
    demo_process = None
    try:
        with httpx.Client(timeout=20) as auth_client:
            wait_for_server(AUTH_BASE, auth_client)
            run_auth_tests(auth_client)

        stop_server(auth_process)
        auth_process = None
        # Avoid SQLite lock overlap before the demo instance starts.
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
    print(" ALL AGENT BUILDER CHECKS PASSED")
    print("=" * 58)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
