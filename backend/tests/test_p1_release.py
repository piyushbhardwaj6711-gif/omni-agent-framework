"""Offline customer-facing evidence and state contracts."""
from datetime import timedelta
from unittest.mock import patch
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).parent))
import test_p0_recovery as p0
from db.base import utcnow
from db.models import (WhatsAppCustomer, WhatsAppConversation, WhatsAppConnection,
                       KnowledgeDoc, WorkspaceProperty, SalesLead)


class Grounding(p0.Synthetic):
    def test_declaration_vs_exploration(self):
        for phrase in ["My budget is 85 lakh", "Which homes fit my revised budget of 65 lakh?",
                       "What if my budget is 95 lakh?", "If I stretch to 99 lakh, any options?",
                       "Is my budget 89 lakh?", "Is that flat available for 77 lakh?"]:
            self.incoming(phrase)
        self.incoming("What is my budget?")
        self.assertIn("₹65 lakh", self.f.out[-1][2])
        with self.f.sessions() as db:
            self.assertEqual(db.query(SalesLead).one().details["budget_max"],65)
            self.assertEqual(db.query(WhatsAppCustomer).one().extra_data["contact_memory"]["preferred_budget_lakhs"],65)

    def test_fresh_price_then_expired_and_conflicting(self):
        pid = self.f.seed()
        self.f.draft("Cedar Point is ₹82 lakh.",[pid])
        self.incoming("3BHK is too expensive, what is the 2BHK rate?")
        self.assertEqual(self.f.out[0][2],"Cedar Point is ₹82 lakh.")
        with self.f.sessions() as db:
            row=db.get(WorkspaceProperty,pid)
            row.verified_at=utcnow()-timedelta(days=31)
            db.commit()
        self.incoming("Cedar Point price?",2)
        with self.f.sessions() as db:
            row=db.get(WorkspaceProperty,pid)
            row.verified_at=utcnow()
            db.add(WorkspaceProperty(id="conflict",workspace_id="one",doc_id=row.doc_id,
                project_name="Cedar Point",price_lakhs=61,bhk=2,status="verified",verified_at=utcnow()))
            db.commit()
        self.incoming("Cedar Point price?",3)
        self.assertEqual(len(self.f.out),1)
        with self.f.sessions() as db:
            self.assertEqual(db.query(WhatsAppConversation).filter_by(status="human_handling").count(),2)

    def test_stale_brochure(self):
        self.f.seed()
        with self.f.sessions() as db:
            db.query(KnowledgeDoc).one().verified_at=utcnow()-timedelta(days=40)
            db.commit()
        self.f.draft("The Nimbus support plan covers email only.")
        self.incoming("What does Nimbus support cover?")
        self.f.send.assert_not_called()

    def test_revoked_while_generating(self):
        pid=self.f.seed()
        self.f.draft("Cedar Point is ₹82 lakh.",[pid])
        def revoke(*a,**kw):
            with self.f.sessions() as db:
                db.get(WorkspaceProperty,pid).status="draft_extracted"
                db.commit()
            return self.f.model.return_value
        self.f.model.side_effect=revoke
        self.incoming("What is the Cedar Point price?")
        self.f.send.assert_not_called()


from connectors.whatsapp import service, bridge
from connectors.whatsapp.schemas import WhatsAppEmbeddedSignupStartRequest, WhatsAppEmbeddedSignupCompleteRequest
from config.settings import settings
from db.models import WhatsAppSetup
from connectors.whatsapp.client import WhatsAppApiError


