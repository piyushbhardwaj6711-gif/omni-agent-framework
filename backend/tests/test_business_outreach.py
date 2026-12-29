"""Real workbook bytes, synthetic contacts and an intercepted WhatsApp dispatcher."""
import io
from pathlib import Path
import sys
import unittest
from zipfile import ZipFile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import test_campaign_reminders as fixture
from connectors.dependencies import ConnectorActor
from connectors.whatsapp import sheets
from db.models import WhatsAppCustomer
from db.whatsapp import Recipient
from sqlalchemy import select

BASE = fixture.fixture.BASE
PHONE = fixture.PHONE


def workbook():
    buf = io.BytesIO()
    with ZipFile(buf, "w") as book:
        book.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        book.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        book.writestr("xl/workbook.xml", '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Leads" sheetId="1" r:id="rId1"/></sheets></workbook>')
        book.writestr("xl/_rels/workbook.xml.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>')
        book.writestr("xl/worksheets/sheet1.xml", """<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>
        <row r="1"><c r="A1" t="inlineStr"><is><t>Name</t></is></c><c r="B1" t="inlineStr"><is><t>Number</t></is></c></row>
        <row r="2"><c r="A2" t="inlineStr"><is><t>Ava</t></is></c><c r="B2"><v>12025550103</v></c></row>
        <row r="3"><c r="B3"><v>12025550104</v></c></row>
        <row r="4"><c r="B4" t="inlineStr"><is><t>+12025550103</t></is></c></row>
        <row r="5"><c r="B5"><v>12025550103.5</v></c></row>
        </sheetData></worksheet>""")
    return buf.getvalue()


class BusinessOutreach(unittest.TestCase):
    def setUp(self):
        self.case = fixture.Reminders()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.f = self.case.f
        self.client = self.f.client

    def upload(self, name, data):
        r = self.client.post(BASE+"/preview?filename="+name,content=data)
        self.assertEqual(r.status_code,201,r.text)
        return BASE+"/"+r.json()["id"]

    def test_workbook_names_optional_fractions_duplicates_and_pending_removal(self):
        url=self.upload("Prospects.xlsx",workbook())
        d=self.client.get(url).json()
        self.assertEqual(d["phone_column"],"Number")
        self.assertEqual(d["counts"],{"valid":2,"duplicate":1,"invalid":1})
        self.assertEqual(sheets.render("Hi {{name}}",d["rows"][0]["fields"])[0],"Hi Ava")
        self.assertEqual(self.client.post(url+"/start",json={"consent":True,"pattern":"Hi {{name|there}}","goal":"Qualify leads"}).status_code,202)
        self.f.tick()
        self.assertEqual(self.client.delete(url).status_code,409)
        self.f.tick(True)
        cards=self.case.pending()
        self.assertEqual({p["body"] for p in cards},{"Hi Ava","Hi there"})
        self.assertEqual(self.client.delete(url).status_code,200)
        self.assertEqual(self.client.get(url).status_code,404)
        self.assertEqual(self.client.get(BASE).json(),[])
        self.assertEqual(self.f.decision(cards[0]).status_code,409)
        self.assertEqual(self.case.sent,[])
        with self.f.sessions() as db:
            self.assertIsNone(db.scalar(select(Recipient)))
            self.assertEqual(db.scalar(select(WhatsAppCustomer).where(WhatsAppCustomer.phone==PHONE[1:])).name,"Ava")

    def test_csv_remap_without_reupload_and_scoped_remove(self):
        url=self.upload("a.csv",b"Number,Full Name\n9876543210,Ava")
        self.assertEqual(self.client.get(url).json()["counts"],{"invalid":1})
        self.f.actor=ConnectorActor("two","reviewer","owner")
        self.assertEqual(self.client.delete(url).status_code,404)
        self.f.actor=ConnectorActor("one","reviewer","owner")
        self.assertEqual(self.client.post(url+"/mapping",json={"phone_column":"Number","local_india":True}).status_code,200)
        self.assertEqual(len(self.client.get(BASE).json()),1)
        self.assertEqual(self.client.get(url).json()["rows"][0]["phone"],"+919876543210")
        self.assertEqual(self.client.post(url+"/import").status_code,200)
        self.assertEqual(self.client.delete(url).status_code,200)
        self.assertEqual(self.case.sent,[])
        with self.f.sessions() as db:
            self.assertEqual(db.scalar(select(WhatsAppCustomer)).name,"Ava")
        url=self.upload("numbers.csv",b"Number\n12025550103")
        self.assertEqual(self.client.get(url).json()["counts"],{"valid":1})
        self.assertEqual(self.client.delete(url).status_code,200)

    def test_pondo_demo_and_timing_review_after_removal(self):
        self.case.start(goal="Book a PONDO demo")
        self.assertEqual(self.client.delete(self.case.url).status_code,200)
        self.case.due()
        self.assertEqual(self.case.pending(),[])
        self.f.inbound("Yes",phone=PHONE,mid="yes")
        self.assertIn("short demo",self.case.sent[-1][1])
        self.f.inbound("Tomorrow at 3 pm",phone=PHONE,mid="time")
        question,=self.client.get("/whatsapp/reviews/questions").json()
        self.assertEqual(question["request"],"Tomorrow at 3 pm")
        self.assertEqual(question["previous"],self.case.sent[-1][1])
        self.assertEqual(len(self.case.sent),2)

    def test_demo_price_needs_verified_answer(self):
        self.case.start(goal="Book a PONDO demo")
        self.f.inbound("How much does PONDO cost?",phone=PHONE)
        self.assertEqual(len(self.case.sent),1)
        self.assertEqual(len(self.client.get("/whatsapp/reviews/questions").json()),1)

    def test_approved_price_and_discount(self):
        from api.routes.knowledge import Publication,publish_many
        from core.types import TenantContext
        with self.f.sessions() as db:
            publish_many(Publication(entries=[{"question":"How much does PONDO cost?",
                "answer":"PONDO costs 4000 INR per month for the test plan."}],source="Synthetic offer",
                approved_for_customers=True,expires_at="2099-01-01T00:00:00Z"),
                TenantContext(tenant_id="one",roles=["owner"],user_id="test"),db)
        self.case.start(goal="Book a PONDO demo")
        self.f.inbound("Price?",phone=PHONE,mid="price")
        self.assertIn("4000 INR",self.case.sent[-1][1])
        self.f.inbound("Can you lower the price?",phone=PHONE,mid="discount")
        self.assertEqual(len(self.case.sent),2)
        self.assertEqual(len(self.client.get("/whatsapp/reviews/questions").json()),1)

    def test_no_housing_assumptions_for_general_business(self):
        url=self.upload("leads.csv",b"Name,Number\nAlex,12025550103")
        self.client.post(url+"/start",json={"goal":"Qualify leads","consent":True,"pattern":"Hello {{name}}"})
        self.f.tick()
        opening,=self.case.pending()
        self.assertEqual(self.f.decision(opening).status_code,200)
        self.f.inbound("Yes",phone=PHONE)
        self.assertIn("help",self.case.sent[-1][1])
        self.assertNotRegex(self.case.sent[-1][1],"property|home|budget|Pune")

    def test_stale_resume_cannot_reactivate_removed_upload(self):
        from unittest.mock import patch
        from fastapi import HTTPException
        from connectors.whatsapp import batches
        from db.whatsapp import Batch
        url = self.upload("pause.csv", b"Name,Number\nAva,12025550103")
        key = url.rsplit("/", 1)[-1]
        with self.f.sessions() as db:
            db.get(Batch, key).state = "paused"
            db.commit()
            stale = db.get(Batch, key)
            db.expunge(stale)
        self.assertEqual(self.client.delete(url).status_code, 200)
        # Reproduce a second worker completing its resume after deletion commits.
        with self.f.sessions() as db, patch.object(batches, "find", return_value=stale), patch.object(batches, "_ready"):
            with self.assertRaises(HTTPException) as error:
                batches.control(key, "resume", self.f.actor, db)
            self.assertEqual(error.exception.status_code, 409)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.case.sent, [])

    def test_buyers_are_not_implicitly_property_buyers(self):
        from connectors.whatsapp.campaigns import objective
        self.assertEqual(objective("Qualify buyers for our software"), "qualify")
        self.assertEqual(objective("Qualify home buyers"), "property")

    def test_result_questions_are_not_subscription_questions(self):
        from ai.business_sales import route
        from unittest.mock import patch
        with patch("application.knowledge.lookup") as lookup:
            for question in ("How many leads will I get?", "Kitne leads milenge?", "कितने ग्राहक मिलेंगे?"):
                with self.subTest(question=question):
                    self.assertEqual(route(question, "pondo_demo", {}, [], {}, "one", None), ("", {}))
            lookup.assert_not_called()
