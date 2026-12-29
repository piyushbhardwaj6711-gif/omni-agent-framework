"""Sales discovery for non-property campaigns. No authority to promise terms or dates."""
import re

from ai import whatsapp_voice as voice

_PROPERTY = re.compile(r"\b(?:\d*\s*bhk|real estate|property|flats?|apartments?|villa|home loan|plots?|housing|sqft)\b|मकान|फ़?्लैट|बीएचके", re.I)
_TIME = re.compile(r"\b(?:today|tomorrow|tonight|weekend|next week|(?:mon|tues|wednes|thurs|fri|satur|sun)day|"
                   r"\d{1,2}(?::\d\d)?\s*(?:am|pm|baje)|kal|aaj|shaam)\b|आज|कल|बजे|शाम", re.I)
_TERMS = re.compile(r"\b(?:guarantee\w*|refund\w*|commit\w*|contract|promise|guaranty|customi[sz]\w*|"
                    r"trial|free|sign me up|payment link|invoice|money back|pay now|pakka|roi)\b|गारंटी|पक्का|मुफ़्त|भुगतान", re.I)
_PRICE = re.compile(r"\b(?:costs?|prices?|pricing|charges?|fees?|rates?|kitn\w*|daam|subscription|plans?|how much)\b|कीमत|खर्च|दाम|कितन", re.I)
_YES = re.compile(r"(?:yes(?: please)?|sure|interested|ok(?:ay)?|haan(?: ji)?|ha|हाँ|हां|जी)[.! ।]*", re.I)


