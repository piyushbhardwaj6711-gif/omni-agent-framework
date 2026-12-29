"""Mock AI provider — regex / keyword-based intent extraction for V0 demo."""

from __future__ import annotations

import re
from typing import Any

from ai.price_parser import normalize_digits
from ai.provider import ai_provider_registry


class MockAIProvider:
    """Extracts structured intent from Hinglish / Hindi / English real-estate queries
    using pattern matching.  Good enough for a convincing demo without any
    external LLM dependency.
    """

    # --------------------------------------------------------------------- #
    # Location patterns                                                      #
    # --------------------------------------------------------------------- #

    _LOCATIONS: list[str] = [
        "Baner", "Wakad", "Hinjewadi", "Kharadi", "Viman Nagar",
        "Aundh", "Hadapsar", "Magarpatta", "Koregaon Park",
        "Pimple Saudagar", "Mahalunge", "Keshav Nagar", "Kondhwa",
    ]
    _LOCATION_ALIASES: dict[str, str] = {
        "बानेर": "Baner",
        "वाकड": "Wakad",
        "वाकड़": "Wakad",
        "हिंजवडी": "Hinjewadi",
        "हिंजवड़ी": "Hinjewadi",
        "खराडी": "Kharadi",
        "विमान नगर": "Viman Nagar",
        "औंध": "Aundh",
        "हडपसर": "Hadapsar",
        "मगरपट्टा": "Magarpatta",
        "कोरेगांव पार्क": "Koregaon Park",
        "पिंपले सौदागर": "Pimple Saudagar",
        "महालुंगे": "Mahalunge",
        "केशव नगर": "Keshav Nagar",
        "कोंढवा": "Kondhwa",
    }

    _LOCATION_RE = re.compile(
        "|".join(
            re.escape(loc)
            for loc in list(_LOCATIONS) + list(_LOCATION_ALIASES.keys())
        ),
        re.IGNORECASE,
    )

    # --------------------------------------------------------------------- #
    # BHK patterns — English + Hinglish + Hindi                              #
    # --------------------------------------------------------------------- #

    _BHK_MAP: dict[str, int] = {
        "ek": 1, "one": 1, "1": 1, "एक": 1,
        "do": 2, "two": 2, "2": 2, "दो": 2,
        "teen": 3, "three": 3, "3": 3, "तीन": 3,
        "chaar": 4, "four": 4, "4": 4, "चार": 4,
    }

    _BHK_RE = re.compile(
        r"(?:("
        + "|".join(re.escape(k) for k in _BHK_MAP.keys())
        + r")\s*(?:bhk|बीएचके))",
        re.IGNORECASE,
    )

    # --------------------------------------------------------------------- #
    # Budget patterns                                                        #
    # --------------------------------------------------------------------- #

    _BUDGET_RE = re.compile(
        r"(\d+(?:\.\d+)?)\s*(?:lakhs?|lacs?|l(?![a-z])|लाख(?![\u0900-\u097f]))",
        re.IGNORECASE,
    )
    _BUDGET_CR_RE = re.compile(
        r"(\d+(?:\.\d+)?)\s*(?:crores?|cr(?![a-z])|करोड़(?![\u0900-\u097f])|करोड(?![\u0900-\u097f]))",
        re.IGNORECASE,
    )

    # --------------------------------------------------------------------- #
    # Financing signals                                                      #
    # --------------------------------------------------------------------- #

    _FINANCE_KEYWORDS = re.compile(
        r"\b(loan|emi|finance|home\s*loan|homeloan)\b|(?:लोन|ईएमआई|किस्त|ब्याज|कर्ज|होम\s*लोन)",
        re.IGNORECASE,
    )

    # --------------------------------------------------------------------- #
    # Intent type signals                                                    #
    # --------------------------------------------------------------------- #

    _SITE_VISIT_KEYWORDS = re.compile(
        r"\b(visit|site\s*visit|dekhna|dekho|book\s*karo|schedule|appointment)\b|(?:विज़िट|विजिट|देखना|अपॉइंटमेंट)",
        re.IGNORECASE,
    )

    _EMI_KEYWORDS = re.compile(
        r"\b(emi|loan|finance|afford|home\s*loan|installment|kist)\b|(?:लोन|ईएमआई|किस्त|ब्याज|कर्ज|होम\s*लोन)",
        re.IGNORECASE,
    )

    _SEARCH_KEYWORDS = re.compile(
        r"\b(property|flat|apartment|ghar|chahiye|chahie|dikhao|khareedna|kharidna|dhundh|search|buy|purchase|dekhna|options|available)\b|"
        r"(?:प्रॉपर्टी|फ्लैट|घर|चाहिए|दिखाओ|खरीदना)",
        re.IGNORECASE,
    )

    # ===================================================================== #
    # Public API                                                             #
    # ===================================================================== #

    _NEGATED_CLAUSE_RE = re.compile(
        r"\b(?:not|no(?!\s+(?:brokerage|hidden|deposit|commission|maintenance|extra|gst|loan|emi)\b)|"
        r"don['’]?t|dont|do\s+not|never|earlier|previously|used\s+to|nahi|no\s+longer|anymore|"
        r"cancel|skip|avoid|exclude|without)\b|"
        r"(?<![\u0900-\u097fA-Za-z])(?:नहीं|मत|पहले|बल्कि)(?![\u0900-\u097fA-Za-z])",
        re.IGNORECASE,
    )
    _LIVE_BANK_RATE_RE = re.compile(
        r"\b(?:sbi|hdfc|icici|axis|kotak|bob|pnb|canara|lic\s*hfl|bajaj|bank)\b.{0,45}\b(?:rate|rates|interest)\b",
        re.IGNORECASE,
    )
    _TRANSITION_RE = re.compile(
        r"\b(?:change|switch|update|move|moved)\b.{0,30}\bfrom\b.+?\bto\s+(.+)",
        re.IGNORECASE,
    )
    _REJECTION_LEAD_RE = re.compile(
        r"^\s*(?:wait|no\s+way|nope|no|nahi|sorry|actually|instead|never\s*mind|नहीं|रुको|बल्कि)\b",
        re.IGNORECASE,
    )

    def _positive_preference_text(self, text: str) -> str:
        """Keep positively asserted clauses, discarding negated or former preferences."""
        norm = normalize_digits(text)
        loc_alt = "|".join(
            re.escape(loc)
            for loc in list(self._LOCATIONS) + list(self._LOCATION_ALIASES.keys())
        )
        # First detect question-then-rejection pivots like "1.1 Cr? Wait, 95L max"
        q_parts = [p.strip() for p in re.split(r"(\?)", norm) if p and p.strip()]
        filtered_q: list[str] = []
        i = 0
        while i < len(q_parts):
            seg = q_parts[i]
            if seg == "?" and filtered_q:
                nxt = q_parts[i + 1] if i + 1 < len(q_parts) else ""
                if nxt and self._REJECTION_LEAD_RE.search(nxt):
                    filtered_q.pop()
                    # Drop leading pivot word ("Wait,", "No way,") from nxt
                    nxt_clean = re.sub(
                        r"^\s*(?:wait|no\s+way|nope|no|nahi|sorry|actually|instead|नहीं|रुको|बल्कि)\b[\s,:\-]*",
                        "",
                        nxt,
                        flags=re.IGNORECASE,
                    ).strip()
                    if nxt_clean:
                        filtered_q.append(nxt_clean)
                    i += 2
                    continue
                i += 1
                continue
            filtered_q.append(seg)
            i += 1
        norm = ". ".join(filtered_q)

        # Split on sentence punctuation, negation/correction pivots, and comma before affirmative goals or specs
        clauses = [
            c.strip()
            for c in re.split(
                rf"(?<!\d)[.!;\u0964]|\.(?!\d)|"
                rf",(?=\s*(?:not\b|no\b|don['’]?t\b|do\s+not\b|but\b|instead\b|actually\b|now\b|ab\b|अब(?![\u0900-\u097f])|"
                rf"rather\b|prefer\b|my\b|want\b|need\b|give\s+me\b|looking\s+for\b|show(?:\s+me)?\b|chahiye\b|चाहिए|"
                rf"i\s+(?:want|need|prefer|am\s+looking)\b|"
                rf"\d+\s*(?:bhk|बीएचके)|\d+(?:\.\d+)?\s*(?:lakhs?|lacs?|crores?|cr(?![a-z])|l(?![a-z])|लाख|करोड़|करोड)|{loc_alt}))|"
                rf"\b(?:but|instead(?:\s+of)?|actually|rather(?:\s+than)?|lekin|magar)\b|"
                rf"(?:नहीं\s*,|लेकिन|मगर|बल्कि)",
                norm,
                flags=re.IGNORECASE,
            )
            if c and c.strip()
        ]
        positive_parts: list[str] = []
        from ai.whatsapp_voice import PRICE_OBJECTION, COMPARISON
        for clause in clauses:
            # Quoted or rejected numbers are not buyer preferences.
            if PRICE_OBJECTION.search(clause) or COMPARISON.search(clause):
                continue
            trans = self._TRANSITION_RE.search(clause)
            if trans:
                positive_parts.append(trans.group(1).strip())
                continue
            if self._NEGATED_CLAUSE_RE.search(clause):
                # Keep trailing affirmative part introduced by "now", "ab", "want", "need", "give me", "show"
                tail = re.split(
                    r"\b(?:now|ab|i\s+(?:want|need|prefer)|give\s+me|want|need|show\s+me|show|prefer)\b|(?:अब|बल्कि)",
                    clause,
                    maxsplit=1,
                    flags=re.I,
                )
                if len(tail) == 2 and tail[1].strip() and not self._NEGATED_CLAUSE_RE.search(tail[1]):
                    positive_parts.append(tail[1].strip())
                continue
            if re.match(r"^\s*no\s+(?:brokerage|hidden|deposit|commission|maintenance|extra|gst)\b", clause, re.I):
                positive_parts.append(clause)
                continue
            if re.search(rf"\bno\s+(?:{loc_alt}|\d\s*(?:bhk|बीएचके)|\d+(?:\.\d+)?\s*(?:lakhs?|lacs?|crores?|cr|l\b|लाख|करोड़|करोड))", clause, re.I):
                continue
            positive_parts.append(clause)
        return ". ".join(positive_parts)

    def _extract_budget_lakhs(self, text: str) -> float | None:
        norm = normalize_digits(text)
        candidates: list[tuple[int, float]] = []
        for m in self._BUDGET_CR_RE.finditer(norm):
            candidates.append((m.end(), round(float(m.group(1)) * 100, 2)))
        for m in self._BUDGET_RE.finditer(norm):
            candidates.append((m.end(), round(float(m.group(1)), 2)))
        if not candidates:
            return None
        candidates.sort(key=lambda item: item[0])
        return candidates[-1][1]

    def extract_intent(self, text: str, context: dict[str, Any]) -> dict[str, Any]:
        """Parse *text* and return a structured intent dictionary."""
        norm_text = normalize_digits(text)
        preference = self._positive_preference_text(norm_text)
        # Use the last positive clause match across English/Hinglish/Devanagari locations.
        loc_matches = list(self._LOCATION_RE.finditer(preference))
        location: str | None = None
        if loc_matches:
            raw_loc = loc_matches[-1].group(0)
            location = self._LOCATION_ALIASES.get(raw_loc, raw_loc.title())

        # --- BHK ---
        bhk: int | None = None
        bhk_matches = list(self._BHK_RE.finditer(preference))
        if bhk_matches:
            raw = bhk_matches[-1].group(1).lower()
            bhk = self._BHK_MAP.get(raw)

        # --- budget (lakhs) ---
        # Loan amounts are not property budgets. An explicit budget clause can
        # still coexist with a request for financing.
        finance = self._EMI_KEYWORDS.search(norm_text)
        budget_text = preference
        if finance:
            sentences = re.split(r"(?<!\d)[.!?;]|\.(?!\d)|,(?!\d)|\band\b|और", preference, flags=re.I)
            budget_text = " ".join(
                c for c in sentences
                if re.search(r"\bbudget\b|बजट", c, re.I) and not self._EMI_KEYWORDS.search(c)
            )
        budget_lakhs = self._extract_budget_lakhs(budget_text)

        # --- financing ---
        financing = None
        if re.search(r"\b(?:no (?:home )?loan|no financing|cash buyer|self[- ]funded|loan (?:nahi|nhi)|don['’]?t need (?:a )?loan)\b|लोन नहीं", norm_text, re.I):
            financing = False
        elif re.search(r"\b(?:loan (?:lagega|chahiye|required|needed)|need (?:a |an )?(?:home )?loan|need financing|pre[- ]approved)\b|लोन चाहिए", norm_text, re.I):
            financing = True

        # --- intent type ---
        is_bank_rate_q = bool(self._LIVE_BANK_RATE_RE.search(norm_text) and not re.search(r"\b(?:emi|installment|kist)\b|ईएमआई|किस्त", norm_text, re.I))
        is_general_policy_q = bool(
            re.search(
                r"\b(?:sales\s+office|office\s+hours|opening\s+hours|timings?|closing\s+time|"
                r"open\s+(?:tomorrow|today|now|on\s+\w+|at\s+\d)|discount|waiver|concession|chhoot|chhut|"
                r"maharera|rera\b.{0,30}\b(?:valid|active|status|check|verify)|possession\s+(?:date|timeline|when))\b|"
                r"(?:ऑफिस|खुला|बजे\s+खुलता|छूट|डिस्काउंट|महारेरा|रेरा|पज़ेशन|पजेशन|हैंडओवर)",
                norm_text,
                re.I,
            )
            and not re.search(r"\b(?:find|search|show\s+me|options?|listings?|dikhao|batao)\b", norm_text, re.I)
        )
        if self._SITE_VISIT_KEYWORDS.search(norm_text) and not self._EMI_KEYWORDS.search(norm_text):
            intent_type = "SITE_VISIT"
        elif is_bank_rate_q or is_general_policy_q:
            intent_type = "GENERAL"
        elif finance and (re.search(r"\b(?:emi|installment|kist)\b|ईएमआई|किस्त", norm_text, re.I) or not self._SEARCH_KEYWORDS.search(norm_text)):
            intent_type = "EMI_INQUIRY"
        elif self._SEARCH_KEYWORDS.search(norm_text) or location or bhk or budget_lakhs:
            intent_type = "PROPERTY_SEARCH"
        else:
            intent_type = "GENERAL"

        return {
            "intent_type": intent_type,
            "location": location,
            "bhk": bhk,
            "budget_lakhs": budget_lakhs,
            "financing": financing,
            "raw_text": text,
        }

    def generate_response(self, prompt: str, context: dict[str, Any]) -> str:
        """Template-based response generation (not heavily used in V0)."""
        return (
            "Main aapki madad karne ke liye taiyaar hoon! "
            "Kya aap mujhe apni requirements bata sakte hain — location, budget, BHK?"
        )

    def embed_text(self, text: str) -> list[float]:
        """Return a dummy 128-d embedding vector (placeholder for V0)."""
        import hashlib

        digest = hashlib.sha256(text.encode()).digest()
        return [b / 255.0 for b in digest[:128]]  # deterministic, 128 dims


# ---------------------------------------------------------------------------
# Auto-register on import
# ---------------------------------------------------------------------------

_mock_provider = MockAIProvider()
ai_provider_registry.register("mock", _mock_provider)
