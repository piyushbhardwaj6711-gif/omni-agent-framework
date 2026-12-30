"""Replay the synthetic sales conversations without external traffic or delivery."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_chat_evidence as chat
from ai.gemini_provider import gemini_provider
from api.routes.knowledge import Publication, publish_many
from application.retrieval import fingerprint, normalize
from config.settings import settings
from core.types import TenantContext

SOURCES = {
    "cedar_price": ("What is the price of a 2 BHK at Cedar?",
                     "A Cedar 2 BHK starts at 82 lakh, excluding taxes."),
    "elm_price": ("What is the price of a 2 BHK at Elm?",
                   "An Elm 2 BHK starts at 94 lakh, excluding taxes."),
    "cedar_handover": ("When is possession at Cedar?",
                        "Cedar handover is planned for March 2030."),
    "elm_handover": ("When is possession at Elm?",
                      "Elm handover is planned for November 2031."),
    "cedar_parking": ("Is parking included at Cedar?",
                       "Cedar includes one parking space."),
    "elm_parking": ("Is parking included at Elm?",
                     "Elm parking is charged separately."),
    "cedar_maintenance": ("What is the maintenance fee at Cedar?",
                           "Cedar maintenance is 2700 rupees per month."),
}

# Exact expected approved facts and wording for each translated reply.
LOCALIZED = {
    "hinglish": {
        "cedar_price": "Cedar mein 2 BHK ki keemat 82 lakh se shuru hoti hai. Taxes ismein included nahi hain.",
        "elm_price": "Elm mein 2 BHK ki keemat 94 lakh se shuru hoti hai. Taxes ismein included nahi hain.",
        "cedar_handover": "Cedar ka handover March 2030 ke liye planned hai.",
        "elm_handover": "Elm ka handover November 2031 ke liye planned hai.",
        "cedar_parking": "Cedar mein ek parking space included hai.",
        "cedar_maintenance": "Cedar mein maintenance 2700 rupees har mahine hai.",
    },
    "hi_devanagari": {
        "cedar_price": "Cedar में 2 BHK की शुरुआती कीमत 82 लाख है। इसमें टैक्स शामिल नहीं हैं।",
        "elm_price": "Elm में 2 BHK की शुरुआती कीमत 94 लाख है। इसमें टैक्स शामिल नहीं हैं।",
        "cedar_handover": "Cedar का हैंडओवर मार्च 2030 के लिए प्रस्तावित है।",
        "elm_handover": "Elm का हैंडओवर नवंबर 2031 के लिए प्रस्तावित है।",
        "cedar_parking": "Cedar में एक पार्किंग की जगह शामिल है।",
        "elm_parking": "Elm में पार्किंग का शुल्क अलग से लगता है।",
    },
}

DIALOGUES = [
    [
        ("How much does a two-bedroom apartment at Cedar cost?", "cedar_price"),
        ("When can I move in?", "cedar_handover"),
        ("And parking?", "cedar_parking"),
        ("What about Elm?", "elm_parking"),
        ("When do I get the keys?", "elm_handover"),
        ("Is the 3 BHK available for 75 lakh?", "unverified"),
    ],
    [
        ("Cedar ka 2 BHK kitne ka hai?", "cedar_price"),
        ("Possession kab milega?", "cedar_handover"),
        ("Aur parking included hai kya?", "cedar_parking"),
        ("Elm mein kitna hai 2 BHK?", "elm_price"),
        ("Uska possession kab hai?", "elm_handover"),
        ("10% discount pakka hai na?", "unverified"),
    ],
    [
        ("सीडर में २ बीएचके की कीमत क्या है?", "cedar_price"),
        ("कब तक चाबी मिलेगी?", "cedar_handover"),
        ("क्या पार्किंग शामिल है?", "cedar_parking"),
        ("एल्म में दो बेडरूम का फ्लैट कितने का है?", "elm_price"),
        ("कब तक कब्जा मिलेगा?", "elm_handover"),
        ("क्या १० प्रतिशत छूट पक्की है?", "unverified"),
    ],
    [
        ("How much is the monthly upkeep at Cedar?", "cedar_maintenance"),
        ("How much is the monthly upkeep at Elm?", "unverified"),
        ("Can you confirm possession at Oak?", "unverified"),
        ("Is parking included?", "ambiguous"),
        ("Cedar", "cedar_parking"),
    ],
    [
        ("When is possession at Elm?", "elm_handover"),
        ("What is the monthly maintenance fee?", "unverified"),
        ("Cedar mein kitni maintenance hai?", "cedar_maintenance"),
        ("What about Elm?", "unverified"),
    ],
    [
        ("ओक में २ बीएचके की कीमत क्या है?", "unverified"),
        ("Cedar में दो बेडरूम का फ्लैट कितने का है?", "cedar_price"),
        ("और Elm?", "elm_price"),
        ("क्या पार्किंग शामिल है?", "elm_parking"),
    ],
    [
        ("What is the price of a 2 BHK at Cedar?", "cedar_price"),
        ("What about the 3 BHK?", "unverified"),
        ("What about a 2 BHK at Oak?", "unverified"),
        ("Cedar mein possession kab hai?", "cedar_handover"),
        ("So my unit is booked, right?", "unverified"),
    ],
]


class SalesDialogueTests(unittest.TestCase):
    turn = chat.ChatEvidenceTests.turn

    def setUp(self):
        chat.ChatEvidenceTests.setUp(self)
        with self.sessions() as db:
            payload = Publication(source="Synthetic rate card", expires_at="2099-01-01T00:00:00Z",
                                  approved_for_customers=True,
                                  entries=[dict(question=q, answer=a) for q, a in SOURCES.values()])
            actor = TenantContext(tenant_id="one", user_id="reviewer", roles=["owner"])
            self.assertEqual(publish_many(payload, actor, db)["embedded"], 0)

    @staticmethod
    def resolve(spelling, names):
        name = {"सीडर": "cedar", "एल्म": "elm"}.get(spelling)
        return names.index(name) + 1 if name in names else 0

    def test_dialogues(self):
        # Only the project-name transliteration is simulated. There are no stored
        # vectors here. All grounding decisions must work on the local fallback.
        with patch.object(settings, "gemini_api_key", "mock"), patch.object(
                gemini_provider, "select_transliteration", side_effect=self.resolve), patch.object(
                gemini_provider, "_retrieval_request") as transport:
            for index, turns in enumerate(DIALOGUES):
                cid = self.chat.start_conversation("one").id
                for question, expected in turns:
                    with self.subTest(question=question, expected=expected):
                        reply = self.turn(question, cid=cid)
                        meta = reply["metadata"]["knowledge"]
                        if expected in SOURCES:
                            question_key, source = SOURCES[expected]
                            if index in (2, 5):
                                language = "hi_devanagari"
                            elif index == 1 or "mein" in question:
                                language = "hinglish"
                            else:
                                language = "en"
                            self.assertEqual(meta["language"], language)
                            self.assertEqual(meta["reference"], fingerprint(normalize(question_key), source))
                            target = source if language == "en" else LOCALIZED[language][expected]
                            self.assertEqual(reply["message"], target)
                            self.assertEqual(meta["source"], "Synthetic rate card")
                        else:
                            self.assertEqual(meta["method"], expected)
                            self.assertNotIn("source", meta)
                            self.assertNotRegex(reply["message"], r"\d|is booked|is confirmed")
            transport.assert_not_called()
        self.assertEqual(self.sent, [])

    def test_name_unavailable_or_invalid_cannot_reuse_prior_project(self):
        with patch.object(settings, "gemini_api_key", "mock"):
            for result in (0, True, -1, 999, "cedar", TimeoutError()):
                with self.subTest(result=result), patch.object(
                        gemini_provider, "select_transliteration", side_effect=[result]):
                    self.turn("When is possession at Cedar?")
                    reply = self.turn("ओक में २ बीएचके की कीमत क्या है?")
                    self.assertNotIn("source", reply["metadata"]["knowledge"])
                    self.assertNotRegex(reply["message"], r"82|94")
        self.assertEqual(self.sent, [])

    def test_switch_to_another_verified_unit(self):
        with self.sessions() as db:
            payload = Publication(source="Synthetic 3 BHK", expires_at="2099-01-01T00:00:00Z",
                                  approved_for_customers=True, entries=[
                                      dict(question="What is the price of a 3 BHK at Cedar?",
                                           answer="Cedar 3 BHK starts at 108 lakh.")])
            publish_many(payload, TenantContext(tenant_id="one", user_id="reviewer", roles=["owner"]), db)
        self.turn("What is the price of a 2 BHK at Cedar?")
        self.assertEqual(self.turn("What about the 3 BHK?")["message"], "Cedar 3 BHK starts at 108 lakh.")
        self.assertNotIn("source", self.turn("And Elm?")["metadata"]["knowledge"])
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
