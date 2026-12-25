"""Web chat must verify WhatsApp activity instead of relying on generated text."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import agents.sales_agent  # Match the application startup registration.
from ai.gemini_provider import gemini_provider
from application.conversation_service import ConversationService
from config.settings import settings
from connectors.dependencies import ConnectorActor
from connectors.whatsapp import bridge, reviews
from db import base
from db.models import WhatsAppConnection, WhatsAppMessage, Workspace


class ChatEvidenceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        engine = create_engine("sqlite:///" + Path(temp.name, "test.db").as_posix())
        self.addCleanup(engine.dispose)
        base.Base.metadata.create_all(engine)
        self.sessions = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
        self.sent = []
        def send(workspace, *, to_phone, message):
            self.sent.append((workspace, to_phone, message))
            return {"messages": [{"id": f"mock-{len(self.sent)}"}]}
        for override in (
            patch.object(base, "_engine", engine), patch.object(base, "_session_factory", self.sessions),
            patch.object(settings, "gemini_api_key", ""), patch.object(bridge, "send_text_message", side_effect=send),
        ):
            override.start()
            self.addCleanup(override.stop)
        with self.sessions() as db:
            for wid in ("one", "two"):
                db.add(Workspace(id=wid, slug=wid, name=wid))
                db.commit()
                db.add(WhatsAppConnection(id=wid, workspace_id=wid, phone_number_id="mock-" + wid,
                    display_phone_number="12025550199", waba_id="wa_web_bridge", status="connected",
                    access_token_encrypted="mock", verify_token="mock"))
                db.commit()
        self.chat = ConversationService()
        self.cid = self.chat.start_conversation("one").id

    def turn(self, text, *, chat=None, cid=None):
        return (chat or self.chat).process_message(cid or self.cid, text, tenant_id="one")["agent_response"]

    def test_screenshot_no_send(self):
        with patch.object(gemini_provider, "is_configured", return_value=True), \
                patch.object(gemini_provider, "plan_owner_command", return_value={"action": "NONE"}), \
                patch.object(gemini_provider, "extract_intent", return_value={"intent_type": "GENERAL"}), \
                patch.object(gemini_provider, "generate_response", return_value="Haan ji, message bhej diya hai!"):
            first = self.turn("send the msg???")
        second = self.turn("in which number did you send the msg???")
        self.assertEqual(self.sent, [])
        self.assertNotIn("bhej diya", first["message"])
        for answer in (first, second):
            self.assertEqual(answer["metadata"].get("send_status"), "unverified", answer)
            self.assertNotIn("Pune", answer["message"])

    def test_screenshot_actual_send_and_restart(self):
        first = self.turn("Message +12025550101 on WhatsApp saying Hello")
        self.assertEqual(self.sent, [("one", "12025550101", "Hello")])
        self.assertEqual(first["metadata"]["message_id"], "mock-1")
        for query in ["send the msg???", "in which number did you send the msg???", "Kis number pe bheja tha?"]:
            answer = self.turn(query, chat=ConversationService())
            self.assertIn("+12025550101", answer["message"])
            self.assertEqual(answer["metadata"]["send_status"], "sent")
        self.assertEqual(len(self.sent), 1)

    def test_incomplete_order_is_not_a_send(self):
        self.turn("Message +12025550101 on WhatsApp")
        self.assertEqual(self.sent, [])
        answer = self.turn("send the msg???", chat=ConversationService())
        self.assertIn("+12025550101", answer["message"])
        self.assertEqual(answer["metadata"]["send_status"], "draft")
        self.turn("Tell me about Pune")
        self.assertEqual(self.sent, [])
        self.turn("saying Hello", chat=ConversationService())
        self.assertEqual(self.sent, [("one", "12025550101", "Hello")])
        answer = self.turn("What was that number?")
        self.assertIn("+12025550101", answer["message"])

    def test_invented_number_and_body_never_dispatched(self):
        with patch.object(gemini_provider, "is_configured", return_value=True), \
                patch.object(gemini_provider, "plan_owner_command", return_value={
                    "action": "SEND_WHATSAPP_MESSAGE", "customer_phone": "+12025550188",
                    "message_to_send": "fabricated"}):
            self.turn("Send a WhatsApp message saying Hello")
            self.assertEqual(self.sent, [])
            self.turn("What is the weather like?")
            self.assertEqual(self.sent, [])
            self.turn("+12025550103")
        self.assertEqual(self.sent, [("one", "12025550103", "Hello")])

    def test_failed_attempt_does_not_reuse_previous_success(self):
        self.turn("Message +12025550101 on WhatsApp saying Hello")
        with patch.object(bridge, "send_text_message", side_effect=TimeoutError("mock timeout")) as transport:
            failure = self.turn("Message +12025550102 on WhatsApp saying Welcome")
            self.assertEqual(failure["metadata"]["whatsapp_action"], "ERROR")
            answer = self.turn("Did you send the message?")
            self.assertEqual(transport.call_count, 1)
        self.assertEqual(answer["metadata"]["send_status"], "unverified")
        self.assertNotIn("12025550101", answer["message"])

    def test_preference_correction_outlives_recent_window(self):
        self.turn("Looking for a 2 BHK in Baner under 85 lakh")
        self.turn("Actually my budget is now 72 lakh")
        for _ in range(7):
            self.turn("Any reply?", chat=ConversationService())
        answer = self.turn("What was my budget?", chat=ConversationService())
        for detail in ("72 lakh", "2 BHK", "Baner"):
            self.assertIn(detail, answer["message"])
        self.assertNotIn("85 lakh", answer["message"])
        self.assertEqual(self.sent, [])

    def test_no_simulated_visit_or_fake_contact_in_regular_workspace(self):
        match = self.turn("Show me 3 BHK in Baner within 90 lakh")
        self.assertIn("sample", match["message"].lower())
        self.assertNotIn("verified", match["message"].lower())
        self.assertFalse(match["lead_update"].get("phone"))
        visit = self.turn("Book a site visit for Saturday")
        self.assertNotIn("booked_site_visit", visit["actions_taken"])
        self.assertIn("not booked", visit["message"].lower())
        self.assertNotIn("11:30", visit["message"])
        self.assertEqual(self.sent, [])

    def test_model_claim_without_action_and_human_identity(self):
        with patch.object(gemini_provider, "is_configured", return_value=True), \
                patch.object(gemini_provider, "extract_intent", return_value={"intent_type": "GENERAL"}), \
                patch.object(gemini_provider, "generate_response", return_value="Done! I sent it.") as model:
            a = self.turn("How is that going?")
            self.assertEqual(model.call_count, 1)
            self.assertEqual(a["metadata"]["send_status"], "unverified")
            model.return_value = "I'm a real human"
            a = self.turn("Are you human?")
            self.assertIn("AI", a["message"])
            self.assertNotIn("real human", a["message"])
        self.assertEqual(self.sent, [])

    def test_read_actual_reply_after_restart(self):
        result = self.turn("Message +12025550101 on WhatsApp saying Hello")
        with self.sessions() as db:
            msg = db.get(WhatsAppMessage, result["metadata"]["message_id"])
            db.add(WhatsAppMessage(id="incoming", workspace_id="one", connection_id=msg.connection_id,
                conversation_id=msg.conversation_id, direction="inbound", from_phone=msg.to_phone,
                to_phone=msg.from_phone, body="Saturday after 4 please", status="received"))
            db.commit()
        answer = self.turn("What did they say?", chat=ConversationService())
        self.assertTrue(answer["metadata"]["replied"])
        self.assertIn("Saturday after 4 please", answer["message"])
        self.assertEqual(len(self.sent), 1)

    def test_drafting_and_mentioning_numbers_are_not_send_authority(self):
        with patch.object(gemini_provider, "is_configured", return_value=True), \
                patch.object(gemini_provider, "plan_owner_command", return_value={
                    "action": "CUSTOM_TASK", "customer_phone": "+12025550101",
                    "task_goal": "send a greeting"}):
            for text in ["Please draft a WhatsApp message to +12025550101 saying Hello",
                         "Send WhatsApp to +12025550101 saying Hello, but do not actually do it",
                         "If I approve later, send WhatsApp to +12025550101 saying Hello",
                         "Can you check this number +12025550101 on WhatsApp?",
                         "My new number is +12025550101"]:
                result = self.turn(text)
                self.assertNotIn("message_id", result["metadata"])
                self.assertEqual(self.sent, [])
        self.turn("Send a WhatsApp message saying Hello")
        self.turn("My account number is +12025550102")
        self.assertEqual(self.sent, [])
        self.turn("+12025550103")
        self.assertEqual(self.sent, [("one", "12025550103", "Hello")])
        self.assertIn("+12025550103", self.turn("Did it go through?")["message"])
        self.assertEqual(len(self.sent), 1)

    def test_stale_worker_and_chat_isolation(self):
        other = ConversationService()
        other.get_conversation(self.cid, "one")
        self.turn("Message +12025550101 on WhatsApp saying Hello")
        cid2 = self.chat.start_conversation("one").id
        answer = self.turn("Which number did you send it to?", cid=cid2)
        self.assertNotIn("12025550101", answer["message"])
        self.assertEqual(answer["metadata"]["send_status"], "unverified")
        self.turn("Message +12025550102 on WhatsApp saying Welcome", cid=cid2)
        answer = self.turn("Which number did you send it to?", chat=other)
        self.assertIn("12025550101", answer["message"])
        self.assertNotIn("12025550102", answer["message"])
        self.assertEqual(len(self.sent), 2)

    def test_review_not_sent_then_decision(self):
        self.turn("Message +12025550101 on WhatsApp saying First")
        proposal = self.turn("Message +12025550101 on WhatsApp saying Second")
        pending = self.turn("Did you send it?")
        self.assertEqual(pending["metadata"]["send_status"], "pending")
        self.assertEqual(len(self.sent), 1)
        with self.sessions() as db:
            reviews.reject(proposal["metadata"]["review_id"], ConnectorActor("one", "op", "owner"), db)
        rejected = self.turn("Did you send the msg?", chat=ConversationService())
        self.assertEqual(rejected["metadata"]["send_status"], "rejected")
        self.assertEqual(len(self.sent), 1)
        proposal = self.turn("Message +12025550101 on WhatsApp saying Third")
        with self.sessions() as db:
            reviews.approve(proposal["metadata"]["review_id"],
                reviews.Confirmation(confirm=True, phone="+12025550101", body="Third"),
                ConnectorActor("one", "op", "owner"), db)
        answer = self.turn("What did you send?", chat=ConversationService())
        self.assertIn("Third", answer["message"])
        self.assertEqual(answer["metadata"]["message_id"], "mock-2")
        self.assertEqual(len(self.sent), 2)

    def test_updated_receipt_is_read_only_and_scope_checked(self):
        self.turn("Message +12025550101 on WhatsApp saying Hello")
        with self.sessions() as db:
            db.get(WhatsAppMessage, "mock-1").status = "delivered"
            db.commit()
        self.assertEqual(self.turn("Was it delivered?")["metadata"]["send_status"], "delivered")
        with self.sessions() as db:
            msg = db.get(WhatsAppMessage, "mock-1")
            msg.workspace_id, msg.to_phone = "two", "12025550177"
            db.commit()
        answer = self.turn("What number was it sent to?")
        self.assertEqual(answer["metadata"]["send_status"], "unverified")
        self.assertNotIn("12025550177", answer["message"])
        self.assertEqual(len(self.sent), 1)


if __name__ == "__main__":
    unittest.main()