class Setup(p0.Synthetic):
    def start(self):
        return service.start_embedded_signup(WhatsAppEmbeddedSignupStartRequest(
            country_code="+1",phone_number="2025550101"),workspace_id="two",user_id="operator").state_nonce

    def test_interruption_supersession_failure_recovery(self):
        self.enterContext(patch.multiple(settings,environment="test",whatsapp_app_secret="synthetic",
            whatsapp_meta_app_id="synthetic",whatsapp_embedded_signup_config_id="synthetic"))
        exchange=self.enterContext(patch.object(service.whatsapp_client,"exchange_embedded_signup_code",
            side_effect=WhatsAppApiError("mock rejection",400)))
        self.enterContext(patch.object(service.whatsapp_client,"subscribe_app_to_waba"))
        self.enterContext(patch.object(service.whatsapp_client,"verify_credentials",return_value={}))
        def check(state):
            with self.f.sessions() as db:
                result=service.get_status(db,"two","")
                self.assertEqual(result.setup_state,state)
                self.assertEqual(result.integration_mode,"synthetic")
                self.assertFalse(result.live_connected)
        def finish(nonce):
            with self.f.sessions() as db:
                return service.complete_embedded_signup(db,"two",WhatsAppEmbeddedSignupCompleteRequest(
                    state_nonce=nonce,waba_id="w2",phone_number_id="second",code="test_code_2"),"operator")
        check("not_started")
        first=self.start()
        self.f.sessions.kw["bind"].dispose()
        check("in_progress")
        with self.f.sessions() as db:
            db.get(WhatsAppSetup,"two").expires_at=utcnow()-timedelta(seconds=1)
            db.commit()
        check("incomplete")
        second=self.start()
        with self.assertRaises(service.WhatsAppConnectorError):
            finish(first)
        exchange.assert_not_called()
        with self.assertRaises(service.WhatsAppConnectorError):
            finish(second)
        check("failed")
        exchange.side_effect=None
        exchange.return_value={"access_token":"synthetic"}
        finish(self.start())
        check("connected")
        with self.f.sessions() as db, patch.object(service.whatsapp_client,"unsubscribe_app_from_waba"):
            service.disconnect_whatsapp(db,"two")
        check("disconnected")

    def test_expired_token_blocks_repeat(self):
        with self.f.sessions() as db, patch.object(bridge,"dispatch_whatsapp_text",
                side_effect=WhatsAppApiError("expired",190)) as transport:
            for _ in range(2):
                with self.assertRaises(service.WhatsAppConnectorError):
                    service.send_test_message(db,"one","+12025550101","Hello")
            transport.assert_called_once()
            self.assertEqual(service.get_status(db,"one","").setup_state,"expired_auth")

    def test_simulated_mode_refuses_real_transport_even_with_non_fixture_token(self):
        from connectors.whatsapp import client
        with patch.multiple(settings,environment="development",allow_mock_whatsapp=True), \
             patch.object(client,"urlopen") as graph, patch("httpx.post") as upload, \
             patch.object(bridge.httpx,"Client") as bridge_http:
            for method in ("GET", "POST"):
                with self.assertRaisesRegex(WhatsAppApiError,"synthetic"):
                    service.whatsapp_client._execute_with_retry(client.GRAPH_API_BASE+"/example/messages",method)
            for token in ("mock_token","not-a-fixture"):
                with self.assertRaisesRegex(WhatsAppApiError,"synthetic"):
                    service.whatsapp_client.send_document(phone_number_id="123",access_token=token,
                    to_phone=self.f.phone(1),pdf=b"%PDF-synthetic",filename="qa.pdf")
            with self.assertRaisesRegex(bridge.WhatsAppBridgeError,"synthetic"):
                bridge._request("POST","/sessions/example/send")
            for transport in (graph,upload,bridge_http):
                transport.assert_not_called()

    def test_personal_production_block(self):
        from connectors.whatsapp.schemas import WhatsAppBridgeStartRequest
        from connectors.whatsapp.restrictions import workspace_block
        with patch.object(settings,"environment","production"), self.f.sessions() as db, patch.object(bridge,"start_session") as start:
            with self.assertRaisesRegex(service.WhatsAppConnectorError,"demo-only"):
                service.start_bridge_connection(db,"one",WhatsAppBridgeStartRequest(mode="qr"))
            start.assert_not_called()
            conn=db.get(WhatsAppConnection,"conn")
            conn.waba_id="wa_web_bridge"
            db.commit()
            self.assertIn("demo_only",workspace_block(db,"one",conn,manual=True))
            self.assertFalse(service.get_status(db,"one","").connected)