def route(text, objective, memory, history, tone, workspace, db):
    """Return (reply, evidence) or None for the existing property workflow."""
    if not objective or objective == "property":
        return None
    product = objective == "pondo_demo"
    demo = product or objective == "demo"
    # Resolve short questions against the actual pitch, not the customer's city.
    opening = next((m.get("content","") for m in reversed(history) if m.get("campaign_opening")), "")
    if not demo and (memory.get("facts", {}).get("preferred_bhk") or _PROPERTY.search(text)
                     or _PROPERTY.search(opening)):
        return None
    from application.knowledge import lookup
    from functools import partial
    say = partial(voice.localized, tone)
    text = text.strip()
    def match(pattern):
        return re.search(pattern, text, re.I)
    def reply(*variants):
        return say(*variants), {}
    hold = ("", {})
    if match(r"\b(?:no thanks|not interested|no thank you|not right now|not now|maybe later|abhi nahi|nahi chahiye)\b|अभी नहीं|नहीं चाहिए") or text.casefold().rstrip(".!") in ("no", "nahi", "नहीं"):
        return reply("Understood. Thanks for letting me know.", "Theek hai, batane ke liye shukriya.",
                     "ठीक है, बताने के लिए धन्यवाद।")
    if _TERMS.search(text) or _TIME.search(text) or match(r"\b(?:book|schedule|confirm|send (?:a |the )?link|call me|buy now|ready to buy)\b|बुक|तय कर"):
        return hold
    if match(r"^(?:thank you|thanks|shukriya|धन्यवाद|शुक्रिया)[!. 🙏।]*$"):
        return reply("You're welcome!", "Koi baat nahi!", "आपका स्वागत है!")
    if match(r"\b(?:my budget|mera budget|my preferences)\b|मेरा बजट"):
        return voice.contextual(text, tone, memory.get("facts", {}), history) or "", {}
    # "Kitne leads?" asks for an outcome, not the subscription price.
    if product and match(r"\b(?:kitn\w*|how (?:many|much))\b.{0,28}\b(?:leads?|sales|clients?|customers?|demos?|conversions?|messages?|time)\b|कितन\S*.{0,25}(?:लीड|ग्राहक|बिक्री|मैसेज|समय)"):
        return hold
    if _PRICE.search(text):
        query = "How much does PONDO cost?" if product else text
        info = lookup(workspace, query, tone, db=db, history=() if product else history)
        if not info or not info[1].get("reference"):
            return hold
        if product and "pondo" not in info[1].get("question","").casefold():
            return hold
        if not product and _PROPERTY.search(info[1].get("question","")):
            return hold
        return info
    positive = bool(_YES.fullmatch(text))
    if demo and (positive or match(r"\b(?:demo|walkthrough|show me|dikhao|dikhaiye)\b|डेमो|दिखाइए")):
        if positive and history and re.search(r"what day|kaunsa din|कौन सा दिन", history[-1]["content"], re.I):
            return hold
        return reply("What day and time would suit you for a short demo?",
                     "Short demo ke liye kaunsa din aur time theek rahega?",
                     "छोटे से डेमो के लिए कौन सा दिन और समय ठीक रहेगा?")
    if product and match(r"\b(?:follow[ -]?ups?|forget|miss(?:ed|ing)?|unanswered|no reply)\b|फॉलो|छूट जाते"):
        return reply("PONDO shows which leads haven’t replied and prepares a reminder for your approval. Would you like to see that workflow?",
                     "PONDO bina reply wale leads dikhata hai aur reminder aapke approval ke liye banata hai. Demo dekhenge?",
                     "पोंडो बिना जवाब वाले लीड दिखाता है और आपकी मंज़ूरी के लिए रिमाइंडर बनाता है। इसका डेमो देखना चाहेंगे?")
    if product and match(r"\b(?:what (?:is|does)|tell me (?:more|about)|how (?:does|it works)|kya (?:hai|karta)|kaise kaam|details)\b|क्या (?:है|करता)|कैसे काम"):
        return reply("PONDO helps you manage WhatsApp leads, track replies and review follow-ups. Where does your team lose the most time?",
                     "PONDO WhatsApp leads aur replies track karta hai. Follow-up aap approve karte hain. Sabse zyada time kahan lagta hai?",
                     "पोंडो WhatsApp लीड और जवाबों का हिसाब रखता है। फ़ॉलो-अप आपकी मंज़ूरी से जाते हैं। आपकी टीम का सबसे ज़्यादा समय कहाँ लगता है?")
    if positive and objective in ("visit","callback","details"):
        return reply(*{
            "visit": ("What day would suit you for a visit?", "Visit ke liye kaunsa din theek rahega?", "किस दिन आना चाहेंगे?"),
            "callback": ("What time would suit you for a call?", "Call ke liye kaunsa time theek rahega?", "कॉल के लिए कौन सा समय ठीक रहेगा?"),
            "details": ("What would you like to know first?", "Aap pehle kya jaanna chahenge?", "आप पहले क्या जानना चाहेंगे?")
        }[objective])
    if positive or match(r"^(?:hi+|hey|hello|namaste|नमस्ते|हेलो)[ !.।]*$"):
        return reply("What would you like help with?", "Aapko kis cheez mein madad chahiye?", "आपको किस बात में मदद चाहिए?")
    if match(r"\b(?:expensive|costly|too much|mehenga|mahanga)\b|महँगा|महंगा"):
        return reply("What matters most to you when weighing up the cost?", "Cost ke hisaab se sabse zaroori cheez kya hai?",
                     "कीमत के हिसाब से आपके लिए सबसे ज़रूरी बात क्या है?")
    if match(r"\b(?:need time|think about|busy|sochna)\b|सोचना|व्यस्त"):
        return reply("Of course. Take your time.", "Bilkul, aaram se sochiye.", "ज़रूर, आराम से सोचिए।")
    if match(r"\b(?:interested in|looking for|we need|i need|want to|chahiye)\b|चाहिए|ज़रूरत") and "?" not in text:
        if demo:
            return reply("What would you most like to see in a demo?",
                         "Demo mein sabse pehle kya dekhna chahenge?", "डेमो में आप सबसे पहले क्या देखना चाहेंगे?")
        return reply("When would you like to get started?", "Aap kab shuru karna chahenge?",
                     "आप कब शुरू करना चाहेंगे?")
    if product and not match(r"\bpondo\b|पोंडो"):
        return hold
    info = lookup(workspace, text, tone, db=db, history=history)
    if info and info[1].get("reference"):
        source = info[1].get("question", "")
        if (product and "pondo" not in source.casefold()) or (not product and _PROPERTY.search(source)):
            return hold
        return info
    if "?" in text or match(r"\b(?:can|could|what|when|how|do you|is there|kya|kab|kaise)\b|क्या|कैसे|कब"):
        return hold
    if any(x.get("role") == "user" for x in history):
        return hold
    return reply("What would a good outcome look like for you?", "Aap kis tarah ka result chahte hain?",
                 "आप किस तरह का नतीजा चाहते हैं?")
