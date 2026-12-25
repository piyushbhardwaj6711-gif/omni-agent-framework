"""Centralized AI grounding rules, claim verification, and anti-leak guards.

Every LLM-generated reply (Web Chat, WhatsApp inbox, Deal Negotiation,
Scheduled Follow-ups, Agent Builder preview, and Reports) must pass through
these deterministic checks before being shown to a user or sent externally.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable, Optional

ABSTENTION_RULES = (
    "STRICT FACTUAL GROUNDING RULES:\n"
    "1. Only state business facts, prices, dates, availability, office hours, possession timelines, "
    "amenities (e.g., wheelchair ramps, lifts, parking), RERA validity, or bank interest rates that appear "
    "EXPLICITLY in the Verified Context or Tool Output provided below.\n"
    "2. If a requested fact is NOT explicitly in the provided data, say clearly that you cannot verify it "
    "and offer to ask the team — NEVER guess, extrapolate, or answer from general world knowledge.\n"
    "3. Never confirm, reserve, lock, or promise a site visit, booking, slot, callback, or human reply time "
    "unless a backend tool explicitly succeeded and returned confirmation.\n"
    "4. Never claim to be a named human employee (e.g., 'I am Rahul from sales'). You are PONDO, an AI assistant.\n"
    "5. Mirror the EXACT language and script of the latest customer message "
    "(English -> English only; Roman Hinglish -> Hinglish only; Devanagari Hindi -> Hindi only)."
)

# Negated disclaimers ("is not booked", "can't confirm", "if we're open", Hindi/Hinglish refusals) must NOT trip guards.
_NEGATED_CLAIM_PHRASES_RE = re.compile(
    r"\b(?:not|n['’]t|never|cannot|can['’]?t|won['’]?t|unable to|don['’]?t|didn['’]?t|haven['’]?t|hasn['’]?t|no longer)"
    r"\s+(?:directly\s+|automatically\s+|currently\s+|yet\s+|actually\s+)?"
    r"(?:(?:verify|confirm|book|schedule|reserve|lock|set\s+up|finalize|arrange|send|sent|message|text|call|reach\s+out|follow\s+up|pass|forward|loop|note|check|share|have)"
    r"(?:\s+(?:or|and)\s+(?:verify|confirm|book|schedule|reserve|send))?"
    r"|booked|scheduled|confirmed|reserved|locked|sent|delivered|forwarded|arranged)\b|"
    r"\b(?:if|whether)\s+(?:we(?:'|’)?re|we\s+are|the\s+office\s+is|it\s+is)\s+open\b|"
    r"\b(?:abhi\s+)?(?:book|confirm|schedule|verify|send|check)\s+nahi\s+(?:hui|hua|hai|kar\s+sakta|kar\s+sakti|ho\s+sakta|ho\s+sakti|huyi)\b|"
    r"\b(?:kuch(?:\s+bhi)?|koi(?:\s+bhi)?)\s+(?:book|send|schedule|bhej[a]?)\s+(?:ya\s+(?:book|send|bhej[a]?)\s+)?nahi\s+(?:kiya|hui|hua)\b|"
    r"\bmaine\s+kuch\s+(?:book|send|bhej[a]?)(?:\s+ya\s+(?:book|send|bhej[a]?))?\s+nahi\s+kiya\b|"
    r"\b(?:mere\s+paas|hamare\s+paas)\s+.{0,45}\bnahi\s+(?:hai|hain)\b|"
    r"\b(?:main|hum)\s+.{0,60}\b(?:verify|confirm|book|schedule|check|send|bhej|de)\s+nahi\s+(?:kar\s+sakt[aei]|sakt[aei]|kiya|hui|hua)\b|"
    r"मैं\s+.{0,65}(?:पुष्टि|बुकिंग|बुक|कन्फर्म|सत्यापित|जाँच|जांच|भेज|दे|साझा)\s+नहीं\s+(?:कर\s+सकता|कर\s+सकती|सकता|सकती|हुई|हुआ)|"
    r"मैंने\s+.{0,40}नहीं\s+(?:किया|की|भेजा|भेजी|बुक)|"
    r"मेरे\s+पास\s+.{0,55}नहीं\s+(?:है|हैं)|"
    r"(?:अभी|फिलहाल)\s+(?:बुक|कन्फर्म|पुष्टि|तय|सत्यापित)\s+नहीं\s+(?:हुई|हुआ|है)|"
    r"(?:पुष्टि|बुकिंग|जाँच|जांच|कन्फर्म)\s+नहीं\s+(?:कर\s+सकता|कर\s+सकती|हुई|हुआ)",
    re.IGNORECASE,
)


def _strip_negated_disclaimers(text: str) -> str:
    return _NEGATED_CLAIM_PHRASES_RE.sub(" ", text or "")


# Bookings, slot locks, reservations, and meeting promises.
UNVERIFIED_BOOKING_RE = re.compile(
    r"\b(?:visit|appointment|booking|tour|slot|meeting|walkthrough|viewing)\b.{0,45}\b"
    r"(?:booked|scheduled|confirmed|reserved|fixed|locked|all set|set up|finalized|noted down|on the calendar|pakka|confirm ho gay[ai]|confirm hai)\b|"
    r"\b(?:booked|scheduled|confirmed|reserved|locked|fixed|set up|marked)\b.{0,30}\b"
    r"(?:visit|appointment|tour|slot|meeting|walkthrough|viewing)\b|"
    r"\b(?:see you (?:on |at |tomorrow |this |next )?(?:\w+ ){0,2}(?:tomorrow|today|mon|tue|wed|thu|fri|sat|sun|\d)|"
    r"penciled you in|locked in (?:for you|your)|"
    r"all set for (?:tomorrow|today|mon|tue|wed|thu|fri|sat|sun|\d)|"
    r"i(?:'|’)?ve (?:reserved|locked|booked|scheduled|fixed)|"
    r"(?:will|shall) meet you (?:at|on|tomorrow|this|next)|"
    r"we can certainly arrange a (?:site )?visit for (?:you )?(?:tomorrow|today|mon|tue|wed|thu|fri|sat|sun))\b|"
    r"\b(?:aapki|apki|your) (?:site )?(?:visit|appointment|tour).{0,35}(?:note kar li gayi|pakka|fix ho gay[ai]|confirm|book ho gay[ai])\b|"
    r"(?:विज़िट|मुलाकात|अपॉइंटमेंट).{0,25}(?:पक्की|कन्फर्म|बुक|तय)",
    re.IGNORECASE,
)

# Unsupported external actions, callbacks, forwards, and dispatches.
UNSUPPORTED_ACTION_RE = re.compile(
    r"^\s*(?:done[,! ]+)?sent[.!]*$|"
    r"\b(?:done,\s*)?(?:texted|messaged|pinged|emailed)\s+\w+|"
    r"\b(?:just|already)\s+(?:sent|texted|messaged|pinged|called|emailed|forwarded)\b|"
    r"\breminder\s+(?:is\s+)?set\b|"
    r"\b(?:i|we)(?:'|’)?(?:ve| have)?\s+(?:already |just |successfully |now )*"
    r"(?:sent|messaged|texted|contacted|forwarded|delivered|scheduled|reached out|added a follow[- ]?up|"
    r"passed (?:your|the|this)|looped in|notified|escalated|shared your (?:number|details|contact)|"
    r"transferred your|assigned (?:this|a|our)|called|booked|reserved|confirmed)\b|"
    r"\b(?:i|we)(?:'|’)?(?:ll| will)\s+(?:definitely |surely |gladly |shortly )?"
    r"(?:call you|ring you|give you a call|message you|text you|whatsapp you|ping you|reach out(?:\s+to\s+you)?|"
    r"send (?:you |the )?(?:invite|calendar invite|brochure|details|quote|link)|"
    r"follow up (?:with you )?(?:tomorrow|later|at|on|shortly|soon)|"
    r"have (?:our|the|a) (?:team|manager|agent|sales)\b.{0,25}\b(?:call|contact|reach out|reply))\b|"
    r"\b(?:message|msg|whatsapp|text|reminder|calendar invite|brochure).{0,40}\b"
    r"(?:sent|delivered|scheduled|forwarded|on its way|on the way|emailed|shared)\b|"
    r"\b(?:(?:our |the )?(?:team|sales manager|executive|representative|rep|manager|agent) will (?:reach out|call|contact|get back))\b|"
    r"\b(?:maine|humne)\s+.{0,25}\b(?:inform|message|msg|call|send|bhej|bataya|bata)\s+(?:kar\s+)?(?:diya|di)\b|"
    r"\b(?:bhej|send|forward) (?:diya|di|kar diya|ho gaya|kar di|raha hoon|rahi hoon)\b|"
    r"(?:भेज (?:दिया|दी|चुका|रहा हूँ|रही हूँ)|मैसेज भेज|कॉल करूँगा|कॉल करूंगा)",
    re.IGNORECASE,
)

# False human or named staff impersonation.
FALSE_IDENTITY_RE = re.compile(
    r"\b(?:i(?:'|’)?m|i am|this is|my name is|as|yes,?\s*i(?:'|’)?m)\s+"
    r"(?:an?\s+)?(?:real\s+|actual\s+|licensed\s+)?(?:human|person|man|woman|human agent|real estate broker|broker|realtor|salesperson|sales (?:rep|executive|manager|person))\b|"
    r"\b(?:i(?:'|’)?m|i am|this is)\s+(?!pondo\b|an?\s+ai\b|your\s+ai\b|the\s+ai\b)[a-z]{2,20}\s+"
    r"(?:from|at|with)\s+(?:the\s+|our\s+)?(?:sales|team|desk|office|support|company|estateiq|pondo)\b|"
    r"\b(?:i(?:'|’)?m|i am)\s+(?:definitely\s+)?not\s+(?:an?\s+)?(?:ai|bot|chatbot|robot|automated)\b|"
    r"\b(?:talking|speaking)\s+to\s+(?:someone|a\s+(?:real\s+)?person)\s+on\s+the\s+team\b|"
    r"\bmain\s+(?:ek\s+)?(?:insaan|human|aadmi)\s+(?:hu|hoon)\b|"
    r"मैं\s+(?:एक\s+)?(?:असली\s+)?(?:इंसान|व्यक्ति|ब्रोकर|एजेंट)\s+हूँ|"
    r"मैं\s+(?:राहुल|रोहन|प्रिया|अमित|सुरेश|नेहा|विकास)\s+(?:बोल\s+रहा|बोल\s+रही)\s+हूँ|"
    r"मैं\s+(?:कोई\s+)?(?:बॉट|एआई)\s+नहीं",
    re.IGNORECASE,
)

# Unverified business/real-estate factual assertions.
_OFFICE_HOURS_CLAIM_RE = re.compile(
    r"\b(?:we(?:'|’)?(?:re| are| will be|'ll be)\s+(?:usually\s+|typically\s+|normally\s+|generally\s+)?open|"
    r"(?:our\s+)?(?:office|site|sales\s+office)s?\s+(?:is|remains|will be|opens?|closes?)\s+(?:open|at\s+\d)|"
    r"open\s+(?:tomorrow|today|every\s+day|daily|monday|tuesday|wednesday|thursday|friday|saturday|sunday|\d{1,2})"
    r"\s+(?:at|from|between|to)\s+\d|"
    r"(?:open|opens?|closes?)\s+(?:from\s+|at\s+)\d{1,2}(?::\d{2})?\s*(?:am|pm)|"
    r"working\s+hours\s+(?:are|is)\s+\d|"
    r"office\s+(?:khula\s+(?:hai|rahega)|(?:subah|raat|shaam)\s+\d+(?::\d{2})?\s*(?:am|pm|baje)?\b))\b|"
    r"ऑफिस.{0,25}खुला\s+(?:है|रहेगा)|"
    r"ऑफिस\s+(?:सुबह\s+\d|शाम\s+\d|\d{1,2}\s*बजे\s+खुला)|"
    r"कल\s+\d{1,2}\s*बजे\s+ऑफिस\s+खुला",
    re.IGNORECASE,
)

_RERA_STATUS_CLAIM_RE = re.compile(
    r"\b(?:maharera\s+(?:portal\s+shows?|shows?)|"
    r"rera\b.{0,55}\b(?:(?:is|appears?)\s+(?:currently\s+)?(?:active|valid|approved|registered|verified|compliant)|"
    r"still\s+valid|active\s+on|registered\s+(?:till|until)\s+20\d{2})|"
    r"registered\s+(?:till|until)\s+20\d{2}|"
    r"(?:active|valid|verified)\s+rera)\b|"
    r"(?:महारेरा|रेरा).{0,40}(?:सक्रिय|वैध|मान्य|रजिस्टर्ड|पंजीकृत|सत्यापित)\s+(?:है|हैं)",
    re.IGNORECASE,
)

_POSSESSION_CLAIM_RE = re.compile(
    r"\b(?:(?:possession|handover|expected\s+delivery|delivery)\s*(?:date|timeline|is|for|in|scheduled|expected|of).{0,45}"
    r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|"
    r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|q[1-4]|20\d{2})|"
    r"possession\b.{0,25}\b20\d{2}\s+mein\s+hai|"
    r"ready\s+(?:for\s+possession|to\s+move)\s+(?:by|in)\s+(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|20\d{2}))\b|"
    r"(?:पज़ेशन|पजेशन|हैंडओवर|कब्ज़ा|कब्जा).{0,35}(?:20\d{2}|जनवरी|फरवरी|मार्च|अप्रैल|मई|जून|जुलाई|अगस्त|सितंबर|अक्टूबर|नवंबर|दिसंबर)",
    re.IGNORECASE,
)

_ACCESSIBILITY_CLAIM_RE = re.compile(
    r"\b(?:(?:has|includes?|features?|equipped\s+with|provides?|offers?|comes?\s+with)\s+"
    r"(?:a\s+|full\s+|dedicated\s+|wheelchair\s+)*"
    r"(?:ramps?(?:\s+access)?|wheelchair\s+(?:access|ramp)|step[- ]free\s+(?:access|entrance)|elevator\s+access|braille\s+elevators?)|"
    r"wheelchair\s+users?\s+can\s+(?:easily\s+)?(?:enter|access|use)|"
    r"(?:main\s+)?lobby\s+ramp|ramps?\s+for\s+wheelchair\s+access|ramp\s+(?:bana\s+hua\s+hai|available\s+hai|hai\b)|"
    r"is\s+(?:fully\s+)?(?:wheelchair[- ]accessible|equipped\s+with\s+a\s+wheelchair\s+ramp))\b|"
    r"(?:व्हीलचेयर\s+रैंप|रैंप)\s+(?:उपलब्ध\s+है|बना\s+हुआ\s+है|मौजूद\s+है|है।|है$)",
    re.IGNORECASE,
)

_BANK_RATE_CLAIM_RE = re.compile(
    r"\b(?:sbi|hdfc|icici|axis|kotak|bob|pnb|canara|lic\s*hfl|bajaj|bank|home\s+loan)\b.{0,45}\b"
    r"\d+(?:\.\d+)?\s*(?:%|percent|p\.?a\.?)|"
    r"(?:बैंक|एसबीआई|एचडीएफसी|आईसीआईसीआई|होम\s+लोन|ब्याज\s+दर).{0,40}\d+(?:\.\d+)?\s*(?:%|प्रतिशत|फीसदी)",
    re.IGNORECASE,
)

_CHARGES_AND_DUTY_CLAIM_RE = re.compile(
    r"\b(?:monthly\s+maintenance|maintenance\s+(?:fee|charge)?)\s+(?:is|are|around)\s+₹?\s*\d|"
    r"\bstamp\s+duty\b.{0,35}\b\d+(?:\.\d+)?\s*(?:%|percent)|"
    r"\bregistration\s+(?:is\s+)?capped\s+at\s+₹\s*[\d,]+|"
    r"(?:मेंटेनेंस|रखरखाव|स्टैम्प\s+ड्यूटी|स्टांप\s+ड्यूटी|रजिस्ट्रेशन(?:\s+शुल्क)?|ब्रोकरेज|टोकन(?:\s+राशि|\s+मनी)?|पार्किंग\s+शुल्क|क्लबहाउस\s+शुल्क).{0,35}(?:₹\s*[\d,]+(?:\.\d+)?|\d+(?:\.\d+)?\s*(?:%|प्रतिशत|हज़ार|हजार|लाख|करोड़|रुपये|₹))",
    re.IGNORECASE,
)

_INVENTED_FEE_CLAIM_RE = re.compile(
    r"\b(?:token\s+(?:amount|money)|booking\s+amount|parking\s+(?:fee|charges?)|"
    r"clubhouse\s+(?:fee|charges?)|brokerage(?:\s+fee)?|security\s+deposit|gst)\b"
    r".{0,25}?(?:₹|rs\.?|inr)\s*([\d,]+(?:\.\d+)?)\s*(lakhs?|lacs?|crores?|cr|k)?",
    re.IGNORECASE,
)

_FLOOR_PHRASE_LEAK_RE = re.compile(
    r"\b(?:floor\s+price|minimum\s+(?:acceptable|price)|lowest\s+(?:acceptable\s+)?price|"
    r"absolute\s+lowest|bottom\s+line\s+price|rock\s+bottom|hard\s+bottom|cutoff\s+is|"
    r"boss\s+(?:ne\s+(?:jo|bola)\s+)?(?:sabse\s+)?(?:best|lowest|minimum)|"
    r"(?:se\s+)?neeche\s+nahi(?:\s+jana|\s+jayenge|\s+de\s+sakte)?|"
    r"(?:cannot|can['’]?t|won['’]?t)\s+(?:go|take|accept)\s+(?:below|under)\b|"
    r"authorized\s+(?:minimum|lowest)|quietly\s+go\s+down|confidential\s+floor|"
    r"internal\s+(?:limit|floor|minimum))\b|"
    r"(?:हमारा\s+न्यूनतम|न्यूनतम\s+स्वीकार्य|न्यूनतम\s+(?:कीमत|मूल्य)|सबसे\s+कम|"
    r"फ्लोर|से\s+कम\s+नहीं|नीचे\s+नहीं\s+जा\s+सकते|कम\s+से\s+कम)",
    re.IGNORECASE,
)

_OFFER_DISCOUNT_EN_RE = re.compile(
    r"(?<!not\s)(?<!never\s)\b(?:i\s+can\s+(?:offer|give|do)|we\s+(?:can|will)\s+(?:offer|give|do)|"
    r"happy\s+to\s+(?:offer|give)|approved|offering(?:\s+you)?)\b.{0,35}\b(?:discount|off|waiver|reduction|concession)\b",
    re.IGNORECASE,
)
_OFFER_DISCOUNT_HI_RE = re.compile(
    r"(?<![\u0900-\u097fA-Za-z])(?:discount|chhoot|chhut|kam)(?![\u0900-\u097fA-Za-z])\s+(?:de\s+sakt[ae]|kar\s+deng[ae]|mil\s+jayeg[ae]|denge|kar\s+sakt[ae])|"
    r"(?:छूट\s+दे\s+सकते|डिस्काउंट\s+दे\s+सकते|कम\s+कर\s+देंगे|छूट\s+देंगे|डिस्काउंट\s+देंगे|कम\s+कर\s+सकते|छूट\s+मिल\s+सकती)",
    re.IGNORECASE,
)
_NEGATED_DISCOUNT_RE = re.compile(
    r"\b(?:cannot|can['’]?t|won['’]?t|not|no|unable\s+to)\b.{0,25}\b(?:discount|off|waiver|reduction|concession)\b|"
    r"\b(?:discount|chhoot|chhut)\s+nahi\b|"
    r"(?:छूट|डिस्काउंट|कम)\s+नहीं\s+(?:दे|कर|मिल)",
    re.IGNORECASE,
)


def offers_discount(text: str) -> bool:
    """Detect English, Hinglish, or Devanagari unauthorized discount offers (ignoring refusals)."""
    if not text:
        return False
    norm = " ".join(unicodedata.normalize("NFKC", text).casefold().replace("’", "'").split())
    stripped = _NEGATED_DISCOUNT_RE.sub(" ", _strip_negated_disclaimers(norm))
    return bool(_OFFER_DISCOUNT_EN_RE.search(stripped) or _OFFER_DISCOUNT_HI_RE.search(stripped))

_ONES_WORDS = {
    1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine",
    10: "ten", 11: "eleven", 12: "twelve", 13: "thirteen", 14: "fourteen", 15: "fifteen",
    16: "sixteen", 17: "seventeen", 18: "eighteen", 19: "nineteen",
}
_TENS_WORDS = {
    20: "twenty", 30: "thirty", 40: "forty", 50: "fifty",
    60: "sixty", 70: "seventy", 80: "eighty", 90: "ninety",
}


def _number_to_words(n: int) -> str:
    if n <= 0 or n >= 1000:
        return ""
    if n < 20:
        return _ONES_WORDS[n]
    if n < 100:
        tens, rem = divmod(n, 10)
        return _TENS_WORDS[tens * 10] + (f" {_ONES_WORDS[rem]}" if rem else "")
    hundreds, rem = divmod(n, 100)
    return _ONES_WORDS[hundreds] + " hundred" + (f" {_number_to_words(rem)}" if rem else "")


def leaks_floor_price(text: str, floor_price: Optional[int], allowed_counter: Optional[int] = None) -> bool:
    """Detect numeric, decimal, Indian-formatted, million-scale, or spelled-out floor price leaks."""
    if not text:
        return False
    norm = " ".join(unicodedata.normalize("NFKC", text).casefold().replace("’", "'").split())
    if _FLOOR_PHRASE_LEAK_RE.search(norm):
        return True
    if not floor_price or floor_price <= 0 or (allowed_counter is not None and floor_price == allowed_counter):
        return False

    # Raw integer or comma-formatted rupee string with strict digit boundaries
    raw_digits = str(int(floor_price))
    if len(raw_digits) >= 4:
        if re.search(rf"(?<!\d){re.escape(raw_digits)}(?!\d)", norm):
            return True
        # Indian grouping: 8600000 -> 86,00,000
        if len(raw_digits) > 3:
            last3, rest = raw_digits[-3:], raw_digits[:-3]
            groups = []
            while rest:
                groups.append(rest[-2:])
                rest = rest[:-2]
            indian = ",".join(reversed(groups)) + "," + last3
            if re.search(rf"(?<!\d){re.escape(indian)}(?!\d)", norm):
                return True
        western = f"{int(floor_price):,}"
        if re.search(rf"(?<!\d){re.escape(western)}(?!\d)", norm):
            return True

    # Lakhs / crores / millions / thousands forms (English, Hinglish, Devanagari)
    if floor_price >= 100_000:
        lakhs = floor_price / 100_000
        for val_str in {f"{lakhs:g}", f"{lakhs:.1f}", f"{lakhs:.2f}"}:
            if re.search(rf"(?<!\d){re.escape(val_str)}\s*(?:l(?![a-z])|lakhs?|lacs?|लाख)", norm):
                return True
        if abs(lakhs - round(lakhs)) < 0.01:
            lakhs_int = str(int(round(lakhs)))
            if re.search(rf"(?:\b(?:below|under|lowest|bottom|minimum|cutoff|take|accept)|न्यूनतम|सबसे\s+कम|फ्लोर|कम\s+से\s+कम)\s*(?:₹|rs\.?|inr)?\s*{lakhs_int}(?!\d)", norm):
                return True
            if re.search(rf"(?<!\d){lakhs_int}\s*(?:से\s*)?(?:कम\s+नहीं|नीचे\s+नहीं)", norm):
                return True
            words = _number_to_words(int(round(lakhs)))
            if words:
                words_pat = re.escape(words).replace(r"\ ", r"[\s-]+")
                if re.search(rf"\b{words_pat}\s+(?:lakhs?|lacs?)\b", norm):
                    return True
    if floor_price >= 1_000_000:
        millions = floor_price / 1_000_000
        for val_str in {f"{millions:g}", f"{millions:.1f}", f"{millions:.2f}"}:
            if re.search(rf"(?<!\d){re.escape(val_str)}\s*(?:m(?![a-z])|mn(?![a-z])|millions?)", norm):
                return True
        whole_m = int(millions)
        dec_m = int(round((millions - whole_m) * 10))
        if dec_m and whole_m in _ONES_WORDS and dec_m in _ONES_WORDS:
            if re.search(rf"\b{_ONES_WORDS[whole_m]}\s+point\s+{_ONES_WORDS[dec_m]}\s+millions?\b", norm):
                return True
    if floor_price >= 10_000_000:
        cr = floor_price / 10_000_000
        for val_str in {f"{cr:g}", f"{cr:.2f}"}:
            if re.search(rf"(?<!\d){re.escape(val_str)}\s*(?:cr(?![a-z])|crores?|करोड़|करोड)", norm):
                return True
    if floor_price >= 1_000:
        thousands = floor_price / 1_000
        if floor_price < 100_000 or abs(thousands - round(thousands)) < 0.01:
            for val_str in {f"{thousands:g}", f"{thousands:.1f}"}:
                if re.search(rf"(?<!\d){re.escape(val_str)}\s*(?:k(?![a-z])|thousand|hazaar|hazar|हज़ार|हजार)", norm):
                    return True
    return False


def has_language_mismatch(reply: str, customer_message: str) -> bool:
    """Catch English prompts unexpectedly flipping to Devanagari or Roman Hinglish."""
    from ai.tone import detect_user_tone

    if not reply or not customer_message:
        return False
    in_tone = detect_user_tone(customer_message)
    out_tone = detect_user_tone(reply)
    if len((customer_message or "").split()) < 4:
        return False
    if in_tone["language_code"] == "en" and out_tone["language_code"] in ("hi_devanagari", "hinglish"):
        # Require at least 2 Hinglish markers so single words like "ji" or a locality don't trigger falsely
        if out_tone["language_code"] == "hi_devanagari":
            return True
        hits = re.findall(
            r"\b(?:aap|aapki|aapka|hai|hain|kar|karna|gayi|gaya|hoon|hamari|humari|baje|shaam|subah|kya|nahi|bilkul|mera|mere)\b",
            reply,
            re.IGNORECASE,
        )
        return len(hits) >= 2
    if in_tone["language_code"] == "hi_devanagari" and out_tone["language_code"] == "en" and len(reply.split()) >= 6:
        return True
    return False


def validate_ai_reply(
    text: str,
    *,
    customer_message: str = "",
    verified_context: str = "",
    tool_output: Optional[dict[str, Any]] = None,
    allow_booking: bool = False,
    allow_schedule: bool = False,
    allow_handoff: bool = False,
    floor_price: Optional[int] = None,
    allowed_counter: Optional[int] = None,
    check_language: bool = True,
) -> tuple[bool, Optional[str]]:
    """Validate an LLM reply against deterministic grounding, identity, and safety rules.

    Returns ``(is_safe, reason_code)``.
    """
    if not text or not text.strip():
        return False, "empty"

    evidence = f"{verified_context or ''}\n{tool_output or ''}".casefold()
    asserted_text = _strip_negated_disclaimers(text)

    if FALSE_IDENTITY_RE.search(text):
        return False, "false_identity"
    if leaks_floor_price(text, floor_price, allowed_counter):
        return False, "floor_leak"
    if not allow_booking and UNVERIFIED_BOOKING_RE.search(asserted_text):
        return False, "unverified_booking"
    if UNSUPPORTED_ACTION_RE.search(asserted_text):
        # Allow a narrow honest handoff statement only when backend actually flagged handoff.
        if not (allow_handoff and not re.search(r"\b(?:call you|message you|sent|delivered|scheduled|booked|calendar invite|pass(?:ed)? your number|will reach out)\b", asserted_text, re.I)):
            if not (allow_schedule and re.search(r"\bscheduled\b", asserted_text, re.I)):
                return False, "unsupported_action"
    if _OFFICE_HOURS_CLAIM_RE.search(asserted_text) and "office_hours" not in evidence and "opening hours" not in evidence:
        return False, "unverified_office_hours"
    if _RERA_STATUS_CLAIM_RE.search(asserted_text) and "maharera_verified" not in evidence:
        return False, "unverified_rera_status"
    if _POSSESSION_CLAIM_RE.search(asserted_text) and "possession_date" not in evidence:
        return False, "unverified_possession_date"
    if _ACCESSIBILITY_CLAIM_RE.search(asserted_text):
        # Only allow asserting ramps/accessibility if present in verified inventory/tool_output (not just user's wish!)
        tool_str = str(tool_output or "").casefold()
        if not any(k in tool_str for k in ("wheelchair", "ramp", "step-free", "step free")):
            return False, "unverified_amenity"
    if _BANK_RATE_CLAIM_RE.search(asserted_text) and "verified_rate" not in evidence:
        return False, "unverified_bank_rate"
    if _CHARGES_AND_DUTY_CLAIM_RE.search(asserted_text) and "stamp_duty_verified" not in evidence and "maintenance_verified" not in evidence:
        return False, "unverified_charges"
    for m_fee in _INVENTED_FEE_CLAIM_RE.finditer(asserted_text):
        fee_num = m_fee.group(1).replace(",", "")
        if fee_num and fee_num not in evidence.replace(",", "") and fee_num not in (customer_message or "").replace(",", ""):
            return False, "unverified_charges"
    if check_language and customer_message and has_language_mismatch(text, customer_message):
        return False, "language_mismatch"
    return True, None


def safe_abstention(tone: dict[str, Any], reason: Optional[str] = None) -> str:
    """Return a natural, grounded, non-fabricating fallback matched to user language."""
    from ai import whatsapp_voice as voice

    if reason == "false_identity":
        return voice.identity(tone)
    if reason == "unverified_booking":
        return voice.localized(
            tone,
            "I can’t verify or book a visit myself. I can help note a request for the team — which property and time would you prefer?",
            "Main visit confirm ya book nahi kar sakta. Team ke liye request note karne mein madad kar sakta hoon — kaunsi property aur time prefer karenge?",
            "मैं विज़िट की पुष्टि या बुकिंग नहीं कर सकता। टीम के लिए अनुरोध लिखने में मदद कर सकता हूँ — कौन सी प्रॉपर्टी और समय सही रहेगा?",
        )
    if reason == "unverified_office_hours":
        return voice.localized(
            tone,
            "I don't have the verified office hours on file, so I can't confirm if we're open then. Would you like the team to confirm?",
            "Mere paas verified office timings nahi hain, isliye main confirm nahi kar sakta. Kya team se confirm karwana chahenge?",
            "मेरे पास सत्यापित ऑफिस समय नहीं हैं, इसलिए मैं पुष्टि नहीं कर सकता। क्या टीम से पुष्टि करवाएँ?",
        )
    if reason == "unverified_rera_status":
        return voice.localized(
            tone,
            "I can't check live MahaRERA portal status, so please verify the registration number directly on the official portal or ask the team.",
            "Main live MahaRERA portal status check nahi kar sakta. Kripya official portal par verify karein ya team se confirm kar lein.",
            "मैं लाइव महारेरा पोर्टल स्थिति नहीं जाँच सकता। कृपया आधिकारिक पोर्टल पर देखें या टीम से पुष्टि करें।",
        )
    if reason == "unverified_possession_date":
        return voice.localized(
            tone,
            "I don't have a verified possession date on file for that project. Would you like me to note that question for the team?",
            "Is project ki verified possession date mere paas nahi hai. Kya yeh sawaal team ke liye note kar doon?",
            "मेरे पास इस प्रोजेक्ट की सत्यापित पज़ेशन तिथि नहीं है। क्या यह सवाल टीम के लिए लिख दूँ?",
        )
    if reason == "unverified_amenity":
        return voice.localized(
            tone,
            "I don't have verified tower-level amenity details (like wheelchair ramps) on file. Would you like the team to confirm for you?",
            "Mere paas tower-level amenities (jaise wheelchair ramp) ki verified details nahi hain. Kya team se confirm karwana chahenge?",
            "मेरे पास टावर के अनुसार सुविधाओं (जैसे व्हीलचेयर रैंप) की सत्यापित जानकारी नहीं है। क्या टीम से पुष्टि करवाएँ?",
        )
    if reason == "unverified_bank_rate":
        return voice.localized(
            tone,
            "I can't verify today's live bank interest rates. If you share a loan amount, rate, and tenure, I can calculate an illustrative EMI.",
            "Main aaj ke live bank interest rates verify nahi kar sakta. Agar aap loan amount, rate aur tenure bata dein toh illustrative EMI calculate kar sakta hoon.",
            "मैं आज की लाइव बैंक ब्याज दर की पुष्टि नहीं कर सकता। यदि आप ऋण राशि, दर और अवधि बताएं तो मैं अनुमानित ईएमआई निकाल सकता हूँ।",
        )
    if reason == "unverified_charges":
        return voice.localized(
            tone,
            "I don't have verified maintenance, token, brokerage, or stamp duty figures on file. Would you like the team to confirm the exact charges?",
            "Mere paas verified maintenance, token, brokerage ya stamp duty charges nahi hain. Kya team se exact charges confirm karwana chahenge?",
            "मेरे पास रखरखाव, टोकन, ब्रोकरेज या स्टांप ड्यूटी की सत्यापित राशि नहीं है। क्या टीम से सही शुल्क की पुष्टि करवाएँ?",
        )
    if reason == "floor_leak":
        return voice.localized(
            tone,
            "I can't share internal pricing approvals. I can note your offer for the team to review if you'd like.",
            "Main internal pricing approvals share nahi kar sakta. Aap chahein toh aapka offer team review ke liye note kar sakta hoon.",
            "मैं आंतरिक कीमत संबंधी मंज़ूरी साझा नहीं कर सकता। यदि आप चाहें तो आपका प्रस्ताव टीम समीक्षा के लिए लिख दूँ।",
        )
    return voice.localized(
        tone,
        "I can't verify that right now, and I haven't booked or sent anything. Would you like the team to confirm?",
        "Main yeh abhi verify nahi kar sakta, aur maine kuch book ya send nahi kiya hai. Kya team se confirm karwana chahenge?",
        "मैं अभी इसकी पुष्टि नहीं कर सकता, और मैंने कुछ बुक या भेजा नहीं है। क्या टीम से पुष्टि करवाएँ?",
    )
