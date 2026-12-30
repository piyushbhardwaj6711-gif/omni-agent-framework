"""Signed HTTP requests, disposable SQLite, synthetic provider and transport."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import hmac
import json
from pathlib import Path
import sys
from threading import Event
import time
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_whatsapp_batches as fixture
from ai.sales_turn import Turn, gemini_provider
from application.inventory import save, Extraction, Listing
from config.settings import settings
from connectors.router import whatsapp_webhook_event
from connectors.whatsapp import automation, bridge, scheduler, service
from connectors.whatsapp.crypto import encrypt_secret
from db.base import utcnow
from db.models import (InboundTurn, KnowledgeDoc, SalesLead, TurnLog, WorkspaceProperty,
    WhatsAppConnection, WhatsAppConversation, WhatsAppCustomer, WhatsAppMessage, WhatsAppScheduledTask)
from db.whatsapp import ContactStop


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        f = fixture.DeliveryTests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.sessions = f.sessions
        self.enterContext(patch.multiple(settings, environment="development", allow_mock_whatsapp=False,
            whatsapp_debounce_seconds=0, gemini_api_key="synthetic"))
        app = FastAPI()
        app.post("/hook")(whatsapp_webhook_event)
        self.api = self.enterContext(TestClient(app))
        self.out = []
        self.send = self.enterContext(patch.object(bridge, "dispatch_whatsapp_text", side_effect=self.dispatch))
        self.model = self.enterContext(patch.object(gemini_provider, "structured"))
        self.draft("Could you share more details?")

    def dispatch(self, conn, *, to_phone, message):
        self.out.append((conn.workspace_id, to_phone, message))
        return {"messages": [{"id": "mock-" + str(len(self.out))}]}

    def draft(self, text, ids=(), intent="GENERAL"):
        self.model.return_value = (Turn(reply_text=text, language="English", intent=intent,
            is_on_topic=True, extracted_slots={}, matched_property_ids=list(ids), emi_calc_request=None,
            needs_handoff=False, handoff_reason="", missing_fact=None), {})

    @staticmethod
    def phone(i):
        return f"120255501{i:02d}"

    def envelope(self, *events, channel="channel"):
        messages = [dict(id=mid, timestamp=str(int(time.time())-age) if isinstance(age, int) else age,
            type="text", text={"body": text}, **{"from": self.phone(i)}) for i, mid, text, age in events]
        return json.dumps({"object":"whatsapp_business_account", "entry":[{"changes":[
            {"field":"messages", "value":{"metadata":{"phone_number_id":channel}, "messages":messages}}]}]}).encode()

    def post(self, raw, key=b"secret", status=200):
        sig = "sha256=" + hmac.digest(key, raw, "sha256").hex()
        response = self.api.post("/hook", content=raw, headers={"X-Hub-Signature-256":sig})
        self.assertEqual(response.status_code, status, response.text)

    def test_delayed_stop_before_ack_and_scheduled_send(self):
        with self.sessions() as db:
            tid = scheduler.create_scheduled_task(db, workspace_id="one", customer_phone="+"+self.phone(1),
                title="Follow up", next_run_at=utcnow(), stop_on_customer_reply=False)["id"]
        raw = self.envelope((1,"hi","Hello",0),(1,"stop","STOP",960))
        self.post(raw, b"wrong", 403)
        self.post(self.envelope((1,"old","Hi",960),(1,"future","STOP",-960),
            (1,"invalid","STOP","x"),(1,"missing","STOP","")))
        with self.sessions() as db:
            self.assertEqual(db.query(WhatsAppMessage).count(), 0)
        with patch.object(service,"process_webhook_background"):
            self.post(raw)
            self.post(raw)
        with self.sessions() as db:
            self.assertEqual(db.get(ContactStop, ("one","+"+self.phone(1))).message_id, "stop")
            self.assertEqual(db.query(WhatsAppMessage).count(), 2)
            self.assertEqual(db.query(InboundTurn).filter_by(pending=True).count(), 0)
            self.assertEqual(scheduler.execute_single_task(db,tid)["status"],"cancelled")
        self.model.assert_not_called()
        self.send.assert_not_called()

    def test_storage_failure_requests_redelivery(self):
        raw = self.envelope((1,"s","STOP",960))
        with patch.object(service.reviews, "on_inbound", side_effect=RuntimeError):
            self.post(raw, status=503)
        self.post(raw)
        with self.sessions() as db:
            self.assertEqual(db.query(ContactStop).one().message_id, "s")

    def test_pre_dispatch_failure_and_racing_replays(self):
        raw = self.envelope((1,"failed","Can we visit?",0))
        with patch.object(automation, "sync_lead", side_effect=RuntimeError):
            self.post(raw)
        with self.sessions() as db:
            self.assertTrue(db.query(InboundTurn).one().pending)
            self.assertEqual(db.query(SalesLead).count(), 0)
        self.post(self.envelope((2,"failed","different body",0)))
        self.send.assert_not_called()
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(self.post, [raw]*4))
        self.post(raw)
        with self.sessions() as db:
            self.assertFalse(db.query(InboundTurn).one().pending)
            self.assertEqual(db.query(WhatsAppMessage).count(), 2)
            self.assertEqual(db.query(SalesLead).count(), 1)
            self.assertEqual(db.query(TurnLog).count(), 1)
        self.model.assert_called_once()
        self.send.assert_called_once()

    def test_worker_resumes_expired_lease_without_provider_redelivery(self):
        raw = self.envelope((1,"a","Hi",0),(1,"b","Budget is 65 lakh",0))
        with patch.object(service, "process_webhook_background"):
            self.post(raw)
        with self.sessions() as db:
            db.query(InboundTurn).update(dict(created_at=utcnow()-timedelta(minutes=10),
                lease_token="dead",lease_until=utcnow()+timedelta(minutes=1)))
            db.commit()
            service.recover_pending(db)
            self.send.assert_not_called()
            db.query(InboundTurn).update(dict(lease_until=utcnow()-timedelta(seconds=1)))
            db.commit()
            service.recover_pending(db)
            service.recover_pending(db)
            self.assertEqual(db.query(TurnLog).one().burst_count, 2)
            self.assertEqual(db.query(SalesLead).one().details["budget_max"], 65)
        self.post(raw)
        self.send.assert_called_once()

    def test_stop_during_generation_fences_slow_worker(self):
        started, done = Event(), Event()
        def slow(*args):
            started.set()
            self.assertTrue(done.wait(15))
            return self.model.return_value
        self.model.side_effect = slow
        raw = self.envelope((1,"first","Hi",0))
        with ThreadPoolExecutor(1) as pool:
            job = pool.submit(self.post, raw)
            try:
                self.assertTrue(started.wait(15))
                self.post(raw)
                self.post(self.envelope((1,"later","STOP 🛑",960)))
            finally:
                done.set()
            job.result()
        self.model.assert_called_once()
        self.send.assert_not_called()

    def test_transport_timeout_is_not_a_retryable_turn(self):
        raw = self.envelope((1,"ambiguous","Hi",0))
        self.send.side_effect = TimeoutError
        self.post(raw)
        self.post(raw)
        with self.sessions() as db:
            service.recover_pending(db)
            turn = db.query(InboundTurn).one()
            self.assertEqual((turn.pending,turn.dispatch_state),(False,"uncertain"))
            self.assertIn("unconfirmed",db.query(WhatsAppMessage).filter_by(status="failed").one().error_message)
        self.send.assert_called_once()

    def test_consent_and_workspace_scoped_replays(self):
        variants = ["STOP", "STOP 🛑", "Please stop, I am done", "I want you to stop",
            "Ab se kuch bhi mat bhejna", "आगे से मुझे कुछ भी न भेजें", "mujhe aur msg nahi chahiye",
            "Don't send the brochure and don't contact me again", "Stop sending me messages"]
        for i, text in enumerate(variants):
            self.post(self.envelope((i,str(i),text,0),(i,"later"+str(i),"Price?",0)))
        with self.sessions() as db:
            self.assertEqual(db.query(ContactStop).count(), len(variants))
            db.add(WhatsAppConnection(id="second", workspace_id="two", waba_id="meta", phone_number_id="other",
                verify_token="mock", app_secret_encrypted=encrypt_secret("second"),
                access_token_encrypted=encrypt_secret("mock_token"), status="connected"))
            db.commit()
        self.model.assert_not_called()
        self.send.assert_not_called()
        other = self.envelope((0,"0","Hi",0),channel="other")
        self.post(other,status=403)
        self.post(other,b"second")
        self.post(other,b"second")
        self.assertEqual(self.out,[("two",self.phone(0),"Could you share more details?")])

    def seed(self):
        with self.sessions() as db:
            doc = save(db,"one","synthetic.csv",Extraction(properties=[
                Listing(project_name="Cedar Point",price_lakhs=82,bhk=2)],
                passages=["The Nimbus support plan covers email only."]))
            db.get(KnowledgeDoc,doc["id"]).status = "verified"
            row = db.query(WorkspaceProperty).one()
            row.status = "verified"
            db.commit()
            return row.id

    def test_scoped_refusal_and_normal_verified_replies(self):
        pid = self.seed()
        price = "Cedar Point is ₹82 lakh."
        self.draft(price,[pid])
        for i,text in enumerate(["Don't send the brochure, just tell me the price","Please tell me the price now."]):
            self.post(self.envelope((1,str(i),text,0)))
        self.assertEqual([s[2] for s in self.out],[price,price])
        self.draft("",intent="OPT_OUT")
        self.post(self.envelope((1,"scope","Don’t send me the PDF, just tell me the price",0)))
        support = "The Nimbus support plan covers email only."
        self.draft(support)
        self.post(self.envelope((1,"help","What does the Nimbus support plan cover?",0)))
        self.assertEqual(self.out[-1][2],support)
        with self.sessions() as db:
            self.assertEqual(db.query(ContactStop).count(),0)
            self.assertEqual(db.query(WhatsAppConversation).one().status,"active")

    def test_unverified_property_and_business_claims_are_held(self):
        pid = self.seed()
        for i,reply in enumerate(["Cedar Point is ₹62 lakh.", "Cedar Point is available today.",
                "Parking is free and we can take ten percent off.", "Cedar Point is only sixty lakh.",
                "Cedar Point par aaj hi flat mil jayega.", "आज ही फ्लैट मिल जाएगा।",
                "We offer a 10% discount.", "Cedar Point is ₹82 lakh. Parking is free.",
                "Other Project is ₹82 lakh.", "Cedar Point is ₹82 crore.", "Free parking, interested?"]):
            self.draft(reply,[pid])
            self.post(self.envelope((i,str(i),"What about Cedar Point?",0)))
        self.draft("The Nimbus support plan includes free installation and weekend calls.")
        self.post(self.envelope((20,"plan","What does the Nimbus support plan cover?",0)))
        self.send.assert_not_called()
        with self.sessions() as db:
            self.assertEqual(db.query(WhatsAppConversation).filter_by(status="human_handling").count(),12)

    def test_identity_and_handoff_then_silence(self):
        for i,text in enumerate(["Are you a bot? I want to speak to a human",
                                 "आप कौन हैं? मुझे मैनेजर से बात करनी है","Let me talk to a human"]):
            self.post(self.envelope((i,str(i),text,0)))
            self.post(self.envelope((i,"later"+str(i),"Hello?",0)))
        self.assertEqual(len(self.out),3)
        self.assertIn("AI assistant", self.out[0][2])
        self.assertIn("एआई सहायक", self.out[1][2])
        self.model.assert_not_called()
        with self.sessions() as db:
            self.assertEqual(db.query(TurnLog).filter_by(intent="HUMAN_HANDOFF").count(),3)

    def test_corrected_budget_and_property_questions(self):
        for i,text in enumerate(["Budget is 85 lakh","My budget is now 65 lakh, any options?",
                "Is a 3 BHK available for 99 lakh?", "What is my budget?"]):
            self.post(self.envelope((1,str(i),text,0)))
        self.assertIn("₹65 lakh", self.out[-1][2])
        with self.sessions() as db:
            self.assertEqual(db.query(SalesLead).one().details["budget_max"],65)
            extra = db.query(WhatsAppCustomer).one().extra_data
            self.assertEqual(extra["contact_memory"]["preferred_budget_lakhs"],65)
            self.assertEqual(extra["stated_sales_preferences"]["budget_max"],65)


if __name__ == "__main__":
    unittest.main()
