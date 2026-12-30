"""Language rendering after retrieval. No generated text participates in ranking."""
import logging
import re

from ai import grounding
from ai.gemini_limits import knowledge_cache
from ai.gemini_provider import gemini_provider
from ai.tone import detect_user_tone
from application.retrieval import enabled, unsafe

log = logging.getLogger(__name__)
_LANGUAGES = {"en": "English", "hinglish": "Hinglish (natural Hindi mixed with English in Latin script)",
              "hi_devanagari": "Hindi in Devanagari script"}
_MONTHS = "January February March April May June July August September October November December".split()
_HINDI_MONTHS = "जनवरी फ़रवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर".split()
_NAME = r"([A-Z][A-Za-z0-9&'-]*(?: [A-Z][A-Za-z0-9&'-]*){0,4})"
_MONEY = r"((?:₹|INR )?[\d,.]+(?: (?:lakh|crore|rupees))?)"


def _money(value):
    return value.replace("lakh", "लाख").replace("crore", "करोड़").replace("rupees", "रुपये")


def _template(source, hi):
    """Whole-sentence matches only. Never discard an unfamiliar qualifier."""
    price = re.fullmatch(r"(?:An? )?" + _NAME + r" (\d+ BHK) starts at " + _MONEY +
                         r"(, excluding taxes|, including taxes)?[.]", source)
    if price:
        name, unit, amount, tax = price.groups()
        if hi:
            detail = {None: "", ", excluding taxes": " इसमें टैक्स शामिल नहीं हैं।",
                      ", including taxes": " इसमें टैक्स शामिल हैं।"}[tax]
            return f"{name} में {unit} की शुरुआती कीमत {_money(amount)} है।" + detail
        detail = {None: "", ", excluding taxes": " Taxes ismein included nahi hain.",
                  ", including taxes": " Taxes ismein included hain."}[tax]
        return f"{name} mein {unit} ki keemat {amount} se shuru hoti hai." + detail
    refund = re.fullmatch(
        _NAME + r" refunds the deposit only if you cancel within (\d+) (day|days|hours?)\."
        r"( The processing fee is non-refundable\.)?", source)
    if refund:
        name, limit, unit, fee_excluded = refund.groups()
        if hi:
            period = "दिन" if unit.startswith("day") else "घंटे"
            fee = " प्रोसेसिंग शुल्क वापस नहीं मिलता।" if fee_excluded else ""
            return (f"{name} में जमा राशि तभी वापस मिलती है जब आप {limit} {period} के भीतर "
                    f"रद्द करते हैं।{fee}")
        fee = " Processing fee refund nahi hoti." if fee_excluded else ""
        return f"{name} mein deposit tabhi wapas milta hai jab aap {limit} {unit} ke andar cancel karte hain.{fee}"
    date = re.fullmatch(_NAME + r" handover is planned for ([A-Za-z]+) (\d{4})[.]", source)
    if date and date[2] in _MONTHS:
        name, month, year = date.groups()
        if hi:
            month = _HINDI_MONTHS[_MONTHS.index(month)]
            return f"{name} का हैंडओवर {month} {year} के लिए प्रस्तावित है।"
        return f"{name} ka handover {month} {year} ke liye planned hai."
    fee = re.fullmatch(_NAME + r" maintenance is " + _MONEY + r" per month[.]", source)
    if fee:
        name, amount = fee.groups()
        return (f"{name} में मेंटेनेंस शुल्क {_money(amount)} प्रति माह है।" if hi
                else f"{name} mein maintenance {amount} har mahine hai.")
    parking = re.fullmatch(_NAME + r" (includes one parking space|parking is charged separately)[.]", source)
    if parking:
        if parking[2].startswith("includes"):
            return (f"{parking[1]} में एक पार्किंग की जगह शामिल है।" if hi
                    else f"{parking[1]} mein ek parking space included hai.")
        return (f"{parking[1]} में पार्किंग का शुल्क अलग से लगता है।" if hi
                else f"{parking[1]} mein parking ka charge alag se lagta hai.")
    hours = re.fullmatch(r"Our (sales )?office opens at (\d{1,2}(?::\d{2})? [AP]M)( on weekdays)?[.]", source)
    if hours:
        sales, time, days = hours.groups()
        if hi:
            return f"हमारा {'सेल्स ' if sales else ''}ऑफिस {'कार्यदिवसों में ' if days else ''}{time} पर खुलता है।"
        return f"Hamara {sales or ''}office {'weekdays mein ' if days else ''}{time} par khulta hai."
    cleared = re.fullmatch(_NAME + r" accepts (cheque|card|online) payments only after the bank clears them[.]", source)
    if cleared:
        name, channel = cleared.groups()
        if hi:
            label = {"cheque": "चेक", "card": "कार्ड", "online": "ऑनलाइन"}[channel]
            return f"{name} में {label} से भुगतान बैंक से क्लियर होने के बाद ही स्वीकार होता है।"
        return f"{name} mein {channel} payment bank se clear hone ke baad hi accept hoti hai."
    return None


