"""Concurrent process checks using a disposable SQLite database and local mock receipts.

Run directly with the backend Python interpreter from an isolated project copy.
The workers synchronize after reading the same schedule and first-chat miss.
"""
import json
import multiprocessing
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _guard():
    def audit(event, args):
        if event in ("socket.connect", "socket.getaddrinfo", "socket.gethostbyname", "socket.sendto"):
            if event == "socket.connect" and sys._getframe(1).f_code.co_name == "_fallback_socketpair":
                return
            raise PermissionError("Test workers cannot use external transports.")
    sys.addaudithook(audit)


def _worker(root, gate, tid, batch_id, review_id):
    _guard()
    from sqlalchemy.orm import Session
    from agents.whatsapp_commander import execute_whatsapp_command
    from connectors.dependencies import ConnectorActor
    from connectors.whatsapp import bridge, queue, reviews, scheduler
    from connectors.whatsapp.client import whatsapp_client
    from db.base import open_session
    from db.models import WhatsAppConversation as Thread
    from fastapi import HTTPException

    def record(kind, **fields):
        with (Path(root) / f"{os.getpid()}.jsonl").open("a", encoding="utf8") as fp:
            print(json.dumps(dict(kind=kind, **fields)), file=fp)

    def mock(**kw):
        number = kw["to_phone"].lstrip("+")
        assert number.startswith("120255501")
        record("transport", phone=number)
        return {"messages": [{"id": f"mock-{number}-{os.getpid()}"}]}

    def compose(*args):
        gate.wait(60)
        return "Synthetic visit"

    with patch.object(whatsapp_client, "send_text_message", side_effect=mock), \
            patch.object(scheduler, "_compose_followup_message", side_effect=compose):
        with open_session() as db:
            result = scheduler.execute_single_task(db, tid, expected_run=0)
            assert result["status"] in ("running", "completed"), result
        gate.wait(60)
        with open_session() as db:
            assert scheduler.execute_single_task(db, tid, expected_run=0)["status"] == "completed"
        gate.wait(60)
        with open_session() as db:
            queue.run_one(db)
        gate.wait(60)

    original = Session.scalar
    def both_miss(session, stmt, *args, **kwargs):
        value = original(session, stmt, *args, **kwargs)
        if (not value and getattr(stmt, "column_descriptions", [{}])[0].get("expr") is Thread
                and not session.info.get("tested_miss")):
            session.info["tested_miss"] = True
            gate.wait(60)
        return value

    def bridge_mock(wid, **kw):
        assert wid == "personal"
        return mock(**kw)

    with patch.object(bridge, "get_session_status", return_value={"status":"connected"}), \
            patch.object(bridge, "list_contacts", return_value=[]), \
            patch.object(bridge, "send_text_message", side_effect=bridge_mock):
        with patch.object(Session, "scalar", both_miss):
            result = execute_whatsapp_command(workspace_id="personal", actor_role="owner",
                message_text="Message +12025550103 on WhatsApp saying Hello", history=[], ctx_data={})
            record("chat", action=result.metadata["whatsapp_action"])
        gate.wait(60)
        with open_session() as db:
            item = db.get(reviews.FollowUp, review_id)
            confirmation = reviews.Confirmation(phone=item.phone, body=item.body, confirm=True)
            gate.wait(60)
            try:
                reviewed = reviews.approve(review_id, confirmation,
                    ConnectorActor("personal", "operator", "owner"), db)
                assert reviewed["state"] == "sent"
                record("approval", result=200)
            except HTTPException as exc:
                assert exc.status_code == 409
                record("approval", result=409)
        gate.wait(60)


def main(root):
    _guard()
    # These environment overrides are private to this test process and its children.
    os.environ.update(ESTATEIQ_DATABASE_URL="sqlite:///" + (root / "test.db").as_posix(),
        ESTATEIQ_ENVIRONMENT="test", ESTATEIQ_WHATSAPP_BRIDGE_AUTOSTART="false",
        ESTATEIQ_WHATSAPP_ACCESS_TOKEN="mock_token", ESTATEIQ_GEMINI_API_KEY="",
        ESTATEIQ_JWT_SECRET="isolated-test-fixture-key-only-2026")
    from connectors.dependencies import ConnectorActor
    from connectors.whatsapp import batches, inbox, scheduler
    from connectors.whatsapp.crypto import encrypt_secret
    from db.base import Base, get_engine, open_session, utcnow
    from db.models import Workspace, WhatsAppConnection, WhatsAppConversation, WhatsAppScheduledTask
    from db.whatsapp import FollowUp, Recipient
    Base.metadata.create_all(get_engine())
    with open_session() as db:
        for wid in ("meta", "personal"):
            db.add(Workspace(id=wid, name=wid, slug=wid))
            db.commit()
            db.add(WhatsAppConnection(id=wid, workspace_id=wid, phone_number_id="channel-" + wid,
                waba_id="meta" if wid == "meta" else "wa_web_bridge", display_phone_number="12025550199",
                access_token_encrypted=encrypt_secret("mock_token"), verify_token="test", status="connected"))
            db.commit()
        tid = scheduler.create_scheduled_task(db, workspace_id="meta", customer_phone="+12025550101",
            title="Visit", next_run_at=utcnow())["id"]
        batch_id = batches._import(db, "meta", b"phone,name\n+12025550102,Demo\n", "test.csv", "", False)["id"]
        batches.start(batch_id, batches.Enqueue(goal="Qualify interest", pattern="Hi {{name}}", consent=True),
                      ConnectorActor("meta", "operator", "owner"), db)
        inbox.get_or_create_customer(db, "personal", "+12025550103")
        pending = scheduler.create_scheduled_task(db, workspace_id="personal", customer_phone="+12025550104",
            title="Visit", next_run_at=utcnow())
        assert scheduler.execute_single_task(db, pending["id"])["status"] == "awaiting_review"
        review_id = db.query(FollowUp).one().id

    ctx = multiprocessing.get_context("spawn")
    gate = ctx.Barrier(2)
    workers = [ctx.Process(target=_worker, args=(root, gate, tid, batch_id, review_id)) for _ in range(2)]
    try:
        for p in workers:
            p.start()
        for p in workers:
            p.join(150)
        codes = [p.exitcode for p in workers]
        print("worker exits", codes)
        assert codes == [0, 0]
    finally:
        for p in workers:
            if p.is_alive():
                p.terminate()
                p.join()
    rows = [json.loads(line) for f in root.glob("*.jsonl") for line in f.read_text().splitlines()]
    calls = sorted(r["phone"] for r in rows if r["kind"] == "transport")
    approvals = sorted(r["result"] for r in rows if r["kind"] == "approval")
    chats = sorted(r["action"] for r in rows if r["kind"] == "chat")
    print("mock destinations", calls, "approval HTTP", approvals, "chat actions", chats)
    assert calls == ["12025550101", "12025550102", "12025550103", "12025550104"]
    assert approvals == [200, 409] and chats == ["REVIEW", "SEND_WHATSAPP_MESSAGE"]
    with open_session() as db:
        assert db.get(WhatsAppScheduledTask, tid).run_count == 1
        assert db.get(Recipient, (batch_id, 2)).state == "sent"
        assert db.query(WhatsAppConversation).filter_by(workspace_id="personal").count() == 2
        assert db.get(FollowUp, review_id).state == "sent"
    get_engine().dispose()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        main(Path(directory))
