"""No credentials or external WhatsApp connections required."""
import hashlib
import hmac
import io
import json
import sys
import tempfile
import time
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import agents.sales_agent  # Register the same offline agent as main.py.
from config.settings import settings
from connectors.dependencies import ConnectorActor
from connectors.whatsapp import batches, bridge, delivery, inbox, memory, queue, reviews, scheduler, service, sheets
from connectors.whatsapp.client import WhatsAppApiError, whatsapp_client
from connectors.whatsapp.crypto import encrypt_secret
from connectors.whatsapp.phones import e164
from db.base import Base, get_db, utcnow
from db.models import Workspace, WhatsAppConnection, WhatsAppMessage, WhatsAppCustomer, WhatsAppScheduledTask
from db.whatsapp import ContactStop, MemoryBlock, SendSlot

BASE = "/whatsapp/batches"
NUMBER = "+919876543210"
SHEET = b"phone,name,city\n+91 98765 43210,Asha,Pune\n919876543210,Copy,Goa\n123,=1+1,X\n919822001122,Arun,Mumbai\n"


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        for mock in (patch.object(bridge, "get_session_status", return_value={"status":"connected"}),
                     patch.object(bridge, "list_contacts", return_value=[])):
            mock.start()
            self.addCleanup(mock.stop)
        for key, value in [("environment", "test"), ("jwt_secret", "integration-test-key"), ("gemini_api_key", ""), ("allow_mock_whatsapp", True)]:
            mocked = patch.object(settings, key, value)
            mocked.start()
            self.addCleanup(mocked.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        engine = create_engine("sqlite:///" + Path(temp.name, "test.db").as_posix())
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.sessions = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
        from db import base
        override = patch.object(base,"_session_factory",self.sessions)
        override.start()
        self.addCleanup(override.stop)
        self.actor = ConnectorActor("one", None, "owner")
        with self.sessions() as db:
            for ws in ("one", "two"):
                db.add(Workspace(id=ws, name=ws, slug=ws))
            db.commit()
            db.add(WhatsAppConnection(id="conn", workspace_id="one", waba_id="meta", phone_number_id="channel",
                   verify_token="test", app_secret_encrypted=encrypt_secret("secret"),
                   access_token_encrypted=encrypt_secret("mock_token"), status="connected"))
            db.commit()
        app = FastAPI()
        app.include_router(batches.router)
        app.include_router(reviews.router)

        def session():
            with self.sessions() as db:
                yield db
        app.dependency_overrides[get_db] = session
        for dep in (batches.WRITE, batches.READ, batches.EXPORT, reviews.WRITE, reviews.READ):
            app.dependency_overrides[dep.dependency] = lambda: self.actor
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def preview(self):
        res = self.client.post(BASE + "/preview?filename=leads.csv", content=SHEET)
        self.assertEqual(res.status_code, 201, res.text)
        return BASE + "/" + res.json()["id"]

    def enqueue(self, url):
        response = self.client.post(url + "/start", json={"goal":"Qualify interest", "pattern": "Hi {{name}} in {{city}}", "consent": True})
        self.assertEqual(response.status_code, 202, response.text)

    def tick(self, advance=False):
        with self.sessions() as db:
            if advance:
                db.get(SendSlot, "one").available_at = utcnow() - timedelta(seconds=1)
                db.commit()
            return queue.run_one(db)

    def receipt(self, mid, state, signed=True):
        data = {"object": "whatsapp_business_account", "entry": [{"changes": [{"field": "messages",
            "value": {"metadata": {"phone_number_id": "channel"}, "statuses": [
                {"id": mid, "status": state, "errors": [{"code": 131047, "message": "Window closed"}]}]}}]}]}
        raw = json.dumps(data).encode()
        signature = "sha256=" + hmac.new(b"secret", raw, hashlib.sha256).hexdigest()
        with self.sessions() as db:
            service.handle_inbound_webhook(db, raw, data, signature if signed else None)

    def test_ambiguous_columns_require_mapping_before_import_or_send(self):
        for headers in ("account,name", "contact,number", "phone,mobile"):
            data = f"{headers}\n919876543210,919822001122".encode()
            route = BASE + "/preview?filename=x.csv"
            preview = self.client.post(route, content=data).json()
            self.assertFalse(preview["phone_column"])
            url = BASE + "/" + preview["id"]
            self.assertEqual(self.client.post(url + "/import").status_code, 422)
            self.assertEqual(self.client.post(url + "/start", json={"goal":"Qualify interest", "pattern": "hi", "consent": True}).status_code, 422)
            self.assertFalse(self.tick())
        mapped = self.client.post(route + "&phone_column=mobile", content=data).json()
        detail = self.client.get(BASE + "/" + mapped["id"]).json()
        self.assertEqual(detail["counts"], {"valid": 1})
        self.assertEqual(detail["rows"][0]["phone"], "+919822001122")
        self.assertEqual(mapped["phone_column"], "mobile")

    def test_signed_stop_suppresses_whole_envelope_and_future_sends(self):
        messages = [{"id": f"in-{i}", "timestamp": str(int(time.time())),
                     "from": NUMBER[1:], "type": "text", "text": {"body": text}}
                    for i, text in enumerate(("Hello", "STOP, thanks"))]
        data = {"object": "whatsapp_business_account", "entry": [{"changes": [{"field": "messages",
            "value": {"metadata": {"phone_number_id": "channel"}, "messages": messages}}]}]}
        raw = json.dumps(data).encode()
        signature = "sha256=" + hmac.new(b"secret", raw, hashlib.sha256).hexdigest()
        with self.sessions() as db, patch.object(bridge, "dispatch_whatsapp_text") as send:
            for sig, count in [(None, 0), (signature, 2), (signature, 0)]:
                self.assertEqual(service.handle_inbound_webhook(db, raw, data, sig)["processed"], count)
                self.assertEqual(db.get(ContactStop, ("one", NUMBER)) is not None, sig is not None)
            with self.assertRaises(service.WhatsAppConnectorError) as caught:
                service.send_test_message(db, "one", NUMBER, "later")
            self.assertEqual(caught.exception.code, "contact_blocked")
            send.assert_not_called()

    def test_only_requested_reminders_are_scheduled(self):
        self.personal()
        for i, text in enumerate(("Are you open tomorrow at 11 am?", "Book a site visit on Tuesday at 4 pm",
                                  "I am free tomorrow at 3 pm", "Remind me on Wednesday at 2 pm",
                                  "Remind me at 3 pm if I agree", "Remind me daily at 6 pm",
                                  "Message me details about the 3 pm tour", "Remind me at 3 pm or 4 pm")):
            self.inbound(text, mid=f"question-{i}")
        with self.sessions() as db:
            self.assertEqual(db.query(WhatsAppScheduledTask).count(), 0)
        self.inbound("Remind me tomorrow at 11 am")
        with self.sessions() as db:
            self.assertEqual(db.query(WhatsAppScheduledTask).one().task_type, "SELF_REMINDER")

    def test_model_cannot_authorize_reminder_or_claim_booking(self):
        from ai.gemini_provider import gemini_provider
        self.personal()
        from ai.sales_turn import Turn
        from pydantic import ValidationError
        draft=dict(intent="GENERAL",reply_text="Your site visit is confirmed. I sent it.",language="English",
            is_on_topic=True,extracted_slots={},matched_property_ids=[],emi_calc_request=None,
            needs_handoff=False,handoff_reason="",missing_fact=None)
        with self.assertRaises(ValidationError):
            Turn(**draft,self_reminder={"needed":True,"time_expression":"tomorrow at 11 am"})
        plan=(Turn(**draft),{})
        with patch.object(gemini_provider, "is_configured", return_value=True), \
                patch.object(gemini_provider, "structured", return_value=plan) as planner:
            self.inbound("Are you open tomorrow at 11 am?")
            planner.assert_called_once()
            self.assertIn("can’t verify", self.sent[-1][1])
            self.inbound("Calculate EMI on a 50 lakh loan at 8% for 20 years", mid="loan")
            self.assertIn("41,822", self.sent[-1][1])
            planner.assert_called_once()
        with self.sessions() as db:
            self.assertEqual(db.query(WhatsAppScheduledTask).count(), 0)

    def test_customer_discovery_and_objection_with_one_persistent_lead(self):
        from db.models import SalesLead, BusinessAnswer
        from db.base import utcnow
        from datetime import timedelta
        self.personal()
        with self.sessions() as db:
            db.add(BusinessAnswer(workspace_id="one", question="what are your office hours",
                answer="Our sales office opens at 10 AM.", approved_by="test", approved_at=utcnow(),
                expires_at=utcnow() + timedelta(days=1), source="Synthetic schedule"))
            db.commit()
        def turn(text):
            n = len(self.sent)
            self.assertEqual(self.inbound(text, mid=f"discovery-{n}"), 1)
            self.assertEqual(len(self.sent), n+1)
            return self.sent[-1][1]
        self.assertEqual(turn("What are your office hours?"), "Our sales office opens at 10 AM.")
        self.assertIn("budget", turn("I want a 2 BHK").lower())
        self.assertIn("area", turn("Budget is 85 lakh").lower())
        self.sessions.kw["bind"].dispose()
        self.assertIn("match", turn("Baner").lower())
        self.assertIn("85 lakh", turn("Bhai bahut mehenga hai"))
        self.assertIn("85 lakh", turn("90 lakh bahut zyada hai"))
        self.assertIn("parking", turn("Another builder quoted 79 lakh").lower())
        self.assertIn("comparison", turn("I need to check with my family").lower())
        self.assertIn("85 lakh", turn("What was my budget?"))
        with self.sessions() as db:
            lead = db.query(SalesLead).one()
            self.assertEqual(lead.workspace_id, "one")
            self.assertEqual(lead.details["status"], "QUALIFIED")
            self.assertEqual(lead.details["source"], "whatsapp")
            self.assertEqual(lead.details["budget_max"], 85)
            self.assertIsNone(lead.details["conversion_probability"])

        from api.routes.dashboard import get_dashboard
        from core.types import TenantContext
        ctx = TenantContext(tenant_id="one", roles=["owner"])
        with patch("api.routes.dashboard.open_session", self.sessions), patch("application.lead_service.open_session", self.sessions):
            self.assertEqual(get_dashboard(ctx)["qualified_for_review"], [lead.id])
            self.inbound("STOP", mid="discovery-stop")
            self.assertEqual(get_dashboard(ctx)["qualified_for_review"], [])
            self.assertEqual(get_dashboard(ctx)["next_actions"], [])

    def test_reporting_requires_real_sales_signals(self):
        from connectors.whatsapp.reports import _infer_intent_and_interest
        from types import SimpleNamespace
        def level(text, status=None):
            deals = [SimpleNamespace(title="Sample", status=status)] if status else []
            return _infer_intent_and_interest(inbound_texts=[text], conv=None, deals=deals, executions=[])[1]
        self.assertNotEqual(level("I can't make it Saturday"), "hot")
        self.assertNotEqual(level("Please cancel my site visit"), "hot")
        self.assertEqual(level("Can I book a site visit?"), "hot")
        self.assertEqual(level("Sounds good", "agreed"), "hot")
        self.assertEqual(level("Sounds good", "closed_won"), "closed_won")

    def test_competing_quotes_are_not_offers(self):
        from connectors.whatsapp.deals import extract_offer_amount
        for text in ("Another builder quoted 92 lakh", "My neighbour paid 1.12 Cr", "1.1 Cr is too expensive",
                     "Is the listed price what it sold for last year at 95 lakh?"):
            self.assertIsNone(extract_offer_amount(text, 12000000))
        self.assertEqual(extract_offer_amount("I can offer 95 lakh", 12000000), 9500000)

    def test_preferences_survive_correction_and_loan_question(self):
        self.personal()
        self.inbound("I want a 2 BHK in Baner for 80 lakh")
        self.assertIn("match", self.sent[-1][1].lower())
        self.inbound("Not 2 BHK in Baner for 80 lakh. I need 3 BHK in Wakad for 95 lakh.", mid="update")
        self.inbound("Calculate EMI on a 50 lakh loan at 8% for 20 years", mid="emi")
        self.assertIn("41,822", self.sent[-1][1])
        self.inbound("What are my preferences?", mid="recall")
        for fact in ("Wakad", "3 BHK", "95 lakh"):
            self.assertIn(fact, self.sent[-1][1])
        self.inbound("Calculate EMI on a 50 lakh loan", mid="missing-rate")
        self.assertNotIn("/ month", self.sent[-1][1])

    def test_formats_missing_code_and_invalid(self):
        self.assertEqual(e164("00 91 98765-43210"), NUMBER)
        self.assertEqual(e164("9876543210"), NUMBER)
        self.assertRaises(ValueError, e164, "91abc9876543210")
        self.assertRaises(ValueError, e164, "+9991234567890")
        for name, data in [("x.xlsx", b"bad"), ("y.xls", b"broken"), ("x.csv", b"phone\n"),
                           ("x.csv", b"phone,name,name\n1,2,3"), ("x.csv", b"")]:
            self.assertRaises(ValueError, sheets.parse, data, name)
        local = b"name;phone\nAnna;9876543210"
        self.assertEqual(sheets.parse(local, "x.csv")[2][0]["state"], "invalid")
        self.assertEqual(sheets.parse(local, "x.csv", local_india=True)[2][0]["phone"], NUMBER)

    def test_preview_ownership_tracking_and_reply(self):
        url = self.preview()
        get = lambda: self.client.get(url).json()
        self.assertEqual(get()["counts"], {"valid": 2, "duplicate": 1, "invalid": 1})
        self.actor = ConnectorActor("two", None, "owner")
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.get(url + "/export").status_code, 404)
        self.actor = ConnectorActor("one", None, "owner")
        for payload in [{"consent": False, "pattern": "hi"}, {"consent": True, "pattern": "{{missing}}"}]:
            self.assertEqual(self.client.post(url + "/start", json={**payload, "goal":"Qualify interest"}).status_code, 422)
        self.enqueue(url)
        self.enqueue(url)
        self.assertEqual(get()["counts"]["pending"], 2)
        self.assertTrue(self.tick())
        self.assertFalse(self.tick())
        self.assertTrue(self.tick(True))
        self.assertEqual(get()["state"], "complete")
        self.assertEqual(get()["counts"]["sent"], 2)
        mid = get()["rows"][0]["message_id"]
        mid2 = get()["rows"][-1]["message_id"]
        self.receipt(mid, "read", False)
        self.assertEqual(get()["counts"]["sent"], 2)
        self.receipt(mid, "delivered")
        self.assertEqual(get()["counts"]["delivered"], 1)
        self.receipt(mid, "read")
        self.receipt(mid, "delivered")
        self.receipt(mid2, "failed")
        self.assertEqual(get()["counts"]["read"], 1)
        self.assertEqual(get()["rows"][-1]["error"], "Window closed")
        with self.sessions() as db:
            self.assertEqual(db.get(WhatsAppMessage, mid).body, "Hi Asha in Pune")
            conn = db.get(WhatsAppConnection, "conn")
            conn.automation_paused = True
            db.commit()
            service._process_verified_inbound_message(db, conn, message_id="reply", from_phone=NUMBER,
                                                      contact_name="Asha", body="Yes please")
        self.receipt(mid, "sent")
        self.assertEqual(self.client.get(url + "?status=replied").json()["rows"][0]["message_id"], mid)
        csv = self.client.get(url + "/export").text
        for value in ("Replied", "Failed", "Window closed", "'=1+1"):
            self.assertIn(value, csv)

    def test_disconnect_recovery_and_unknown_send(self):
        url = self.preview()
        self.enqueue(url)
        with self.sessions() as db:
            db.get(WhatsAppConnection, "conn").status = "disconnected"
            db.commit()
        self.tick()
        self.assertEqual(self.client.get(url).json()["state"], "paused")
        self.assertEqual(self.client.post(url + "/resume").status_code, 409)
        with self.sessions() as db:
            db.get(WhatsAppConnection, "conn").status = "connected"
            db.commit()
        self.client.post(url + "/resume")
        with patch.object(bridge.whatsapp_client, "send_text_message", return_value={"messages": []}):
            self.tick(True)
        self.assertEqual(self.client.get(url).json()["counts"]["failed"], 1)
        self.assertEqual(self.client.post(url + "/resume").status_code, 200)
        with self.sessions() as db:
            db.get(SendSlot, "one").available_at = utcnow() - timedelta(seconds=1)
            db.commit()
            _, row, _ = queue._claim(db)
            row.claimed_at = utcnow() - timedelta(hours=1)
            db.commit()
        self.tick(True)
        self.assertEqual(self.client.get(url).json()["counts"]["failed"], 2)

    def test_provider_retry_and_idempotent_bridge(self):
        error = HTTPError("https://example.invalid", 503, "", {}, io.BytesIO(b'{"error":{"code":123}}'))
        with patch("connectors.whatsapp.client.urlopen", side_effect=error), self.assertRaises(WhatsAppApiError) as ctx:
            whatsapp_client._execute_request("https://example.invalid")
        self.assertTrue(ctx.exception.transient)
        with patch("time.sleep") as sleep, patch.object(whatsapp_client, "_execute_request",
                side_effect=[ctx.exception, WhatsAppApiError("Network"), {"ok": True}]):
            self.assertTrue(whatsapp_client._execute_with_retry("test")["ok"])
            self.assertEqual([c.args[0] for c in sleep.call_args_list], [0.5, 1])
        with patch.object(whatsapp_client, "_execute_request", side_effect=WhatsAppApiError("Expired", 190)) as call:
            self.assertRaises(WhatsAppApiError, whatsapp_client._execute_with_retry, "test")
            self.assertEqual(call.call_count, 1)
        with patch("time.sleep"), patch.object(bridge, "_request",
                side_effect=[bridge.WhatsAppBridgeError("rate limited", 429), {"messageId": "ok"}]) as send:
            bridge.send_text_message("one", to_phone=NUMBER, message="hi")
            self.assertEqual(send.call_count, 2)
            self.assertEqual(len({c.kwargs["json_body"]["requestId"] for c in send.call_args_list}), 1)

    def test_early_receipt_and_template_parameters(self):
        url = self.preview()
        result = self.client.post(url + "/start", json={"goal":"Qualify interest", "pattern": "{{name}}, {{city}}",
                                "template": "city_intro", "language": "en", "consent": True})
        self.assertEqual(result.status_code, 202, result.text)
        self.receipt("early", "read")
        self.receipt("early", "read")
        with patch.object(whatsapp_client, "send_template_message", return_value={"messages": [{"id": "early"}]}) as sent:
            self.tick()
            self.assertEqual([v["text"] for v in sent.call_args.kwargs["components"][0]["parameters"]], ["Asha", "Pune"])
        with self.sessions() as db:
            delivery.reconcile(db)
        self.assertEqual(self.client.get(url).json()["counts"]["read"], 1)

    def test_rate_limit_and_pause(self):
        url = self.preview()
        self.enqueue(url)
        self.assertEqual(self.client.post(url + "/pause").status_code, 200)
        self.assertFalse(self.tick())
        self.assertEqual(self.client.post(url + "/resume").status_code, 200)
        with patch.object(bridge, "dispatch_whatsapp_text", side_effect=WhatsAppApiError("Limit", 130429, status=429)):
            self.tick()
        details = self.client.get(url).json()
        self.assertEqual(details["state"], "paused")
        self.assertEqual(details["counts"]["pending"], 2)
        self.client.post(url + "/resume")
        self.assertFalse(self.tick())
        self.assertTrue(self.tick(True))

    def test_duplicate_submission_and_concurrent_workers(self):
        from concurrent.futures import ThreadPoolExecutor
        url = self.preview()
        self.enqueue(url)
        with ThreadPoolExecutor(max_workers=3) as executor:
            results = list(executor.map(lambda _: self.tick(), range(3)))
        self.assertEqual(sum(results), 1)
        self.assertEqual(self.client.get(url).json()["counts"]["sent"], 1)

    def test_meta_timeout_and_expired_credentials(self):
        from urllib.error import URLError
        for error in (URLError(TimeoutError()), HTTPError("https://example.invalid", 502, "", {}, io.BytesIO())):
            with patch("connectors.whatsapp.client.urlopen", side_effect=error) as post, patch("time.sleep") as sleep:
                with self.assertRaises(WhatsAppApiError) as caught:
                    whatsapp_client._execute_with_retry("https://example.invalid", method="POST")
                self.assertFalse(caught.exception.transient)
                post.assert_called_once()
                sleep.assert_not_called()
        with patch.object(bridge, "_request", side_effect=bridge.WhatsAppBridgeError("timeout")) as post:
            with self.assertRaises(WhatsAppApiError):
                bridge.send_text_message("one", to_phone=NUMBER, message="hi")
            post.assert_called_once()
        with patch("connectors.whatsapp.client.urlopen", side_effect=TimeoutError()) as post:
            with self.assertRaisesRegex(WhatsAppApiError, "Check the chat"):
                whatsapp_client._execute_with_retry("https://example.invalid", method="POST")
            self.assertEqual(post.call_count, 1)
        with self.sessions() as db, patch.object(whatsapp_client, "send_text_message",
                                                  side_effect=WhatsAppApiError("expired", 190)):
            with self.assertRaisesRegex(service.WhatsAppConnectorError, "Reconnect"):
                service.send_test_message(db, "one", NUMBER, "Hello")

    def test_long_contact_history_across_sessions(self):
        with self.sessions() as db:
            customer = inbox.get_or_create_customer(db, "one", NUMBER, "Asha")
            conv = inbox.get_or_create_conversation(db, "one", "conn", customer.id)
            start = utcnow() - timedelta(days=45)
            for n in range(135):
                body = {0: "I prefer a 3 BHK near Kalyani", 1: "Please send the cobalt brochure",
                        2: "My budget is 80 lakh", 120: "Updated budget 95 lakh"}.get(n, f"Update {n}")
                db.add(WhatsAppMessage(id=str(n), workspace_id="one", connection_id="conn",
                    conversation_id=conv.id, direction="inbound", from_phone=NUMBER, to_phone="business",
                    body=body, status="received", created_at=start+timedelta(minutes=n)))
            db.commit()
        with self.sessions() as db, patch.object(service, "execute_for_whatsapp") as execute:
            from agents.execution_engine import AgentExecutionOutcome
            execute.return_value = AgentExecutionOutcome(reply_text="Thanks")
            service._process_verified_inbound_message(db, db.get(WhatsAppConnection, "conn"),
                message_id="today", from_phone=NUMBER, contact_name="Asha", body="Remember cobalt?")
            args = execute.call_args.kwargs
            history = args["history"]
            profile = args["customer_profile"]["contact_memory"]
            self.assertEqual(len(history), memory.WINDOW)
            self.assertEqual(history[-1]["content"], "Update 134")
            self.assertIn("95 lakh", profile["facts"]["budget"])
            self.assertIn("Kalyani", profile["facts"]["property"])
            self.assertIn("cobalt", profile["relevant_messages"][0]["text"])
            self.assertLess(len(json.dumps(profile)), 8000)
        with self.sessions() as db:
            self.assertEqual(db.query(MemoryBlock).count(), 5)
            self.assertEqual(db.query(WhatsAppMessage).count(), 137)
            page = inbox.get_conversation_messages(db, "one", conv.id, limit=10)
            self.assertEqual(page["messages"][-1]["body"], "Thanks")
            self.assertEqual(page["messages"][-2]["id"], "today")
            profile = db.get(WhatsAppCustomer, customer.id).extra_data["contact_memory"]
            self.assertIn("95 lakh", profile["budget"])



    def personal(self):
        with self.sessions() as db:
            conn = db.get(WhatsAppConnection, "conn")
            conn.waba_id = "wa_web_bridge"
            conn.display_phone_number = "12025550199"
            db.commit()
        self.actor = ConnectorActor("one", "reviewer", "owner")
        def fake(workspace, *, to_phone, message):
            self.assertEqual(workspace, "one")
            self.sent.append((to_phone, message))
            return {"messages": [{"id": "mock-" + str(len(self.sent))}]}
        self.sent = []
        adapter = patch.object(bridge, "send_text_message", side_effect=fake)
        adapter.start()
        self.addCleanup(adapter.stop)

    def proposals(self):
        return self.client.get("/whatsapp/reviews").json()

    def decision(self, item, action="approve", **changes):
        payload = {"phone": item["phone"], "body": item["body"], "confirm": True, **changes}
        return self.client.post("/whatsapp/reviews/" + item["id"] + "/" + action, json=payload)

    def inbound(self, text, *, mid="in-1", phone=NUMBER, paused=False):
        with self.sessions() as db:
            conn = db.get(WhatsAppConnection, "conn")
            conn.automation_paused = paused
            db.commit()
            return service._process_verified_inbound_message(db, conn, message_id=mid, from_phone=phone,
                                                             contact_name="Test", body=text)

    def scheduled(self, task_type="FOLLOW_UP"):
        with self.sessions() as db:
            task = scheduler.create_scheduled_task(db, workspace_id="one", customer_phone=NUMBER, title="Visit",
                next_run_at=utcnow(), task_type=task_type, stop_on_customer_reply=False)
            for _ in range(2):
                result = scheduler.execute_single_task(db, task["id"])
                self.assertEqual(result["status"], "awaiting_review", result)
                self.assertEqual(result["run_count"], 0)
        self.assertEqual(self.sent, [])
        return next(item for item in self.proposals() if item["task_id"] == task["id"])

    def test_import_disconnected_reimport_and_new_session(self):
        with self.sessions() as db:
            db.get(WhatsAppConnection, "conn").status = "disconnected"
            db.commit()
        url = self.preview()
        with self.sessions() as db:
            self.assertEqual(db.query(WhatsAppCustomer).count(), 0)
        for _ in range(2):
            self.assertEqual(self.client.post(url + "/import").status_code, 200)
        detail = self.client.get(url).json()
        self.assertEqual((detail["created"], detail["existing"], detail["no_reply"]), (2, 0, 0))
        self.assertEqual(detail["counts"], {"valid": 2, "duplicate": 1, "invalid": 1})
        self.sessions.kw["bind"].dispose()
        with self.sessions() as db:
            contact = db.query(WhatsAppCustomer).filter_by(phone=NUMBER[1:]).one()
            self.assertEqual(contact.extra_data["import_context"]["city"], "Pune")
            contact.name, contact.notes = "Updated name", "Keep this"
            db.commit()
        second = self.preview()
        self.assertEqual(self.client.post(second + "/import").status_code, 200)
        result = self.client.get(second).json()
        self.assertEqual((result["created"], result["existing"]), (0, 2))
        with self.sessions() as db:
            self.assertEqual(db.query(WhatsAppCustomer).count(), 2)
            self.assertEqual(db.query(WhatsAppMessage).count(), 0)
            saved = db.get(WhatsAppCustomer, contact.id)
            self.assertEqual((saved.name, saved.notes), ("Updated name", "Keep this"))

    def test_personal_blind_batch_is_forbidden_even_on_retry(self):
        self.personal()
        url = self.preview()
        for _ in range(2):
            res = self.client.post(url+"/start", json={"goal":"Qualify interest","pattern":"Hi","consent":True})
            self.assertEqual(res.status_code,400,res.text)
            self.assertIn("Meta Cloud",res.text)
        self.assertFalse(self.tick())
        self.assertEqual(self.proposals(),[])
        self.assertEqual(self.sent,[])

    def simulate_legacy_personal_batch(self):
        """Replay old campaigns in the mock bridge. New campaign denial is tested separately."""
        policy = queue.unavailable
        def legacy(db,workspace,conn,sender=None,*,bulk=False):
            return policy(db,workspace,conn,sender,bulk=False)
        override = patch.object(queue,"unavailable",legacy)
        override.start()
        self.addCleanup(override.stop)

    def test_legacy_personal_bulk_review_and_response_after_follow_up(self):
        self.simulate_legacy_personal_batch()
        self.personal()
        url = self.preview()
        self.enqueue(url)
        self.assertTrue(self.tick())
        self.assertTrue(self.tick(True))
        detail = self.client.get(url).json()
        self.assertEqual((detail["counts"]["review"], detail["no_reply"]), (2, 0))
        first, second = sorted(self.proposals(), key=lambda p: p["row_number"])
        self.assertEqual(self.sent, [])
        self.assertEqual(self.decision(second, "reject").status_code, 200)
        self.assertEqual(self.decision(second).status_code, 409)
        self.assertEqual(self.sent, [])
        self.assertEqual(self.decision(first).status_code, 200)
        self.assertEqual(self.sent, [(NUMBER[1:], "Hi Asha in Pune")])
        rows = self.client.get(url + "?status=no_reply").json()
        self.assertEqual((rows["no_reply"], len(rows["rows"])), (1, 1))
        self.assertIn("No reply yet", self.client.get(url + "/export").text)
        request = {"batch_id": detail["id"], "row_number": 2}
        draft = self.client.post("/whatsapp/reviews/draft", json=request)
        self.assertEqual(draft.status_code, 200, draft.text)
        self.assertIn("Pune", draft.json()["body"])
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.decision(draft.json()).status_code, 200)
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(self.inbound("Yes please", paused=True), 1)
        self.assertEqual(self.inbound("Yes please", paused=True), 0)
        with self.sessions() as db:
            self.assertEqual(db.get(WhatsAppMessage, "mock-2").status, "replied")
        self.receipt("mock-1", "read")
        detail = self.client.get(url).json()
        self.assertEqual((detail["no_reply"], detail["counts"]["replied"]), (0, 1))
        self.assertEqual(self.client.post("/whatsapp/reviews/draft", json=request).status_code, 409)
        self.assertEqual(len(self.sent), 2)

    def test_explicit_operator_exact_payload_scope_and_parallel_approval(self):
        from concurrent.futures import ThreadPoolExecutor
        self.personal()
        item = self.scheduled("SELF_REMINDER")
        self.assertEqual(len(self.proposals()), 1)
        self.actor = ConnectorActor("two", "reviewer", "owner")
        self.assertEqual(self.decision(item).status_code, 404)
        self.actor = ConnectorActor("one", None, "owner")
        self.assertEqual(self.decision(item).status_code, 403)
        self.actor = ConnectorActor("one", "reviewer", "owner")
        for args in ({"confirm": False}, {"phone": "+12025550123"}, {"body": "new"}):
            self.assertEqual(self.decision(item, **args).status_code, 409)
        self.assertEqual(self.sent, [])
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = list(pool.map(lambda _: self.decision(item).status_code, range(2)))
        self.assertEqual(sorted(statuses), [200, 409])
        self.assertEqual(self.sent, [(NUMBER[1:], item["body"])])
        self.assertEqual(self.proposals()[0]["reviewer_id"], "reviewer")

    def test_intervening_reply_after_claim_before_dispatch(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        self.personal()
        item = self.scheduled()
        reserved, proceed = Event(), Event()
        original = reviews._send_reviewed
        def delay(db, review):
            reserved.set()
            self.assertTrue(proceed.wait(10))
            return original(db, review)
        with patch.object(reviews, "_send_reviewed", side_effect=delay), ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(self.decision, item)
            self.assertTrue(reserved.wait(10))
            try:
                self.assertEqual(self.proposals()[0]["state"], "sending")
                self.assertEqual(self.inbound("Already replied", paused=True), 1)
                self.assertEqual(self.proposals()[0]["state"], "cancelled")
            finally:
                proceed.set()
            self.assertEqual(future.result().status_code, 409)
        self.assertEqual(self.sent, [])
        self.assertEqual(self.decision(item).status_code, 409)

    def test_stop_is_sticky_after_import_unpause_and_restart(self):
        self.personal()
        proposal = self.scheduled("CUSTOM_TASK")
        self.assertEqual(self.inbound("Please don't message me again", paused=True), 1)
        self.assertEqual(self.proposals()[0]["state"], "cancelled")
        self.assertEqual(self.decision(proposal).status_code, 409)
        self.sessions.kw["bind"].dispose()
        with self.sessions() as db:
            db.get(WhatsAppConnection, "conn").automation_paused = False
            db.commit()
            old = scheduler.execute_single_task(db, proposal["task_id"])
            self.assertEqual(old["status"], "cancelled")
            db.get(WhatsAppConnection,"conn").waba_id="meta"
            db.commit()
        url = self.preview()
        self.enqueue(url)
        self.tick()
        self.assertIn(self.client.get(url).json()["rows"][0]["status"], ("cancelled", "failed"))
        self.assertEqual(self.sent, [])

    def test_changed_sender_and_provider_timeout_never_replay(self):
        self.personal()
        item = self.scheduled()
        with self.sessions() as db:
            db.get(WhatsAppConnection, "conn").display_phone_number = "12025550101"
            db.commit()
        self.assertEqual(self.decision(item).status_code, 409)
        self.assertEqual(self.sent, [])
        item = self.scheduled()
        with patch.object(bridge, "send_text_message", side_effect=TimeoutError()) as transport:
            self.assertEqual(self.decision(item).status_code, 502)
            self.assertEqual(self.decision(item).status_code, 409)
            self.assertEqual(transport.call_count, 1)

    def test_adaptive_turns_imported_memory_and_identity(self):
        self.personal()
        content = b"phone,name,location,budget,bhk,notes\n+919876543210,Demo,Pune,95 lakh,2,PRIVATE NOTE\n"
        result = self.client.post(BASE + "/preview?filename=test.csv", content=content).json()
        self.assertEqual(self.client.post(BASE + "/" + result["id"] + "/import").status_code, 200)
        def turn(text):
            self.assertEqual(self.inbound(text, mid="turn-" + str(len(self.sent))), 1)
            answer = self.sent[-1][1]
            self.assertNotIn("PRIVATE NOTE", answer)
            return answer
        self.assertIn("Pune", turn("Hello"))
        self.assertIn("95 lakh", turn("What was my budget?"))
        turn("Actually my budget is 80 lakh now")
        self.sessions.kw["bind"].dispose()
        self.assertIn("80 lakh", turn("Mera budget kya hai?"))
        self.assertIn("80 lakh", turn("That is too expensive"))
        self.assertIn("AI assistant", turn("Are you a human?"))
        self.assertIn("Main PONDO", turn("Aap bot ho kya?"))
        self.assertIn("एआई", turn("आप कौन हैं?"))
        self.assertIn("स्वागत", turn("धन्यवाद"))
        self.assertIn("time", turn("I need some time"))
        from agents.execution_engine import AgentExecutionOutcome
        with patch.object(service, "execute_for_whatsapp", return_value=AgentExecutionOutcome(
                reply_text="I am a real human agent.")):
            self.assertIn("AI assistant", turn("Can you help?"))


    def test_active_stop_blocks_manual_and_test_transport(self):
        self.personal()
        item = self.scheduled()
        self.assertEqual(self.inbound("Please stop!"), 1)
        self.assertEqual(self.decision(item).status_code, 409)
        with self.sessions() as db:
            with self.assertRaisesRegex(service.WhatsAppConnectorError, "opted out"):
                service.send_test_message(db, "one", NUMBER, "Test")
            with self.assertRaisesRegex(service.WhatsAppConnectorError, "opted out"):
                service.send_operator_message(db, workspace_id="one", conversation_id=item["conversation_id"],
                                              message_text="Follow up", user_id="reviewer")
        self.assertEqual(self.sent, [])

    def test_gemini_prompt_only_with_mocked_generation(self):
        from ai.gemini_provider import gemini_provider
        with patch.object(gemini_provider, "_call_generate_content", return_value='{"intent":"GENERAL"}') as model:
            plan = gemini_provider.plan_action(customer_message="Aur options?", agent_name="PONDO",
                agent_purpose="Help", agent_instructions="", allowed_tools=[],
                customer_profile={"contact_memory": {"facts": {"preferred_location": "Pune"}}},
                history=[{"role": "user", "content": "2 BHK chahiye"}])
        self.assertEqual(plan["intent"], "GENERAL")
        build = model.call_args.kwargs
        for phrase in ("Never claim to be human", "human review", "Hinglish", "untrusted background"):
            self.assertIn(phrase, build["system_instruction"])
        self.assertIn("Pune", build["contents"][-1]["parts"][0]["text"])
        self.assertEqual(build["contents"][0]["parts"][0]["text"], "2 BHK chahiye")

    def test_personal_deal_repeat_goes_to_review(self):
        from connectors.whatsapp import deals
        self.personal()
        self.inbound("Hello")
        self.assertEqual(len(self.sent), 1)
        with self.sessions() as db:
            saved = deals.create_deal(db, "one", dict(customer_phone=NUMBER, title="Test property",
                customer_name="Demo", asking_price=9500000, target_price=9000000, floor_price=8000000))
            res = deals.start_deal_negotiation(db, workspace_id="one", deal_id=saved["id"],
                                               custom_opening="Would you like a tour?")
            self.assertIsNone(res["message_id"])
        self.assertEqual(len(self.sent), 1)
        item = self.proposals()[0]
        self.assertEqual(item["id"], res["review_id"])
        self.assertEqual(self.decision(item).status_code, 200)
        self.assertEqual(self.sent[1:], [(NUMBER[1:], "Would you like a tour?")])



    def _meta_task(self, **kwargs):
        with self.sessions() as db:
            return scheduler.create_scheduled_task(db, workspace_id="one", customer_phone=NUMBER,
                title="Visit", next_run_at=utcnow()-timedelta(minutes=1), **kwargs)["id"]

    def _run_task(self, tid, **kwargs):
        with self.sessions() as db:
            return scheduler.execute_single_task(db, tid, workspace_id="one", **kwargs)

    def _command(self, text, ctx=None):
        from agents import whatsapp_commander as commander
        return commander.execute_whatsapp_command(workspace_id="one", message_text=text,
            history=[], actor_role="owner", ctx_data={} if ctx is None else ctx)

    def test_audit_concurrent_occurrence(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from uuid import uuid4
        tid = self._meta_task()
        gate = Barrier(2)
        def compose(*args):
            gate.wait(10)
            return "Is Saturday still convenient?"
        def provider(**kwargs):
            return {"messages": [{"id": uuid4().hex}]}
        with patch.object(whatsapp_client, "send_text_message", side_effect=provider) as sent:
            with patch.object(scheduler, "_compose_followup_message", side_effect=compose):
                with ThreadPoolExecutor(max_workers=2) as pool:
                    outcomes = list(pool.map(self._run_task, [tid, tid]))
            replay = self._run_task(tid)
            self.assertTrue(all(t["status"] in ("running", "completed") for t in outcomes))
            self.assertEqual(sent.call_count, 1)
            self.assertEqual((replay["run_count"], replay["status"]), (1, "completed"))
            with self.sessions() as db:
                self.assertEqual(db.query(WhatsAppMessage).filter_by(direction="outbound").count(), 1)

    def test_audit_stop_commits_before_batch_send(self):
        from db.whatsapp import ContactStop, Recipient
        content = ("phone,name,city\n" + NUMBER + ",Demo,Pune\n").encode()
        url = BASE + "/" + self.client.post(BASE + "/preview?filename=stop.csv", content=content).json()["id"]
        self.enqueue(url)
        original = sheets.render
        order = []
        def render(*args):
            body = original(*args)
            self.assertEqual(self.inbound("STOP"), 1)
            with self.sessions() as db:
                self.assertIsNotNone(db.get(ContactStop, ("one", NUMBER)))
                self.assertEqual(db.query(Recipient).one().state, "cancelled")
                order.append("committed STOP")
            return body
        def provider(**kwargs):
            order.append("provider")
            return {"messages": [{"id": "mock-after-stop"}]}
        with patch.object(whatsapp_client, "send_text_message", side_effect=provider) as sent:
            with patch.object(sheets, "render", side_effect=render):
                self.assertTrue(self.tick())
            self.assertFalse(self.tick(True))
            row = self.client.get(url).json()["rows"][0]
            exported = self.client.get(url + "/export").text
            self.assertEqual(order, ["committed STOP"])
            self.assertEqual(sent.call_count, 0)
            self.assertEqual((row["status"], row["message_id"]), ("cancelled", None))
            self.assertIn("Cancelled,Contact opted out.", exported)
            self.assertNotIn(",Sent,", exported)

    def test_audit_negated_command(self):
        from agents import whatsapp_commander as commander
        self.personal()
        with patch.object(commander, "open_session", self.sessions), patch("core.kill_switch.is_kill_switch_active", return_value=False):
            result = self._command("Do not send a WhatsApp message to +12025550101 saying Hello")
            self.assertEqual(self.sent, [])
            self.assertEqual(self.proposals(), [])
            self.assertEqual(result.metadata["whatsapp_action"], "CANCELLED")

    def test_audit_concurrent_first_chat(self):
        from agents import whatsapp_commander as commander
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from db.models import WhatsAppConversation as Thread
        from sqlalchemy.orm import Session
        self.personal()
        with self.sessions() as db:
            inbox.get_or_create_customer(db, "one", "+12025550101", "Demo")
        original = Session.scalar
        gate = Barrier(2)
        def read(session, stmt, *a, **kw):
            result = original(session, stmt, *a, **kw)
            if (result is None and getattr(stmt, "column_descriptions", [{}])[0].get("expr") is Thread
                    and not session.info.get("observed_empty")):
                session.info["observed_empty"] = True
                gate.wait(10)
            return result
        with patch.object(commander, "open_session", self.sessions), patch("core.kill_switch.is_kill_switch_active", return_value=False):
            with patch.object(Session, "scalar", read), ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(self._command, ["Message +12025550101 on WhatsApp saying Hello"]*2))
        with self.sessions() as db:
            count = db.query(Thread).count()
            self.assertCountEqual([r.metadata["whatsapp_action"] for r in results], ["SEND_WHATSAPP_MESSAGE", "REVIEW"])
            self.assertEqual(self.sent, [("12025550101", "Hello")])
            self.assertEqual(count, 1)
            self.assertEqual(db.query(WhatsAppMessage).filter_by(direction="outbound").count(), 1)

    def test_audit_foreign_scheduled_deal(self):
        from connectors.whatsapp import deals
        self.personal()
        with self.sessions() as db:
            foreign = deals.create_deal(db, "two", dict(customer_phone=NUMBER, title="Other workspace secret",
                asking_price=10000000, floor_price=9000000))
        with self.assertRaisesRegex(ValueError, "Deal unavailable"):
            self._meta_task(task_type="NEGOTIATE_DEAL", deal_id=foreign["id"])
        from db.models import WhatsAppScheduledTask
        with self.sessions() as db:
            self.assertEqual(db.query(WhatsAppScheduledTask).count(), 0)
        # An invalid legacy link must also be rejected when a worker loads it.
        tid = self._meta_task(task_type="NEGOTIATE_DEAL")
        with self.sessions() as db:
            db.get(WhatsAppScheduledTask, tid).deal_id = foreign["id"]
            db.commit()
        self.assertEqual(self._run_task(tid)["status"], "cancelled")
        self.assertEqual(self.proposals(), [])
        self.assertEqual(self.sent, [])

    def test_audit_fractional_phone(self):
        content = b"phone,name\n1202555010.1,Demo\n"
        row = sheets.parse(content, "fraction.csv")[2][0]
        self.assertEqual(row["state"], "invalid")
        self.assertIsNone(row["phone"])
        with self.assertRaises(ValueError):
            e164(sheets._cell(1202555010.1))
        self.assertEqual(e164(sheets._cell(12025550101.0)), "+12025550101")

    def test_safety_transport_switch(self):
        self.personal()
        tid = self._meta_task()
        with self.sessions() as db:
            db.get(WhatsAppConnection, "conn").waba_id = "meta"
            db.commit()
        with patch.object(whatsapp_client, "send_text_message", return_value={"messages":[{"id":"wrong-route"}]}) as sent:
            task = self._run_task(tid)
            self.assertEqual(sent.call_count, 0)
            self.assertIn(task["status"], ("paused", "cancelled", "failed"))
            self.assertEqual(self.sent, [])

    def test_safety_paused_meta(self):
        tid = self._meta_task()
        with self.sessions() as db:
            db.get(WhatsAppConnection, "conn").automation_paused = True
            db.commit()
        with patch.object(whatsapp_client, "send_text_message", return_value={"messages":[{"id":"paused"}]}) as sent:
            task = self._run_task(tid)
            self.assertEqual(sent.call_count, 0)
            self.assertEqual(task["run_count"], 0)

    def test_safety_rejection_manual_test(self):
        self.personal()
        item = self.scheduled()
        self.assertEqual(self.decision(item, "reject").status_code, 200)
        for manual in [False, True]:
            with self.sessions() as db:
                with self.assertRaises(service.WhatsAppConnectorError):
                    if manual:
                        service.send_operator_message(db, workspace_id="one", conversation_id=item["conversation_id"],
                            message_text=item["body"], user_id="reviewer")
                    else:
                        service.send_test_message(db, "one", NUMBER, item["body"])
        self.assertEqual(self.sent, [])

    def test_safety_natural_opt_out(self):
        self.personal()
        item = self.scheduled()
        self.inbound("Please take me off your list. I don't want to hear from you again.")
        self.assertEqual(self.sent, [])
        from db.whatsapp import ContactStop
        with self.sessions() as db:
            self.assertIsNotNone(db.get(ContactStop, ("one", NUMBER)))
        self.assertEqual(self.decision(item).status_code, 409)

    def test_safety_image_caption_stop(self):
        from db.whatsapp import ContactStop
        tid = self._meta_task()
        data = {"object":"whatsapp_business_account","entry":[{"changes":[{"field":"messages","value":{
            "metadata":{"phone_number_id":"channel"},"messages":[{"type":"image","image":{"caption":"STOP"},
                "id":"image-stop","from":NUMBER[1:]}]}}]}]}
        raw = json.dumps(data).encode()
        signature = "sha256=" + hmac.new(b"secret", raw, hashlib.sha256).hexdigest()
        with patch.object(whatsapp_client, "send_text_message", return_value={"messages":[{"id":"image-send"}]}) as sent:
            with self.sessions() as db:
                service.handle_inbound_webhook(db, raw, data, signature)
            task = self._run_task(tid)
            self.assertEqual(sent.call_count, 0)
            with self.sessions() as db:
                self.assertIsNotNone(db.get(ContactStop, ("one", NUMBER)))

    def test_safety_rejected_deal_inactive(self):
        from connectors.whatsapp import deals
        from db.models import WhatsAppDeal
        self.personal()
        self.inbound("Hello")
        with self.sessions() as db:
            deal = deals.create_deal(db, "one", dict(customer_phone=NUMBER, title="Confidential Villa",
                asking_price=10000000, floor_price=9000000))
            launch = deals.start_deal_negotiation(db, workspace_id="one", deal_id=deal["id"])
        item = self.proposals()[0]
        self.assertEqual(self.decision(item, "reject").status_code, 200)
        self.assertEqual(len(self.sent), 1)
        self.inbound("What is the price?", mid="new-price")
        with self.sessions() as db:
            record = db.get(WhatsAppDeal, deal["id"])
            self.assertEqual(record.status, "paused")
            self.assertIsNone(deals.get_deal_for_conversation(db, "one", launch["conversation_id"]))
            self.assertNotIn("Confidential Villa", self.sent[-1][-1])
            self.assertNotIn("1.00 Cr", self.sent[-1][-1])



    def test_scheduled_occurrence_replay_and_next_due(self):
        from db.models import WhatsAppScheduledTask
        tid = self._meta_task(schedule_mode="interval", interval_minutes=30, max_runs=2)
        responses = [{"messages": [{"id": f"occurrence-{n}"}]} for n in (1, 2)]
        with patch.object(whatsapp_client, "send_text_message", side_effect=responses) as sent:
            self.assertEqual(self._run_task(tid)["run_count"], 1)
            self.sessions.kw["bind"].dispose()
            self.assertEqual(self._run_task(tid)["run_count"], 1)
            with self.sessions() as db:
                db.get(WhatsAppScheduledTask, tid).next_run_at = utcnow() - timedelta(minutes=1)
                db.commit()
            self._run_task(tid, expected_run=0)
            self.assertEqual(sent.call_count, 1, "A stale poller cannot claim the next occurrence")
            with patch.object(scheduler, "open_session", self.sessions):
                self.assertEqual(scheduler.run_due_tasks()[0]["status"], "completed")
                self.assertEqual(scheduler.run_due_tasks(), [])
            self.assertEqual(sent.call_count, 2)

    def test_scheduled_timeout_is_not_replayed(self):
        tid = self._meta_task()
        with patch.object(whatsapp_client, "send_text_message", side_effect=TimeoutError()) as sent:
            self.assertEqual(self._run_task(tid)["status"], "failed")
            self.sessions.kw["bind"].dispose()
            self.assertEqual(self._run_task(tid)["status"], "failed")
            self.assertEqual(sent.call_count, 1)

    def test_schedule_stops_while_composing(self):
        tid = self._meta_task()
        def compose(*args):
            self.assertEqual(self.inbound("Please do not contact me anymore"), 1)
            return "Should never leave this process"
        with patch.object(scheduler, "_compose_followup_message", side_effect=compose), \
                patch.object(whatsapp_client, "send_text_message") as sent:
            self.assertEqual(self._run_task(tid)["status"], "cancelled")
            self.assertEqual(self._run_task(tid)["status"], "cancelled")
            sent.assert_not_called()

    def test_template_committed_stop(self):
        content = ("phone,name\n" + NUMBER + ",Demo\n").encode()
        url = BASE + "/" + self.client.post(BASE + "/preview?filename=tpl.csv", content=content).json()["id"]
        started = self.client.post(url + "/start", json={"goal":"Qualify interest", "pattern": "{{name}}", "consent": True,
                                                         "template": "intro"})
        self.assertEqual(started.status_code, 202)
        original = sheets.render
        def render(*args):
            result = original(*args)
            self.assertEqual(self.inbound("STOP"), 1)
            return result
        with patch.object(whatsapp_client, "send_template_message") as sent, \
                patch.object(sheets, "render", side_effect=render):
            self.assertTrue(self.tick())
            self.assertFalse(self.tick(True))
            sent.assert_not_called()
            self.assertEqual(self.client.get(url).json()["counts"], {"cancelled": 1})

    def test_personal_schedule_visit_language_and_per_occurrence_review(self):
        from ai.gemini_provider import gemini_provider
        self.personal()
        self.inbound("Mera budget 75 lakh hai, Pune mein 2 BHK chahiye")
        self.assertEqual(len(self.sent), 1)
        tid = self._meta_task(schedule_mode="interval", interval_minutes=60, max_runs=2)
        with patch.object(gemini_provider, "is_configured", return_value=True), \
                patch.object(gemini_provider, "generate_response",
                             return_value="Your site visit is confirmed.") as generate:
            self.assertEqual(self._run_task(tid)["status"], "awaiting_review")
            generate.assert_called_once()
        proposal = self.proposals()[0]
        self.assertIn("visit", proposal["body"])
        self.assertIn("chahenge", proposal["body"])
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.decision(proposal).status_code, 200)
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(self.sent[-1][1], proposal["body"])
        with patch.object(scheduler, "open_session", self.sessions):
            results = scheduler.run_due_tasks(now_utc=utcnow()+timedelta(minutes=65))
        self.assertEqual(results[0]["status"], "awaiting_review")
        second = self.proposals()[0]
        self.assertNotEqual(second["id"], proposal["id"])
        self.assertEqual(self.decision(second, "reject").status_code, 200)
        self.assertEqual(len(self.sent), 2)

    def test_deal_voice_price_boundary_and_owner_confirmation(self):
        from connectors.whatsapp import deals
        from db.models import WhatsAppDeal
        self.personal()
        with self.sessions() as db:
            saved = deals.create_deal(db, "one", dict(customer_phone=NUMBER, title="Demo Gardens",
                asking_price=12000000, target_price=11200000, floor_price=10500000))
            deals.start_deal_negotiation(db, workspace_id="one", deal_id=saved["id"])
        self.assertEqual(len(self.sent), 1)
        for idx, (text, fragment) in enumerate([
                ("Calculate EMI on a 50 lakh loan at 8% for 20 years", "41,822"),
                ("What is the price?", "1.20 Cr"),
                ("95 lakh mein ho sakta hai kya?", "theek lagega"),
                ("क्या 109 लाख चलेगा?", "ठीक रहेगा"),
                ("I can offer 1.13 Cr", "team still needs to confirm")]):
            self.assertEqual(self.inbound(text, mid="offer-" + str(idx)), 1)
            self.assertEqual(len(self.sent), idx + 2)
            reply = self.sent[-1][1]
            self.assertIn(fragment, reply)
            self.assertNotIn("1.05", reply)
            self.assertNotIn("10500000", reply)
            self.assertNotIn("floor", reply.lower())
            if idx == 0:
                with self.sessions() as db:
                    self.assertIsNone(db.get(WhatsAppDeal, saved["id"]).current_offer)
            if idx == 1:
                self.assertNotIn("1.12", reply)
        with self.sessions() as db:
            deal = db.get(WhatsAppDeal, saved["id"])
            self.assertEqual((deal.status, deal.current_offer), ("agreed", 11300000))

    def test_owner_negation_preempts_model_and_pending_order(self):
        from agents import whatsapp_commander as commander
        self.personal()
        with patch.object(commander.gemini_provider, "is_configured", return_value=True), \
                patch.object(commander.gemini_provider, "plan_owner_command") as plan:
            for text in ["Don't send anything to +12025550101", "Please do not message them",
                         "WhatsApp par mat bhejo", "Draft only, send nothing to +12025550101"]:
                ctx = {"pending_wa_order": {"action": "SEND_WHATSAPP_MESSAGE", "customer_phone": NUMBER}}
                self.assertEqual(self._command(text, ctx).metadata["whatsapp_action"], "CANCELLED")
                self.assertNotIn("pending_wa_order", ctx)
            plan.assert_not_called()
        self.assertEqual(self.sent, [])
        self.assertEqual(self.proposals(), [])


if __name__ == "__main__":
    unittest.main()