# Protect names, monetary values, units, dates and contact details. An answer
# with missing, duplicated, reordered or newly invented numbers is unusable.
_PROTECTED = re.compile(
    r"https?://\S+|[\w.+-]+@[\w.-]+|(?:₹|\$|€|£|INR )?\d+(?:[.,:/-]\d+)*"
    r"(?:\s?(?:%|BHK|AM|PM|lakh|crore|rupees|लाख|करोड़|रुपये|sq ft|sqft))?"
    r"|\b(?:[A-Z][A-Za-z0-9&'-]*)(?: [A-Z][A-Za-z0-9&'-]*)*\b"
)
_COMMON = set("A An The It We Our Your This That All No Not Only Please If For On At From To You There".split())
_DANGER = re.compile(r"\b(?:guaranteed|confirmed|booked|reserved|pakka|guarantee|sent|promise)\b|पक्का|गारंटी|बुक कर|भेज दिया", re.I)
_MARKER = re.compile(r"\[\[F\d+\]\]")


# A second model check can miss a dropped noun or qualifier. Require these
# independently, in both directions. Unknown wordings fall back to the source.
_CONCEPTS = [
    r"\b(?:deposits?|jama (?:rashi|rak[a]?m))\b|जमा (?:राशि|रकम)|डिपॉज़?िट|जमानत",
    r"\bprocessing\b|प्रोसेसिंग|प्रसंस्करण",
    r"\b(?:fees?|charges?|shulk)\b|शुल्क|फीस|चार्ज",
    r"\b(?:tax(?:es)?|kar lagta)\b|टैक्स|करों",
    r"\b(?:exclud\w*|extra|separate\w*|apart from|alag|not included)\b|अलग|अतिरिक्त|छोड़कर|शामिल नहीं",
    r"\b(?:only|sirf|keval|tabhi)\b|केवल|सिर्फ|तभी|ही (?:जब|अगर)",
    r"\b(?:within|andar)\b|भीतर|अंदर",
    r"\b(?:planned|proposed|expected|estimated|tentative|provisional|anumaanit)\b|प्रस्तावित|अनुमानित|संभावित",
    r"\b(?:not|no|never|non[- ]?refundable|nahi|nahin)\b|नहीं|गैर-वापसी",
    r"\b(?:refund\w*|return\w*|wapas)\b|रिफंड|वापस|लौट|धनवापसी",
    r"\b(?:cancel\w*|radd)\b|रद्द|कैंसल",
    r"\b(?:days?|din)\b|दिन",
    r"\b(?:hours?|ghante)\b|घंटे",
    r"\b(?:weeks?|hafte)\b|हफ़्ते|हफ्ते",
    r"\b(?:next to|right beside|adjacent to|bilkul paas|bagal mein)\b|बगल में|ठीक पास",
    r"\b(?:gym|gymnasium)\b|जिम|व्यायामशाला",
    r"\b(?:swimming pool|pool)\b|स्विमिंग पूल|तरणताल",
    r"\b(?:reading room|library)\b|रीडिंग रूम|पठन कक्ष|पुस्तकालय",
    r"\b(?:monthly|har mahine|per month)\b|मासिक|हर महीने|प्रति माह",
    r"\b(?:closed|shut|band)\b|बंद",
    r"\b(?:starts? (?:at|from)|starting|shuru)\b|शुरुआत|शुरू",
    r"\b(?:after|baad)\b|बाद",
    r"\b(?:before|pehle)\b|पहले",
]
_WEEK = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()
_HINDI_WEEK = "सोमवार मंगलवार बुधवार गुरुवार शुक्रवार शनिवार रविवार".split()
_CONCEPTS += [rf"\b{en}s?\b|{hi}" for en, hi in zip(_WEEK + _MONTHS, _HINDI_WEEK + _HINDI_MONTHS)]
_RULES = tuple(re.compile(pattern, re.I) for pattern in _CONCEPTS)


