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
            patch.object(bridge, "get_session_status", return_value={"status":"connected"}),
            patch.object(bridge, "list_contacts", return_value=[]),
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
        return (chat or self.chat).process_message(cid or self.cid, text, tenant_id="one", actor_role="owner")["agent_response"]

    def test_bare_reply_cannot_dispatch_pending(self):
        self.turn("Message +12025550101 on WhatsApp")
        self.turn("What about tomorrow?")
        self.assertEqual(self.sent, [])

    def test_deal_update_must_match_recipient_and_owner_values(self):
        deal = dict(id="D", customer_phone="12025550101", customer_name="Alex",
                    title="Example", asking_price=11000000, target_price=9000000,
                    floor_price=8000000, status="negotiating", currency="INR")
        with patch("connectors.whatsapp.deals.list_deals", return_value=[deal]), \
                patch("connectors.whatsapp.deals.update_deal", return_value=deal) as update:
            self.turn("Update deal for +12025550102 target 90 lakh")
            update.assert_not_called()
            with patch.object(gemini_provider, "is_configured", return_value=True), \
                    patch.object(gemini_provider, "plan_owner_command", return_value={
                        "action":"UPDATE_DEAL", "target_price":1, "floor_price":1}):
                self.turn("Update deal for +12025550101 target 90 lakh")
            update.assert_called_once()
            self.assertEqual(update.call_args.args[-1], {"target_price":9000000})
            self.assertEqual(self.sent, [])

    def test_lead_and_transcript_roll_back_together(self):
        from sqlalchemy import event
        from application.lead_service import LeadService
        from db.models import ChatSession

        def fail_commit(session):
            if not session.in_nested_transaction() and any(
                    isinstance(row, ChatSession) for row in session.dirty):
                session.flush()
                raise RuntimeError("synthetic interrupted save")

        def interrupted():
            event.listen(self.sessions, "before_commit", fail_commit)
            try:
                with self.assertLogs("application.conversation_service", level="ERROR"):
                    with self.assertRaisesRegex(RuntimeError, "synthetic interrupted save"):
                        self.turn("My budget is 410 lakh")
            finally:
                event.remove(self.sessions, "before_commit", fail_commit)

        interrupted()
        self.assertEqual(LeadService().list_leads("one"), [])
        with self.sessions() as db:
            self.assertEqual(db.get(ChatSession, self.cid).message_count, 1)
        self.turn("My budget is 210 lakh")
        interrupted()
        saved, = LeadService().list_leads("one")
        self.assertEqual(saved.budget_max, 210)
        with self.sessions() as db:
            row = db.get(ChatSession, self.cid)
            self.assertEqual(row.message_count, 3)
            self.assertEqual(row.context_json["customer_profile"]["budget_max"], 210)
        self.turn("Actually my budget is now 410 lakh", chat=ConversationService())
        saved, = LeadService().list_leads("one")
        self.assertEqual(saved.budget_max, 410)
        self.assertIn("410 lakh", self.turn("What was my budget?", chat=ConversationService())["message"])

    def test_persistent_lead_without_invented_facts(self):
        from application.lead_service import LeadService
        first = self.turn("Show me a 2 BHK")
        lead = first["lead_update"]
        self.assertIsNone(lead.get("budget_max"))
        self.assertFalse(lead.get("preferred_locations"))
        self.assertIsNone(lead.get("financing_needed"))
        self.assertIsNone(lead.get("conversion_probability"))
        self.assertEqual(lead["status"], "NEW")
        self.assertIn("budget", first["message"].lower())
        self.assertEqual(len(LeadService().list_leads("one")), 1)
        self.assertIn("created_lead", first["actions_taken"])
        correction = self.turn("Baner, maximum 80 lakh", chat=ConversationService())
        self.assertFalse(any("lead" in action for action in correction["actions_taken"]))
        saved, = LeadService().list_leads("one")
        self.assertEqual((saved.budget_max, saved.preferred_locations, saved.bhk_preference), (80, ["Baner"], 2))
        self.assertIsNone(saved.budget_min)
        self.assertEqual(saved.status.value, "QUALIFIED")
        self.assertEqual(LeadService().list_leads("two"), [])
        self.assertIsNone(LeadService().update_lead(saved.id, {"budget_max":1}, tenant_id="two"))
        self.assertEqual(LeadService().get_lead(saved.id, tenant_id="one").budget_max, 80)
        self.assertEqual(self.sent, [])

    def test_customer_text_cannot_verify_a_fee_or_registration(self):
        from ai.grounding import validate_ai_reply
        self.assertFalse(validate_ai_reply("This project is RERA approved.",
            verified_context="Customer says maharera_verified", tool_output={"maharera_verified":False})[0])

    def test_reviewed_answers_are_scoped_expiring_and_retractable(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from api.routes import knowledge
        from api.middleware import get_tenant_context
        from core.types import TenantContext
        app = FastAPI()
        app.include_router(knowledge.router)
        ctx = TenantContext(tenant_id="one", user_id="reviewer", roles=["viewer"])
        app.dependency_overrides[get_tenant_context] = lambda: ctx
        endpoint = "/knowledge/answers"
        payload = {"question":"What are your office hours?", "answer":"Our office opens at 9 AM on weekdays.",
                   "source":"Synthetic office policy", "expires_at":"2099-01-01T00:00:00Z", "approved_for_customers":True}
        with TestClient(app) as client, patch.object(settings, "auth_required", True):
            self.assertEqual(client.put(endpoint, json=payload).status_code, 403)
            ctx.roles[:] = ["owner"]
            for bad in ({"approved_for_customers":False}, {"expires_at":"2000-01-01T00:00:00Z"},
                        {"answer":"I sent your message."}):
                self.assertEqual(client.put(endpoint, json={**payload, **bad}).status_code, 422)
            self.assertEqual(client.put(endpoint, json=payload).status_code, 200)
            self.assertEqual(client.get(endpoint).json()[0]["answer"], payload["answer"])
            q = payload["question"]
            with patch.object(gemini_provider, "is_configured", return_value=True), \
                    patch.object(gemini_provider, "generate_response", return_value="Open all day") as model:
                self.assertEqual(self.turn(q, chat=ConversationService())["message"], payload["answer"])
                unknown = self.turn("What are the Sunday office hours?")
                self.assertNotIn("9 AM", unknown["message"])
                model.assert_not_called()
            from application.knowledge import lookup
            self.assertIsNone(lookup("two", q, {}))
            self.assertEqual(client.delete(endpoint, params={"question":q}).status_code, 200)
            self.assertTrue(self.turn(q)["metadata"]["knowledge"]["expired"])
            self.assertEqual(self.sent, [])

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
        self.assertNotIn("sample", match["message"].lower())
        self.assertIn("no matches",match["message"].lower())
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
