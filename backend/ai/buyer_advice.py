"""Low-risk buying advice, separate from listing searches and commitments."""
import re
from ai import grounding, whatsapp_voice as voice
from ai.gemini_provider import gemini_provider, GeminiUnavailableError

_ASK = re.compile(r"\b(?:tips|suggest|suggestions|recommend|what (?:should|would|to)|kya (?:dekh|suggest|dhyaan)|dhyaan|kaise (?:chun|decide)|how (?:do|would|should|can)|kya kar(?:u|e))\w*|क्या (?:देख|सुझाव)|ध्यान|सलाह|कैसे (?:ल|तय|चुन)", re.I)
_SPECIFIC = re.compile(r"\d|₹|\b(?:price|budget|available|availability|book|booking|visit|find|show|listings?|emi|loan|fee|guarantee|possession|offer|rera|discount|rate|rent|charges|waive|ka daam)\b|बुक|मिलेगा|कीमत|किराया|बजट|ऑफर", re.I)
_TOPICS = (
    (r"(?:family|परिवार).{0,100}(?:space|बड़|जगह)|(?:space|बड़|जगह).{0,100}(?:family|परिवार)",
     r"family|space|परिवार|जगह|घरवाल|करीब|bada ghar",
     "Compare how often you'd see family with how you'd use the extra space on a normal weekday.",
     "Sochiye family se kitni baar milenge aur extra space ka roz kya use hoga. Jo roz zyada kaam aaye, usse priority dijiye.",
     "सोचिए कि परिवार से कितनी बार मिलेंगे और घर में अतिरिक्त जगह का रोज़ क्या इस्तेमाल होगा।"),
    (r"first[ -]time buyer|first home|rush(?:ed|ing) (?:into|a |decision)|pehli baar|पहली बार|जल्दबाज़?ी",
     r"priorit|must[ -]?have|non[ -]?negotiable|essentials?|shortlist|ज़रूर|जरूर|तुलना|लिस्ट|सूची|zaroor|compare|important|checklist",
     "Take your time. Write down your must-haves and compare each home against the same list before deciding.",
     "Jaldi mat kijiye. Pehle apni zarooraton ki list bana lijiye aur usi se har ghar compare kijiye.",
     "जल्दबाज़ी न करें। अपनी ज़रूरतों की सूची बनाकर हर घर की तुलना उसी से करें।"),
    (r"night shift|daytime sleep|din mein sota|रात की शिफ्ट|दिन में सो",
     r"sleep|light|noise|daytime|roshni|shor|शोर|रोशनी|नींद|सोते|बेडरूम",
     "Visit during your sleeping hours to check noise and how much light enters the bedroom.",
     "Jis time aap sote hain, us waqt bedroom mein roshni aur bahar ka shor check kar lijiye.",
     "जिस समय आप सोते हैं, उस समय बेडरूम में रोशनी और बाहर का शोर जाँच लें।"),
    (r"parents|elderly|माता.?पिता|बुज़ुर्ग",
     r"lift|step|stairs|slip|सीढ़|लिफ्ट|फिसल",
     "Walk the route from the entrance to the lift with your parents. Check for steps and slippery floors.",
     "Parents ke saath entrance se lift tak chal kar dekhiye. Beech mein steps ya slippery flooring toh nahi hai?",
     "माता-पिता के साथ गेट से लिफ्ट तक चलकर देखें। रास्ते में सीढ़ियाँ या फिसलन तो नहीं है?"),
    (r"work(?:ing)? from home|home office|ghar se kaam|घर से काम|remote work",
     r"network|call|signal|कॉल|नेटवर्क|वीडियो",
     "Try a video call from the room you’d work in. Check the signal and listen for background noise.",
     "Jahan se aap kaam karenge, wahan ek video call karke network aur background noise check kar lijiye.",
     "जिस कमरे में आप काम करेंगे, वहाँ से वीडियो कॉल करके नेटवर्क और आसपास का शोर जाँच लें।"),
    (r"commute|travel time|office se|सफ़र|आने जाने",
     r"route|rush|commute|station|raasta|सफ़र|रास्त|स्टेशन",
     "Try the actual route during rush hour and check the last stretch from public transport.",
     "Office ke time par route try kijiye aur station se ghar tak ka raasta bhi dekh lijiye.",
     "दफ़्तर के समय रास्ता आज़माएँ और स्टेशन से घर तक का सफ़र भी देख लें।"),
)


def advice(text, tone, draft=None):
    if not _ASK.search(text) or _SPECIFIC.search(text):
        return None
    matches = [tips for pattern, *tips in _TOPICS if re.search(pattern, text, re.I)]
    if len(matches) != 1:
        return None
    topic, *suggestions = matches[0]
    tip = voice.localized(tone, *suggestions)
    daytime_sleep = bool(re.search(r"daytime sleep|din mein sot|दिन में सो|night shifts?|रात की शिफ्ट", text, re.I))
    if daytime_sleep:
        tip = voice.localized(tone,
            "Check the bedroom light and noise during the day when you usually sleep.",
            "Din mein jab aap sote hain, us waqt bedroom mein roshni aur shor check kar lijiye.",
            "दिन में जब आप सोते हैं, उस वक्त बेडरूम में रोशनी और बाहर का शोर जाँच लें।")
    if draft:
        try:
            reply = draft.strip()
            ok, _ = grounding.validate_ai_reply(reply, customer_message=text)
            if (ok and reply and len(reply) <= 380 and not voice.unverified_sales_claim(reply)
                    and re.search(topic, reply, re.I)
                    and (not daytime_sleep or (
                        re.search(r"\b(?:day|daylight|daytime|din)\b|दिन", reply, re.I)
                        and not re.search(r"at night|nighttime|raat (?:ko|mein)|रात (?:में|को) सो", reply, re.I)))
                    and not re.search(r"\b(?:our (?:project|building|property)|comes with|fully furnished|"
                                      r"we (?:provide|have|offer)|definitely|guarantee|has a lift|equipped with)\b"
                                      r"|हमारे प्रोजेक्ट|उपलब्ध है|मिल जाएगा", reply, re.I)
                    and not re.search(r"let me check|I can.t verify|team|budget|बजट|exact match|पुष्टि|जाँच कर बत|main check|\?", reply, re.I)
                    and (tone["language_code"] != "hi_devanagari" or re.search("[अ-ह]",reply))
                    and (tone["language_code"] != "hinglish" or (
                        not re.search("[अ-ह]",reply) and re.search(r"\b(?:aap\w*|ke|ki|se|mein|par|hai\w*|ko|liye|aur|ka|bhi|kar\w*)\b",reply,re.I)))):
                return reply, "gemini"
        except (GeminiUnavailableError, ValueError, KeyError, TypeError, IndexError, AttributeError):
            pass
    return tip, "advice"
