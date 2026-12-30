"""Synthetic end-to-end tests for operator-approved campaign check-ins."""
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_whatsapp_batches as fixture
from connectors.dependencies import ConnectorActor
from connectors.whatsapp import bridge, reminders
from db.base import utcnow
from db.models import WhatsAppConnection
from db.whatsapp import CampaignReminder

PHONE = "+12025550103"


class Reminders(unittest.TestCase):
    def setUp(self):
        self.f = f = fixture.DeliveryTests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.personal()
        f.simulate_legacy_personal_batch()
        self.sent = []
        def send(conn, *, to_phone, message):
            self.sent.append((to_phone,message))
            return {"messages":[{"id":"mock-out-"+str(len(self.sent))}]}
        dispatch = patch.object(bridge,"dispatch_whatsapp_text",side_effect=send)
        dispatch.start()
        self.addCleanup(dispatch.stop)

    def start(self, hours=4, goal="Qualify interest", language="English", personal=True):
        f = self.f
        if not personal:
            with f.sessions() as db:
                db.get(WhatsAppConnection,"conn").waba_id = "meta"
                db.commit()
        csv = f"phone,name,language,city,bhk,notes\n{PHONE},Alex,{language},Pune,2,PRIVATE"
        result = f.client.post(fixture.BASE+"/preview?filename=list.csv", content=csv.encode())
        self.url = fixture.BASE + "/" + result.json()["id"]
        payload = {"pattern":"Hi {{name}}", "goal":goal, "consent":True}
        if hours is not None:
            payload["reminder_hours"] = hours
        response = f.client.post(self.url+"/start", json=payload)
        self.assertEqual(response.status_code,202,response.text)
        self.assertEqual(response.json()["reminder_hours"],hours)
        self.assertTrue(f.tick())
        if personal:
            self.assertIsNone(self.status())
            opening, = self.pending()
            self.assertEqual(f.decision(opening).status_code,200)

    def pending(self):
        return [p for p in self.f.proposals() if p["state"]=="pending"]

    def status(self):
        job=self.f.client.get(self.url).json()["rows"][0]["reminder"]
        return job["state"] if job else None

    def due(self,hours=5):
        with self.f.sessions() as db:
            reminders.prepare_due(db,now=utcnow()+timedelta(hours=hours))

    def test_no_consent_no_reminder(self):
        self.start(hours=None)
        self.due(100)
        self.assertIsNone(self.status())
        self.assertEqual(self.pending(),[])
        self.assertEqual(len(self.sent),1)

    def test_goal_language_restart_concurrent_claim_approval_and_report(self):
        self.start(goal="Arrange a visit",language="Hindi")
        self.due(3)
        self.assertEqual(self.status(),"scheduled")
        self.f.sessions.kw["bind"].dispose()
        barrier=Barrier(2)
        def claim():
            barrier.wait(10)
            self.due()
        with ThreadPoolExecutor(max_workers=2) as pool:
            workers = [pool.submit(claim) for _ in range(2)]
            for worker in workers:
                worker.result()
        self.due()
        draft,=self.pending()
        self.assertEqual(self.status(),"review")
        self.assertIn("कौन सा दिन",draft["body"])
        self.assertEqual(len(self.sent),1)
        self.assertEqual(self.f.decision(draft,body="wrong").status_code,409)
        self.assertEqual(len(self.sent),1)
        self.f.actor=ConnectorActor("two","reviewer","owner")
        self.assertEqual(self.f.decision(draft).status_code,404)
        self.f.actor=ConnectorActor("one","reviewer","owner")
        self.assertEqual(self.f.decision(draft).status_code,200)
        self.assertEqual(self.f.decision(draft).status_code,409)
        self.due(200)
        self.assertEqual(self.status(),"sent")
        self.assertEqual(self.sent,[(PHONE,"Hi Alex"),(PHONE,draft["body"])])
        self.f.inbound("Thanks",phone=PHONE,paused=True)
        d=self.f.client.get(self.url+"/report").json()
        self.assertEqual((d["accepted"],d["replied"],d["won"]),(1,1,0))
        self.assertEqual(d["reminders"], {"sent":1})

    def test_conversation_overrides_import_and_rejection_is_final(self):
        self.f.inbound("I need a 3 BHK in Baner",phone=PHONE,paused=True)
        with self.f.sessions() as db:
            db.get(WhatsAppConnection,"conn").automation_paused=False
            db.commit()
        self.start()
        self.due()
        draft,=self.pending()
        self.assertIn("3 BHK",draft["body"])
        self.assertIn("Baner",draft["body"])
        self.assertNotIn("PRIVATE",draft["body"])
        self.assertEqual(self.f.decision(draft,"reject").status_code,200)
        self.due(48)
        self.assertEqual(self.status(),"rejected")
        self.assertFalse(self.pending())
        self.assertEqual(len(self.sent),1)

    def test_reply_before_due(self):
        self.start()
        self.f.inbound("Not now",phone=PHONE,paused=True)
        self.due()
        self.assertEqual(self.status(),"cancelled")
        self.assertFalse(self.pending())
        self.assertEqual(len(self.sent),1)

    def test_discount_during_review(self):
        self.start(language="Hinglish")
        self.due()
        draft,=self.pending()
        self.assertIn("Pune mein",draft["body"])
        self.f.inbound("Extra discount milega?",phone=PHONE)
        self.assertEqual(self.status(),"cancelled")
        self.assertEqual(self.f.decision(draft).status_code,409)
        self.assertEqual(len(self.f.client.get("/whatsapp/reviews/questions").json()),1)
        self.assertEqual(len(self.sent),1)

    def test_stop_between_approval_and_dispatch(self):
        from connectors.whatsapp import reviews
        self.start()
        self.due()
        draft,=self.pending()
        with self.f.sessions() as db:
            confirmation = reviews.Confirmation(confirm=True,phone=PHONE,body=draft["body"])
            item=reviews._decide(db,self.f.actor,draft["id"],confirmation)
            self.f.inbound("STOP",phone=PHONE)
            with self.assertRaises(reviews.HTTPException) as exc:
                reviews._send_reviewed(db,item)
            self.assertEqual(exc.exception.status_code,409)
        self.assertEqual(self.status(),"cancelled")
        self.assertEqual(len(self.sent),1)

    def test_meta_without_recent_inbound_no_text(self):
        self.start(personal=False)
        self.due()
        self.assertEqual(self.status(),"template needed")
        self.assertEqual(self.pending(),[])
        self.assertEqual(len(self.sent),1)

    def test_personal_to_meta_switch_never_sends(self):
        self.start()
        self.due()
        draft,=self.pending()
        with self.f.sessions() as db:
            db.get(WhatsAppConnection,"conn").waba_id="meta"
            db.commit()
        self.assertEqual(self.f.decision(draft).status_code,409)
        self.assertEqual(len(self.sent),1)

    def test_meta_recent_message_still_needs_approval(self):
        self.f.inbound("Please share details",phone=PHONE,paused=True)
        with self.f.sessions() as db:
            db.get(WhatsAppConnection,"conn").automation_paused=False
            db.commit()
        self.start(personal=False)
        self.due()
        draft,=self.pending()
        self.assertEqual(len(self.sent),1)
        self.assertEqual(self.f.decision(draft).status_code,200)
        self.assertEqual(self.f.decision(draft).status_code,409)
        self.assertEqual(len(self.sent),2)

    def test_meta_window_rechecked_at_approval(self):
        self.f.inbound("Hello",phone=PHONE,paused=True)
        with self.f.sessions() as db:
            db.get(WhatsAppConnection,"conn").automation_paused=False
            db.commit()
        self.start(personal=False)
        self.due()
        draft,=self.pending()
        with patch("connectors.whatsapp.reviews.utcnow",return_value=utcnow()+timedelta(hours=25)):
            self.assertEqual(self.f.decision(draft).status_code,409)
        self.assertEqual(len(self.sent),1)

    def test_comparison_and_hesitation_do_not_launch_search(self):
        from ai.gemini_provider import gemini_provider
        from ai.buyer_advice import advice
        from ai.whatsapp_voice import style
        cases = [("I'm torn between family and more space. How do we decide?", "family"),
                 ("एक तरफ परिवार पास रहेगा और दूसरी तरफ घर बड़ा है। फैसला कैसे लूँ?", "परिवार"),
                 ("Pehli baar ghar le raha hoon. Kya karun?", "zarooraton")]
        with patch.object(gemini_provider,"is_configured",return_value=False):
            for question, cue in cases:
                response, _ = advice(question,style(question))
                self.assertIn(cue,response)