def _facts_match(source, candidate):
    def signature(text):
        return tuple(len(rule.findall(text)) for rule in _RULES)

    # Comparing the entire paragraph misses swaps between clauses, for instance
    # refunding a fee instead of a deposit. Keep each condition bound to its subject.
    def clauses(text):
        return [signature(part) for part in re.split(r"[।!?;]+|\.(?!\d)", text) if part.strip()]

    return clauses(source) == clauses(candidate)

def _translate(source, language, tone):
    if not enabled() or "[[" in source or unsafe(source):
        return None
    slots = {}

    def mask(match):
        value = match[0]
        if value in _COMMON:
            return value
        word, space, rest = value.partition(" ")
        prefix = ""
        if word in _COMMON and space:
            prefix, value = word + space, rest
        key = f"[[F{len(slots)}]]"
        slots[key] = value
        return prefix + key

    masked = _PROTECTED.sub(mask, source)
    target = _LANGUAGES[language]
    draft = gemini_provider.translate_passage(masked, target, tone.replace("_", " "))
    if not draft or len(draft) > 1200 or _MARKER.findall(draft) != list(slots):
        return None
    plain = _MARKER.sub("", draft)
    if re.search(r"\d|[\[\]₹$€£%]|https?://|@|[\u202a-\u202e\u2066-\u2069]", plain):
        return None
    # Reject added or altered multipliers, even if all the digits survived.
    if re.search(r"\b(?:lakh|lac|crore|million|billion|percent|rupees?|dollars?)s?\b|लाख|करोड़|प्रतिशत|रुपये", plain, re.I):
        return None
    candidate = _MARKER.sub(lambda m: slots[m[0]], draft)
    if (unsafe(candidate) or _DANGER.search(candidate) or any(rule.search(candidate) for rule in (
            grounding.FALSE_IDENTITY_RE, grounding.UNSUPPORTED_ACTION_RE, grounding.UNVERIFIED_BOOKING_RE))):
        return None
    if not _facts_match(source, candidate) or detect_user_tone(candidate)["language_code"] != language:
        return None
    if gemini_provider.verify_translation(source, candidate, target) is True:
        return candidate
    return None


def _tone(text, language, tone):
    # Add no business claims and never turn a negative answer into an affirmative "yes".
    leads = {
        "formal_polite": ("Here are the details. ", "Ji, ", "जी, "),
        "casual_friendly": ("Here’s the short version. ", "Short mein, ", "संक्षेप में, "),
        "frustrated_concerned": ("I understand your concern. ", "Aapki chinta samajh aati hai. ",
                                 "आपकी चिंता समझ में आती है। "),
        "hesitant_thoughtful": ("Take your time. ", "Aap araam se sochiye. ", "आप आराम से सोचिए। "),
    }
    if tone not in leads:
        return text
    return leads[tone][("en", "hinglish", "hi_devanagari").index(language)] + text


def render(source, style, *, approval=None):
    language = style.get("language_code", "en")
    if language not in _LANGUAGES:
        language = "en"
    tone = style.get("tone", "warm_conversational")
    original_language = detect_user_tone(source)["language_code"]
    if original_language == language:
        return _tone(source, language, tone), "original", language
    closed = re.fullmatch(_NAME + r" का कार्यालय (\S+) को बंद रहता है।", source)
    if closed and closed[2] in _HINDI_WEEK:
        day = _WEEK[_HINDI_WEEK.index(closed[2])]
        text = (f"{closed[1]}'s office is closed on {day}s." if language == "en"
                else f"{closed[1]} ka office {day} ko band rehta hai.")
        return _tone(text, language, tone), "template", language
    if original_language == "en" and language != "en":
        text = _template(source, language == "hi_devanagari")
        if text:
            return _tone(text, language, tone), "template", language
    try:
        text = knowledge_cache.get(
            ("translation", approval, source, language, tone),
            lambda: _translate(source, language, tone),
        ) if enabled() else None
    except Exception as exc:
        log.warning("Translation unavailable (%s). Keeping approved text.", type(exc).__name__)
        text = None
    if text:
        return _tone(text, language, tone), "checked_translation", language
    lead = {"en": "Here’s the original wording", "hinglish": "Original detail yeh hai",
            "hi_devanagari": "मूल जानकारी यह है"}[language]
    return f"{lead} — {source}", "original_fallback", original_language