class Insights(p0.Synthetic):
    def setUp(self):
        super().setUp()
        from core.types import TenantContext
        self.ctx = TenantContext("one", roles=["owner"])

    def test_dated_facts_and_cached_report_after_stop(self):
        from api.routes.leads import list_leads, get_lead
        from api.routes.dashboard import get_dashboard
        from connectors.whatsapp.reports import get_customer_report
        self.incoming("My budget is 85 lakh")
        lead, = list_leads(self.ctx)
        self.assertEqual(lead["summary"]["confirmed"]["Budget (lakh)"], 85)
        with self.f.sessions() as db:
            customer = db.query(WhatsAppCustomer).one()
            cid = customer.id
            customer.extra_data = {**customer.extra_data, "sales_preference_dates":{
                "budget_max":(utcnow()-timedelta(days=35)).isoformat()+"Z"}}
            db.commit()
        self.incoming("Hi again")
        info = list_leads(self.ctx)[0]["summary"]
        self.assertIn("Budget (lakh)", info["stale"])
        self.assertNotIn("Budget (lakh)", info["confirmed"])
        with self.f.sessions() as db:
            record = db.query(SalesLead).one()
            record.details = {**record.details, "budget_max": 125}
            db.commit()
        self.assertIn("Budget (lakh)", list_leads(self.ctx)[0]["summary"]["conflicts"])
        self.incoming("STOP")
        with self.f.sessions() as db:
            customer = db.get(WhatsAppCustomer,cid)
            customer.extra_data = {**customer.extra_data, "report":{"summary":"cached","owner_suggestion":"Call now"}}
            customer.unknown_delivery_id="hold"
            db.get(WhatsAppConnection,"conn").automation_paused=True
            db.commit()
            report = get_customer_report(db, "one", cid)
            self.assertIn("Do not contact", report["owner_suggestion"])
        detail = get_lead(lead["id"], self.ctx)
        self.assertEqual(detail["next_actions"], [])
        self.assertTrue({"Opted out","Automation paused","UNKNOWN delivery"}.issubset(detail["lead"]["summary"]["restrictions"]))
        self.assertEqual(get_dashboard(self.ctx)["next_actions"], [])

    def test_overdue_and_unanswered_in_denominator(self):
        from api.routes.dashboard import get_dashboard
        from db.models import WhatsAppMessage
        for i in range(1,6):
            self.incoming("Hello", i)
        now = utcnow()
        with self.f.sessions() as db:
            for i, hours in enumerate([3, 48, 2, 50, 750], 1):
                contact = db.query(WhatsAppCustomer).filter_by(phone=self.f.phone(i)).one()
                chat = db.query(WhatsAppConversation).filter_by(customer_id=contact.id).one()
                pair = db.query(WhatsAppMessage).filter_by(conversation_id=chat.id).all()
                self.assertEqual(len(pair), 2)
                for msg in pair:
                    msg.created_at = now-timedelta(hours=hours)
                    if msg.direction=="outbound":
                        msg.created_at += timedelta(hours=25 if i==4 else 1)
                        if i in [2,3]:
                            msg.status = "failed" if i==2 else "unknown"
            db.commit()
        with patch("api.routes.dashboard.utcnow", return_value=now):
            report = get_dashboard(self.ctx)
        self.assertEqual(report["response_performance"], dict(days=30, target_hours=24, total=4,
            answered=2, unanswered=2, overdue=1, within_target=1, within_target_pct=25))
        self.assertEqual(report["avg_first_response_ms"], 19*3600000)

    def test_operator_holds_are_server_facts(self):
        from connectors.whatsapp import inbox, service
        from db.models import Workspace
        self.incoming("Please stop calling me",1)
        self.incoming("STOP",2)
        with self.f.sessions() as db:
            db.query(WhatsAppCustomer).filter_by(phone=self.f.phone(1)).one().unknown_delivery_id="qa"
            db.get(Workspace,"one").ai_kill_switch=True
            db.get(WhatsAppConnection,"conn").automation_paused=True
            db.commit()
            result = service.get_status(db,"one","")
            self.assertTrue(result.automation_paused and result.emergency_stop)
            by_phone = {c["customer_phone"]:c for c in inbox.list_conversations(db,"one")["conversations"]}
            self.assertIs(by_phone[self.f.phone(1)]["opted_out"],False)
            self.assertIs(by_phone[self.f.phone(1)]["unknown_delivery"],True)
            self.assertIs(by_phone[self.f.phone(2)]["opted_out"],True)
