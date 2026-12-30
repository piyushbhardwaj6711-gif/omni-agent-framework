"""Synthetic bulk workflow. Sends are intercepted at the WhatsApp dispatch boundary."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_whatsapp_batches as fixture
from connectors.whatsapp import bridge, service
from db.models import WhatsAppConnection

A, B, C = "+12025550101", "+12025550102", "+12025550103"


class BulkResults(unittest.TestCase):
    def setUp(self):
        f = self.f = fixture.DeliveryTests()
        self.addCleanup(f.doCleanups)
        f.setUp()
        self.sent = []
        def send(conn, *, to_phone, message):
            self.sent.append((to_phone, message))
            return {"messages": [{"id": "out-" + str(len(self.sent))}]}
        mock = patch.object(bridge, "dispatch_whatsapp_text", side_effect=send)
        mock.start()
        self.addCleanup(mock.stop)

    def campaign(self, people=(A, B, C)):
        csv = "phone,name,city,budget,bhk,language,notes\n" + "".join(
            f"{p},Buyer{i},Pune,{81+i} lakh,2,{('English','Hindi','Hinglish')[i%3]},PRIVATE-{i}\n"
            for i,p in enumerate(people))
        result = self.f.client.post(fixture.BASE + "/preview?filename=demo.csv", content=csv.encode())
        url = fixture.BASE + "/" + result.json()["id"]
        initial = len(self.sent)
        self.f.enqueue(url)
        for i in range(len(people)):
            self.assertTrue(self.f.tick(bool(i or initial)))
        self.assertEqual(self.sent[initial:], [(p, f"Hi Buyer{i} in Pune") for i,p in enumerate(people)])
        return url

    def turn(self, phone, text):
        before = len(self.sent)
        self.assertEqual(self.f.inbound(text, mid="in-"+str(before), phone=phone), 1)
        self.assertEqual(len(self.sent), before+1)
        self.assertEqual(self.sent[-1][0].lstrip("+"), phone[1:])
        self.assertNotIn("PRIVATE", self.sent[-1][1])
        return self.sent[-1][1]

    def test_overlap_and_quotes(self):
        first = self.campaign((A,B))
        last = self.campaign((A,B))
        self.f.inbound("Please call", mid="first", phone=A, paused=True)
        with self.f.sessions() as db:
            conn = db.get(WhatsAppConnection,"conn")
            service._process_verified_inbound_message(db, conn, message_id="quoted", from_phone=B,
                body="Thanks", contact_name="Buyer1", raw_extra={"context": {"id":"out-2"}})
        self.assertEqual([r["status"] for r in self.f.client.get(first).json()["rows"]], ["sent","replied"])
        self.assertEqual([r["status"] for r in self.f.client.get(last).json()["rows"]], ["replied","sent"])
        self.assertEqual(len(self.sent),4)

    def test_competitor_and_questions_are_not_preferences(self):
        self.campaign()
        self.turn(A,"Actually my budget is 96 lakh")
        self.turn(A,"Is a 3 BHK in Baner available for 73 lakh?")
        self.turn(A,"Another builder quoted 65 lakh")
        self.f.sessions.kw["bind"].dispose()
        recalled = self.turn(A,"What was my budget?")
        self.assertIn("96 lakh",recalled)
        self.assertNotIn("73 lakh",recalled)
        self.assertIn("2 BHK",self.turn(A,"What are my preferences?"))
        self.assertIn("Pune",self.turn(A,"What are my preferences?"))
        self.assertIn("82",self.turn(B,"मेरा बजट क्या है?"))
        self.assertIn("83",self.turn(C,"Mera budget kya hai?"))

    def test_short_replies_keep_language(self):
        self.campaign()
        text = self.turn(B,"Hi")
        self.assertRegex(text, "[अ-ह]")
        self.assertIn("82",text)
        self.assertIn("83", self.turn(C,"Hi"))
        self.assertIn("aap",self.turn(C,"Yes").lower())
        self.assertNotRegex(self.turn(B,"What was my budget?"), "[अ-ह]")

    def test_single_group_overall_and_private_chat_routing(self):
        from application.conversation_service import ConversationService
        from connectors.dependencies import ConnectorActor
        from db import base
        url = self.campaign()
        self.f.inbound("Please share the brochure", mid="reply-a", phone=A, paused=True)
        self.f.inbound("STOP", mid="reply-b", phone=B, paused=True)
        self.f.inbound("I prefer mornings", mid="second-a", phone=A, paused=True)
        self.f.receipt("out-3","read")
        before = list(self.sent)
        get = lambda selection: self.f.client.get(url+"/report",params={"selector":selection})
        overview = get("")
        self.assertEqual(overview.status_code, 200, overview.text)
        data = overview.json()
        self.assertEqual([data[k] for k in ("accepted","replied","no_reply","opted_out","reply_rate","won")],
                         [3,2,1,1,66.7,0])
        self.assertEqual(get("rows 2, 4").json()["reply_rate"],50)
        self.assertEqual(get("Buyer0, Buyer1").json()["selected"],2)
        self.assertEqual(get(A).json()["contacts"][0]["first_reply"],"Please share the brochure")
        self.assertEqual(get("no reply").json()["contacts"][0]["phone"],C)
        self.assertEqual(get("Buyer0, Unknown").status_code,422)
        self.assertNotIn("PRIVATE",overview.text)
        self.f.actor = ConnectorActor("two",None,"owner")
        self.assertEqual(get("").status_code,404)
        with patch.object(base,"_engine", self.f.sessions.kw["bind"]), patch.object(
                base,"_session_factory",self.f.sessions), patch(
                "agents.whatsapp_commander.execute_whatsapp_command",side_effect=AssertionError("report tried to send")):
            cid = ConversationService().start_conversation("one").id
            def ask(text, role="owner"):
                return ConversationService().process_message(cid,text,tenant_id="one",actor_role=role)["agent_response"]
            self.assertIn("66.7%",ask("Show my latest bulk report")["message"])
            one = ask("What about Buyer0?")["message"]
            self.assertIn("brochure",one)
            self.assertIn("I prefer mornings",one)
            self.assertNotIn("Buyer1",one)
            self.assertEqual(ask("Bulk report rows 2 and 4")["metadata"]["bulk_report"]["selected"],2)
            self.assertIn("Buyer2",ask("Who hasn't replied?")["message"])
            listing = ask("List campaigns")
            self.assertIn("3 distinct numbers",listing["message"])
            self.assertEqual(listing["metadata"]["bulk_report"]["respondents"],2)
            self.assertEqual(listing["metadata"]["bulk_report"]["opted_out"],1)
            self.assertNotIn("Buyer0",ask("Bulk report for Buyer0","untrusted")["message"])
            self.assertIn("brochure",ask("Bulk report for "+A)["message"])
        self.assertEqual(self.sent,before)

    def test_unstarted_and_duplicate_names(self):
        res = self.f.client.post(fixture.BASE + "/preview?filename=dup.csv",
            content=f"phone,name\n{A},Alex\n{B},Alex\n".encode()).json()
        url = fixture.BASE + "/" + res["id"] + "/report"
        self.assertIsNone(self.f.client.get(url).json()["reply_rate"])
        self.assertEqual(self.f.client.get(url+"?selector=Alex").status_code,422)
        self.assertEqual(self.sent,[])

    def test_100_contacts_after_restart(self):
        import re
        numbers = [f"+120255501{i:02d}" for i in range(100)]
        url = self.campaign(numbers)
        report = lambda: self.f.client.get(url+"/report").json()
        self.assertEqual(report()["no_reply"],100)
        for i in range(0,100,10):
            self.turn(numbers[i],f"Actually my budget is now {230+i} lakh")
        self.f.sessions.kw["bind"].dispose()
        # Walk backwards so consecutive turns belong to different contacts.
        for i in reversed(range(100)):
            question = ("What was my budget?", "मेरा बजट क्या है?", "Mera budget kya hai?")[i%3]
            result = self.turn(numbers[i],question)
            expected = (230+i if i%10 == 0 else 81+i)
            self.assertEqual(re.findall(r"₹(\d+)",result),[str(expected)],(i,result))
            if i%3 == 1:
                self.assertRegex(result, "[अ-ह]")
            elif i%3 == 2:
                self.assertIn("Mere paas",result)
        data = report()
        self.assertEqual((data["accepted"],data["replied"],data["no_reply"],data["won"]),(100,100,0,0))
        self.assertEqual(len(self.sent),210)

    def test_campaign_subject_retrieves_only_reviewed_facts(self):
        from api.routes.knowledge import Publication, publish_many
        from core.types import TenantContext
        with self.f.sessions() as db:
            entries = []
            for project,price in [("Cedar",82), ("Elm",96)]:
                entries.append({"question":f"What is the price of a 2 BHK at {project}?",
                                "answer":f"A {project} 2 BHK starts at {price} lakh, excluding taxes."})
            publish_many(Publication(entries=entries,source="Approved prices",approved_for_customers=True,
                         expires_at="2099-01-01T00:00:00Z"),TenantContext(tenant_id="one",roles=["owner"],user_id="test"),db)
        csv = f"phone,project,language,budget\n{A},Cedar,English,73 lakh\n{B},Elm,Hindi,80 lakh\n"
        path = fixture.BASE + "/preview?filename=project.csv"
        url = fixture.BASE + "/" + self.f.client.post(path,content=csv.encode()).json()["id"]
        self.assertEqual(self.f.client.post(url+"/start",json={"goal":"Share verified details","consent":True,
            "pattern":"Would you like details about a 2 BHK at {{project}}?"}).status_code,202)
        self.f.tick()
        self.f.tick(True)
        self.f.sessions.kw["bind"].dispose()
        self.assertEqual(self.turn(A,"Price?"),entries[0]["answer"])
        self.assertIn("96 लाख",self.turn(B,"Price?"))
        self.assertIn("73 lakh",self.turn(A,"What was my budget?"))
        before = list(self.sent)
        self.assertEqual(self.f.inbound("Is a 19% discount guaranteed?",mid="discount",phone=A),1)
        self.assertEqual(self.sent, before)
        question, = self.f.client.get("/whatsapp/reviews/questions").json()
        self.assertEqual(question["request"],"Is a 19% discount guaranteed?")

    def test_fabricated_model_offer_and_mismatched_budget_are_blocked(self):
        from agents.execution_engine import AgentExecutionOutcome
        self.campaign()
        for claim in ("You get a 19% discount and the final price is 57 lakh.",
                      "Your budget is 99 lakh and you're looking for a 4 BHK."):
            with patch.object(service,"execute_for_whatsapp",return_value=AgentExecutionOutcome(
                    reply_text=claim, intent="GENERAL", engine_source="gemini")) as engine:
                reply = self.turn(A,"Tell me more")
                self.assertNotIn(claim,reply)
                self.assertNotIn("PRIVATE",str(engine.call_args.kwargs["customer_profile"]))

    def test_sales_outcome_tracks_crm_instead_of_guessing(self):
        from db.models import SalesLead
        url = self.campaign()
        def totals():
            data = self.f.client.get(url+"/report").json()
            return data["replied"],data["qualified"],data["won"]
        self.turn(A, "I need a 2 BHK in Baner under 96 lakh")
        self.assertEqual(totals(),(1,1,0))
        self.turn(A,"Is a 3 BHK in Wakad available for 73 lakh?")
        with self.f.sessions() as db:
            lead = db.query(SalesLead).one()
            self.assertEqual(lead.details["budget_max"],96)
            self.assertEqual(lead.details["bhk_preference"],2)
            lead.details = {**lead.details,"status":"WON"}
            db.commit()
        self.assertEqual(totals(),(1,0,1))
        single = self.f.client.get(url+"/report?selector=Buyer1").json()
        self.assertEqual((single["qualified"],single["won"]),(0,0))

    def test_legacy_double_credit_is_excluded(self):
        from db.whatsapp import ImportedContact, Recipient
        first = self.campaign((A,))
        second = self.campaign((A,))
        self.f.inbound("Interested",mid="real-reply",phone=A,paused=True)
        with self.f.sessions() as db:
            key = (first.rsplit("/",1)[1],2)
            db.get(Recipient,key).state = "replied"
            db.get(ImportedContact,key).reply_id = "real-reply"
            db.commit()
        for path in (first,second):
            data = self.f.client.get(path+"/report").json()
            self.assertEqual((data["replied"],data["uncertain"],data["no_reply"]),(0,1,0))
            self.assertIsNone(data["contacts"][0]["first_reply"])

    def test_goal_required_persisted_and_scoped(self):
        from connectors.dependencies import ConnectorActor
        path = fixture.BASE + "/preview?filename=list.tsv"
        url = fixture.BASE + "/" + self.f.client.post(path,content=f"phone\tname\n{A}\tAva".encode()).json()["id"]
        send = {"pattern":"Hi {{name}}, would you like a visit?", "consent":True}
        self.assertEqual(self.f.client.post(url+"/start",json=send).status_code,422)
        self.assertEqual(self.f.client.post(url+"/goal",json={"goal":"   "}).status_code,422)
        self.assertFalse(self.f.tick())
        self.f.actor = ConnectorActor("two",None,"owner")
        self.assertEqual(self.f.client.post(url+"/goal",json={"goal":"Other tenant"}).status_code,404)
        self.f.actor = ConnectorActor("one",None,"owner")
        goal = "Arrange a visit. PRIVATE owner notes"
        self.assertEqual(self.f.client.post(url+"/goal",json={"goal":goal}).status_code,200)
        self.f.sessions.kw["bind"].dispose()
        self.assertEqual(self.f.client.get(url).json()["goal"],goal)
        self.assertEqual(self.f.client.post(url+"/start",json={**send,"consent":False}).status_code,422)
        self.assertEqual(self.f.client.post(url+"/start",json={**send,"goal":"Stale objective"}).status_code,409)
        self.assertFalse(self.f.tick())
        self.assertEqual(self.sent,[])
        self.assertEqual(self.f.client.post(url+"/start",json=send).status_code,202)
        self.assertEqual(self.f.client.post(url+"/goal",json={"goal":"Change it"}).status_code,409)
        self.assertTrue(self.f.tick())
        self.assertEqual(self.sent,[(A,"Hi Ava, would you like a visit?")])
        self.assertEqual(self.turn(A,"Yes"),"What day would suit you for a visit?")

    def test_operator_question_silent_until_operator_replies(self):
        from connectors.dependencies import ConnectorActor
        from connectors.whatsapp import inbox
        self.campaign()
        path="/whatsapp/reviews/questions"
        requests = ["Can you give me a bigger discount?", "मुझे और छूट मिल सकती है?", "Aap thoda aur kam kar do"]
        with patch.object(service,"execute_for_whatsapp",side_effect=AssertionError("model should not run")):
            for i,(phone,body) in enumerate(zip((A,B,C),requests)):
                self.assertEqual(self.f.inbound(body,mid=f"hold-{i}",phone=phone),1)
                self.assertEqual(self.f.inbound(body,mid=f"hold-{i}",phone=phone),0)
            self.f.sessions.kw["bind"].dispose()
            self.f.inbound("Are you there?",mid="waiting",phone=A)
        self.assertEqual(len(self.sent),3)
        waiting = self.f.client.get(path).json()
        self.assertEqual({q["request"] for q in waiting},set(requests))
        self.f.actor=ConnectorActor("two",None,"owner")
        self.assertEqual(self.f.client.get(path).json(),[])
        self.f.actor=ConnectorActor("one",None,"owner")
        conversation = next(q["conversation_id"] for q in waiting if q["request"]==requests[0])
        with self.f.sessions() as db, self.assertRaisesRegex(ValueError,"pending question"):
            inbox.handoff_to_ai(db,"one",conversation)
        with self.f.sessions() as db:
            service.send_operator_message(db,workspace_id="one",conversation_id=conversation,
                                          message_text="The listed price is firm.")
            self.assertTrue(inbox.is_human_handled(db,conversation,"one"))
        self.assertEqual(len(self.f.client.get(path).json()),2)
        self.assertEqual(len(self.sent),4)
        self.assertEqual(self.sent[-1][1],"The listed price is firm.")
        self.f.inbound("Thanks",mid="later",phone=A)
        self.assertEqual(len(self.sent),4)
        with self.f.sessions() as db:
            inbox.handoff_to_ai(db,"one",conversation)
        self.assertIn("81 lakh",self.turn(A,"What was my budget?"))
        self.f.inbound("STOP",mid="stop",phone=B)
        self.assertEqual(len(self.f.client.get(path).json()),1)
        self.assertEqual(len(self.sent),5)

    def test_special_terms_never_send(self):
        self.campaign()
        self.f.inbound("Could you waive the booking fee?",phone=A,mid="special")
        self.f.inbound("Can I do this without a receipt?",phone=B,mid="receipt")
        self.f.inbound("Could you accommodate an unusual arrangement?",phone=C,mid="exception")
        self.assertEqual(len(self.f.client.get("/whatsapp/reviews/questions").json()),3)
        self.assertEqual(len(self.sent),3)

    @staticmethod
    def structured(reply,hold=False):
        from ai.sales_turn import Turn
        return Turn(intent="ADVICE",reply_text=reply,language="English",is_on_topic=True,extracted_slots={},
            matched_property_ids=[],emi_calc_request=None,needs_handoff=hold,handoff_reason="Review" if hold else "",
            missing_fact=None), {}

    def test_buying_advice_stays_on_topic_and_rejects_unverified_promises(self):
        from ai.gemini_provider import gemini_provider
        self.campaign()
        replies = ["Check the bedroom light and noise during the day when you usually sleep.",
                   "हमारे प्रोजेक्ट में लिफ्ट उपलब्ध है।", "I'll book your visit for tomorrow."]
        with patch.object(gemini_provider,"is_configured",return_value=True), patch.object(
                gemini_provider,"structured",side_effect=[self.structured(r) for r in replies]) as model:
            self.assertEqual(self.turn(A,"I work night shifts. What should I check?"), replies[0])
            hindi = self.turn(B,"मेरे माता पिता भी साथ रहेंगे। रोज़ की सुविधा के लिए क्या देखना सही रहेगा?")
            self.assertIn("फिसलन",hindi)
            self.assertNotIn("उपलब्ध",hindi)
            hinglish = self.turn(C,"Main ghar se kaam karta hoon. Kya suggest karoge?")
            self.assertIn("video call",hinglish)
            self.assertNotIn("book",hinglish)
            self.assertEqual(model.call_count,3)

    def test_advice_does_not_invert_sleep_schedule(self):
        from ai.gemini_provider import gemini_provider
        self.campaign()
        with patch.object(gemini_provider, "is_configured", return_value=True), patch.object(
                gemini_provider, "structured",
                return_value=self.structured("रात को सोते समय ही बेडरूम में रोशनी और बाहर के शोर-शराबे की स्थिति को जरूर परख लेना चाहिए।")) as model:
            reply = self.turn(B, "मैं रात की शिफ्ट में काम करता हूँ और दिन में सोता हूँ। घर चुनते समय किस बात का ध्यान रखूँ?")
            model.assert_called_once()
            self.assertIn("दिन में", reply)
            self.assertNotIn("रात को", reply)

    def test_bids_and_discount_requests_are_distinct(self):
        from connectors.whatsapp.campaigns import requires_operator
        self.assertFalse(requires_operator("Okay my better offer is 1.09 Cr"))
        self.assertTrue(requires_operator("Can I get a better offer?"))
        self.assertTrue(requires_operator("My final offer is 90 lakh. Can you waive registration?"))
        for question in ("Any wiggle room?", "Can you do any better?", "दाम कम हो सकता है?", "Rate kum hoga?"):
            self.assertTrue(requires_operator(question), question)

    def test_holding_draft_cannot_escape_when_model_omits_escalation(self):
        from agents.execution_engine import AgentExecutionOutcome
        self.campaign()
        replies = ["Let me check with the owner.", "मैं टीम से पूछकर बताता हूँ।", "Main check karke bataunga."]
        for number, reply in zip((A, B, C), replies):
            with patch.object(service, "execute_for_whatsapp", return_value=AgentExecutionOutcome(
                    reply_text=reply, engine_source="gemini")) as executed:
                self.f.inbound("Could you accommodate my situation?", phone=number, mid="hold-"+number)
                executed.assert_called_once()
        self.assertEqual(len(self.sent), 3)
        self.assertEqual(len(self.f.client.get("/whatsapp/reviews/questions").json()), 3)

    def test_indirect_concessions_require_review_without_a_model(self):
        self.campaign()
        for phone,body in zip((A,B,C), ("Can you do it for less?", "आधा अभी और आधा बाद में?", "Thoda kam please")):
            self.f.inbound(body,phone=phone,mid="indirect-"+phone)
        self.assertEqual(len(self.f.client.get("/whatsapp/reviews/questions").json()),3)
        self.assertEqual(len(self.sent),3)

    def test_model_escalation_discards_holding_reply(self):
        from ai.gemini_provider import gemini_provider
        self.campaign()
        with patch.object(gemini_provider,"is_configured",return_value=True), patch.object(
                gemini_provider,"structured",return_value=self.structured("Let me check",True)) as plan:
            self.f.inbound("Could we sign it in someone else's name?",phone=C,mid="exception")
            plan.assert_called_once()
        self.assertEqual(len(self.f.client.get("/whatsapp/reviews/questions").json()),1)
        self.assertEqual(len(self.sent),3)

    def test_text_and_pdf_lists_are_local_and_send_nothing(self):
        from connectors.whatsapp.sheets import parse
        raw = f"{A}\n{B}\n{A}".encode()
        self.assertEqual([row["state"] for row in parse(raw,"phones.txt")[2]],["valid","valid","duplicate"])
        self.assertRaises(ValueError,parse,b"not a PDF","contacts.pdf")
        self.assertRaises(ValueError,parse,b"Unstructured text with +12025550199","contacts.txt")
        stream=b"BT /F1 14 Tf 55 500 Td (phone,name) Tj 0 -20 Td (+12025550101,Ava) Tj ET"
        objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
        pdf = b"%PDF-1.4\n"
        xref = b"xref\n0 6\n0000000000 65535 f \n"
        for i, obj in enumerate(objects,1):
            xref += b"%010d 00000 n \n" % len(pdf)
            pdf += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
        pdf += xref + b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n" % len(pdf) + b"%%EOF\n"
        res=self.f.client.post(fixture.BASE+"/preview?filename=leads.pdf",content=pdf)
        self.assertEqual(res.status_code,201,res.text)
        data=self.f.client.get(fixture.BASE+"/"+res.json()["id"]).json()
        self.assertEqual(data["rows"][0]["phone"],A)
        self.assertIsNone(data["goal"])
        self.assertEqual(self.sent,[])
