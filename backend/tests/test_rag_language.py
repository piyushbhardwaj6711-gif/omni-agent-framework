"""Grounded language rendering, simulated provider failures and isolated chat history."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_chat_evidence as chat
import test_whatsapp_batches as wa
from ai.gemini_provider import gemini_provider as gem
from ai.whatsapp_voice import style
from api.routes.knowledge import Publication, publish_many
from application.answer_language import render
from application.conversation_service import ConversationService
from application.retrieval import normalize
from config.settings import settings
from core.types import TenantContext
from db.base import utcnow
from db.models import BusinessAnswer

REFUND = "Elm refunds the deposit only if you cancel within 7 days. The processing fee is non-refundable."
ENTRANCE = "The visitor entrance at Birch is next to the garden."
QUESTION = "Birch mein visitor entrance kahan hai?"
HINGLISH = "Birch mein visitor entrance garden ke bilkul paas hai."
APPROVALS = [
    ("When is possession at Cedar?", "Cedar handover is planned for March 2030."),
    ("When is possession at Elm?", "Elm handover is planned for June 2031."),
    ("Does Cedar include parking?", "Cedar includes one parking space."),
    ("Does Elm include parking?", "Elm parking is charged separately."),
    (QUESTION, ENTRANCE),
]


def publish(test):
    with test.sessions() as db:
        payload = Publication(source="Internal synthetic notes", expires_at="2099-01-01T00:00:00Z",
                              approved_for_customers=True,
                              entries=[dict(question=q, answer=a) for q, a in APPROVALS])
        publish_many(payload, TenantContext(tenant_id="one", user_id="tester", roles=["owner"]), db)


class LanguageTests(unittest.TestCase):
    def test_deadline_and_nonrefundable_processing_fee(self):
        self.assertEqual(render(REFUND, style("क्या जमा राशि वापस मिलेगी?"))[0],
                         "Elm में जमा राशि तभी वापस मिलती है जब आप 7 दिन के भीतर रद्द करते हैं। प्रोसेसिंग शुल्क वापस नहीं मिलता।")
        self.assertEqual(render(REFUND, style("Refund kab milega?"))[0],
                         "Elm mein deposit tabhi wapas milta hai jab aap 7 days ke andar cancel karte hain. Processing fee refund nahi hoti.")
        other = REFUND.replace("Elm", "Lake Park").replace("7 days", "48 hours")
        self.assertIn("Lake Park में जमा राशि तभी वापस मिलती है जब आप 48 घंटे के भीतर", render(other, style("कब?"))[0])

    def test_lost_object_swapped_fee_or_invented_amount_never_released(self):
        # Deliberately make the semantic judge too permissive. Code must still reject these.
        text = REFUND.replace("Elm refunds", "Elm normally refunds")
        drafts = [
            "[[F0]] रिफंड तभी मिलता है जब आप [[F1]] दिनों के भीतर कैंसल करते हैं। प्रोसेसिंग फीस वापस नहीं की जाती है।",
            "[[F0]] प्रोसेसिंग फीस तभी वापस मिलती है जब आप [[F1]] दिनों के भीतर रद्द करते हैं। जमा राशि वापस नहीं मिलती।",
            "[[F0]] में जमा राशि तभी वापस मिलती है जब आप [[F1]] दिनों के भीतर रद्द करते हैं। प्रोसेसिंग फीस वापस मिलती है।",
            "[[F0]] में 25% छूट है।", "[[F1]] [[F0]]", "[[F0]] [[F0]] [[F1]]",
        ]
        with patch.object(settings, "gemini_api_key", "mock"), patch.object(
                gem, "verify_translation", return_value=True) as judge:
            for draft in drafts:
                with self.subTest(draft=draft), patch.object(gem, "translate_passage", return_value=draft):
                    answer, method, _ = render(text, style("कब?"))
                    self.assertEqual(method, "original_fallback")
                    self.assertTrue(answer.endswith(text))
            judge.assert_not_called()

    def test_model_guard_and_outage(self):
        draft = HINGLISH.replace("Birch", "[[F0]]")
        with patch.object(settings, "gemini_api_key", "mock"), patch.object(
                gem, "translate_passage", return_value=draft) as translate:
            with patch.object(gem, "verify_translation", return_value=True) as judge:
                self.assertEqual(render(ENTRANCE, style(QUESTION)), (HINGLISH, "checked_translation", "hinglish"))
                judge.assert_called_once()
                self.assertNotIn("Birch", translate.call_args.args[0])
                self.assertNotIn(QUESTION, str(translate.call_args))
            for result in [False, TimeoutError()]:
                with patch.object(gem, "verify_translation", side_effect=[result]):
                    reply, method, _ = render(ENTRANCE, style(QUESTION))
                    self.assertEqual(method, "original_fallback")
                    self.assertTrue(reply.endswith(ENTRANCE))

    def test_plain_source_does_not_invite_made_up_markers(self):
        source = "क्लब की सदस्यता में स्विमिंग पूल और जिम शामिल हैं।"
        draft = "The club membership includes the swimming pool and the gym."
        def response(text):
            return {"candidates": [{"content": {"parts": [{"text": text}]}}]}
        with patch.object(settings, "gemini_api_key", "mock"), patch.object(
                gem, "_retrieval_request", side_effect=[
                    response(draft + " [[F0]]"), response(draft), response("1")]) as api:
            self.assertEqual(render(source, style("What is covered?"))[1], "original_fallback")
            self.assertEqual(render(source, style("What is covered?")), (draft, "checked_translation", "en"))
            self.assertNotIn("[[F0]]", str(api.call_args_list[0]))
            self.assertEqual(api.call_count, 3)

    def test_prices_keep_tax_direction_and_tone(self):
        base = "A Harbour 2 BHK starts at 81.5 lakh, including taxes."
        self.assertEqual(render(base, style("कृपया कीमत बताइए"))[0],
                         "जी, Harbour में 2 BHK की शुरुआती कीमत 81.5 लाख है। इसमें टैक्स शामिल हैं।")
        self.assertIn("Taxes ismein included nahi hain.", render(
            base.replace("including", "excluding"), style("Kitna hai?"))[0])
        self.assertEqual(render(base, style("Price ASAP!"))[0], base)
        self.assertEqual(render(base, style("I'm worried about taxes"))[0], "I understand your concern. " + base)


class ThreadTests(unittest.TestCase):
    turn = chat.ChatEvidenceTests.turn

    def setUp(self):
        chat.ChatEvidenceTests.setUp(self)
        publish(self)

    def test_reload_and_language_switch(self):
        self.assertIn("मार्च 2030", self.turn("Cedar में कब्जा कब मिलेगा?")["message"])
        self.sessions.kw["bind"].dispose()
        restarted = ConversationService()
        self.assertEqual(self.turn("Parking?", chat=restarted)["message"], "Cedar में एक पार्किंग की जगह शामिल है।")
        self.assertEqual(self.turn("What about Elm?", chat=restarted)["message"], "Elm parking is charged separately.")
        self.assertEqual(self.turn("Aur possession?", chat=restarted)["message"],
                         "Elm ka handover June 2031 ke liye planned hai.")
        self.assertEqual(self.sent, [])

    def test_withdrawal_during_translation(self):
        def withdraw(*args):
            with self.sessions() as db:
                db.get(BusinessAnswer, ("one", normalize(QUESTION))).expires_at = utcnow()
                db.commit()
            return HINGLISH.replace("Birch", "[[F0]]")
        with patch.object(settings, "gemini_api_key", "mock"), patch.object(
                gem, "translate_passage", side_effect=withdraw) as trans, patch.object(
                gem, "verify_translation", return_value=True):
            answer = self.turn(QUESTION)
            trans.assert_called_once()
            self.assertTrue(answer["metadata"]["knowledge"]["expired"])
            self.assertNotIn("Birch", answer["message"])


class MockWhatsAppThread(unittest.TestCase):
    setUp = wa.DeliveryTests.setUp
    personal = wa.DeliveryTests.personal
    inbound = wa.DeliveryTests.inbound

    def test_localized_reference_and_stop(self):
        self.personal()
        publish(self)
        self.inbound("Elm mein possession kab hai?", mid="lang1")
        self.inbound("Parking?", mid="lang2")
        self.inbound("STOP", mid="lang3")
        self.assertEqual([msg for _, msg in self.sent], [
            "Elm ka handover June 2031 ke liye planned hai.",
            "Elm mein parking ka charge alag se lagta hai.",
        ])


if __name__ == "__main__":
    unittest.main()
