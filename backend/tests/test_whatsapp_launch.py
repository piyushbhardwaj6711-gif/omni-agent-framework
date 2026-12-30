"""Launch regressions using only synthetic workspaces, sessions and providers."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_whatsapp_batches as fixture
from config.settings import settings
from connectors.whatsapp import service, reviews, queue, scheduler, bridge
from connectors.whatsapp.schemas import (WhatsAppConnectRequest, WhatsAppEmbeddedSignupStartRequest,
    WhatsAppEmbeddedSignupCompleteRequest)
from core.kill_switch import activate_kill_switch, deactivate_kill_switch
from db.base import utcnow
from db.models import WhatsAppConnection, WhatsAppScheduledTask
from db.whatsapp import FollowUp


class LaunchTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.DeliveryTests()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.sessions = self.f.sessions
        self.send = self.enterContext(patch.object(bridge,"dispatch_whatsapp_text",side_effect=AssertionError))
        self.enterContext(patch.multiple(settings, environment="development", allow_mock_whatsapp=False,
            whatsapp_app_secret="", whatsapp_meta_app_id="synthetic", whatsapp_embedded_signup_config_id="synthetic"))
        self.verify = self.enterContext(patch.object(service.whatsapp_client,"verify_credentials",return_value={}))
        self.connect = WhatsAppConnectRequest(waba_id="meta",phone_number_id="channel",access_token="synthetic")

    def test_manual_pause_survives_kill_release_and_reconnect(self):
        with self.sessions() as db:
            a = db.get(WhatsAppConnection,"conn")
            a.automation_paused = True
            b = WhatsAppConnection(id="other",workspace_id="two",waba_id="meta",phone_number_id="other",
                verify_token="test",access_token_encrypted="mock",automation_paused=True)
            db.add(b)
            db.commit()
            activate_kill_switch(db,"one")
            deactivate_kill_switch(db,"one")
            self.assertTrue(a.automation_paused and b.automation_paused)
            self.connect.app_secret = "synthetic"
            service.connect_whatsapp(db,"one",self.connect)
            self.assertTrue(a.automation_paused)
            a.automation_paused = False
            db.commit()
            activate_kill_switch(db,"one")
            service.connect_whatsapp(db,"one",self.connect)
            self.assertTrue(queue.unavailable(db,"one",a))
            deactivate_kill_switch(db,"one")
            self.assertIsNone(queue.unavailable(db,"one",a))
            self.assertTrue(b.automation_paused)
        self.send.assert_not_called()

    def test_no_secret_refused_before_io(self):
        with self.sessions() as db:
            with self.assertRaises(service.WhatsAppConnectorError):
                service.connect_whatsapp(db,"one",self.connect)
            self.verify.assert_not_called()
            conn = db.get(WhatsAppConnection,"conn")
            conn.app_secret_encrypted = None
            db.commit()
            status = service.get_status(db,"one","")
            self.assertFalse(status.connected)
            self.assertFalse(status.embedded_signup_available)

    def test_unknown_health_is_not_verified(self):
        self.connect.app_secret = "synthetic"
        with self.sessions() as db:
            status = service.connect_whatsapp(db,"one",self.connect)
            self.assertEqual((status.business_account_status,status.messaging_capability_status),("UNKNOWN","UNKNOWN"))
            self.assertIn("webhook",status.status_details.lower())

    def start(self):
        payload = WhatsAppEmbeddedSignupStartRequest(country_code="+1",phone_number="2025550101")
        return service.start_embedded_signup(payload,workspace_id="one",user_id="owner").state_nonce

    def test_signup_state_is_persistent_bound_expiring_and_single_use(self):
        from db.models import WhatsAppSignupState
        settings.whatsapp_app_secret = "synthetic"
        with self.assertRaises(ValidationError):
            WhatsAppEmbeddedSignupCompleteRequest(code="synthetic",waba_id="meta")
        state = self.start()
        payload = WhatsAppEmbeddedSignupCompleteRequest(code="synthetic",waba_id="meta",
            phone_number_id="channel",state_nonce=state)
        engine = create_engine(self.sessions.kw["bind"].url)
        self.addCleanup(engine.dispose)
        second = sessionmaker(bind=engine,expire_on_commit=False)
        with second() as db:
            self.assertNotEqual(db.query(WhatsAppSignupState).one().id,state)
            for wid, uid in (("two","owner"), ("one","other"), ("one",None)):
                with self.assertRaises(service.WhatsAppConnectorError) as error:
                    service.complete_embedded_signup(db,wid,payload,uid)
                self.assertEqual(error.exception.code,"invalid_oauth_state")
        self.sessions.kw["bind"].dispose()
        def finish(factory):
            with factory() as db:
                try:
                    return service.complete_embedded_signup(db,"one",payload,"owner").connected
                except service.WhatsAppConnectorError as error:
                    self.assertEqual(error.code,"invalid_oauth_state")
                    return False
        with patch.object(service.whatsapp_client,"exchange_embedded_signup_code",
                return_value={"access_token":"synthetic"}) as exchange, patch.object(
                service.whatsapp_client,"subscribe_app_to_waba"), ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(finish,[self.sessions,second])),[False,True])
            self.assertFalse(finish(second))
            payload.state_nonce = self.start()
            with self.sessions() as db:
                db.query(WhatsAppSignupState).update(dict(expires_at=utcnow()-timedelta(seconds=1)))
                db.commit()
            self.assertFalse(finish(second))
            exchange.assert_called_once()

    def test_interrupted_reservations_and_review_paging(self):
        with self.sessions() as db:
            task = scheduler.create_scheduled_task(db,workspace_id="one",customer_phone="+12025550101",
                title="Visit",next_run_at=utcnow())
            past = utcnow()-timedelta(hours=1)
            t = db.get(WhatsAppScheduledTask,task["id"])
            t.status, t.updated_at = "running", past
            for i in range(103):
                db.add(FollowUp(id=str(i),workspace_id="one",customer_id=t.customer_id,
                    conversation_id=t.conversation_id,connection_id="conn",sender="meta:channel",
                    source_key=str(i),phone="+12025550101",body="Check in",created_at=past,
                    state="sending" if i==0 else "pending",decided_at=past if i==0 else None))
            db.commit()
            reviews.reconcile_interrupted(db)
            db.expire_all()
            self.assertEqual(t.status,"uncertain")
            self.assertEqual(db.get(FollowUp,"0").state,"uncertain")
            self.assertEqual(scheduler.execute_single_task(db,t.id)["status"],"uncertain")
            first = reviews.reviews(self.f.actor,db)
            more = reviews.reviews(self.f.actor,db,offset=100)
            self.assertEqual(len({r["id"] for r in first+more}),103)
        self.send.assert_not_called()
