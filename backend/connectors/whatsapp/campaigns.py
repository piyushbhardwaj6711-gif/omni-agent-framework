"""Campaign objectives and requests that require an operator's exact response."""
import re
import unicodedata

from sqlalchemy import select, and_
from db.models import WhatsAppMessage as Message
from db.whatsapp import Batch, ImportedContact, Recipient


def current_goal(db, customer, thread):
    # A preview, an imported contact, or a rejected draft cannot change a chat's goal.
    return db.scalar(select(Batch.goal).select_from(Recipient).join(Batch).join(
        ImportedContact, and_(ImportedContact.batch_id == Recipient.batch_id,
                              ImportedContact.row_number == Recipient.row_number))
        .join(Message, Message.id == Recipient.message_id).where(
            Batch.workspace_id == customer.workspace_id, ImportedContact.customer_id == customer.id,
            Message.workspace_id == customer.workspace_id, Message.conversation_id == thread.id,
            Message.direction == "outbound", Message.status != "failed")
        .order_by(Message.created_at.desc(), Message.id.desc()).limit(1))


def objective(goal):
    # Never interpolate private owner notes into a customer-facing model prompt.
    text = (goal or "").casefold()
    if text == "pondo_demo":
        return text
    if re.search(r"\bpondo\b|पोंडो", text) and re.search(
            r"\b(?:sell|selling|demo|demos|pitch|introduce|trial|onboard|clients?)\b|डेमो|बेच", text):
        return "pondo_demo"
    if re.search(r"\b(?:demo|demos|walkthrough)\b|डेमो", text):
        return "demo"
    if re.search(r"\b(?:visit|tour|viewing)\b|विज़िट", text):
        return "visit"
    if re.search(r"\b(?:call|callback|phone)\b|कॉल", text):
        return "callback"
    if re.search(r"\b(?:information|inform|details|brochure|facts)\b|जानकारी", text):
        return "details"
    if re.search(r"\b(?:property|bhk|real estate|home buyers|homes?|flats?|apartments?|plots?)\b|मकान|फ्लैट", text):
        return "property"
    return "qualify" if text else None


_EXCEPTION = re.compile(
    r"\b(?:discounts?|disc(?:ount)?\s+do|concession|waiv(?:e|er|ing)|exception|special (?:request|terms|deal|price|rate)|"
    r"custom (?:deal|terms|payment plan)|off the books|under the table|without (?:a )?(?:bill|receipt|registration|paperwork)|"
    r"(?:do|offer|sell|give) (?:it |this )?(?:to me )?for less|half (?:now|today).{0,40}half (?:later|next)|"
    r"unusual (?:arrangement|request|terms)|special (?:arrangement|payment)|pay (?:you )?under the table|"
    r"wiggle room|how low can you go|can you do (?:any |a little )?better|knock .{0,30} off|"
    r"(?:price|rate|daam) (?:thoda )?(?:kam|kum)|kuch (?:kam|kum) (?:ho|kar)|"
    r"refund|cashback|cash back|free (?:parking|upgrade|registration)|guaranteed? returns?|"
    r"ch[h]?oot|chhut|sasta|kam (?:kar|ho|karo|kijiye|kr|hoga|karenge)|aur kam|thoda kum|thoda kam|rate ghata|daam ghata|aadha abhi|"
    r"(?:lower|reduce|drop|cut|bring down) (?:the |your |that |this |it )?(?:asking )?(?:price|rate|amount|it)|"
    r"(?:better|best|lowest|final|last) (?:price|rate|offer|deal)|any flexibility|negotiable|"
    r"throw in|sweeten the deal|do better (?:on|than)|match (?:their|this|that|the) (?:offer|price))\b|"
    r"\d+\s*(?:%|percent)\s*(?:off|less|कम)|छूट|डिस्काउंट|रियायत|सस्ता|कम कर|और कम|दाम घट|थोड़ा कम|आधा अभी|"
    r"(?:कीमत|दाम|रेट) (?:थोड़े? )?कम|कम हो सकता|माफ़?|खास अनुरोध|बिना रसीद|बिना बिल|गारंटी|अपवाद", re.I)


def holding_reply(text):
    """Catch customer-facing promises to check even if the plan omitted escalation."""
    return bool(re.search(
        r"\b(?:let me (?:just )?(?:check|confirm|ask|find out)|i(?:'ll|’ll| will) (?:just )?"
        r"(?:check|confirm|ask|get back to you)|please (?:hold|wait)|give me a (?:moment|minute)|"
        r"main (?:abhi )?(?:(?:team|manager|owner) se )?(?:check|confirm|pooch|puch|dekh) "
        r"(?:kar|karke|karta|karti|leta|leti|lunga|lungi))\b|"
        r"मैं (?:अभी )?(?:(?:टीम|मैनेजर|मालिक) से )?(?:पूछ|चेक|देख|पता कर|जाँच|जांच|पुष्टि कर)"
        r"|थोड़ा इंतज़ार|कृपया प्रतीक्षा", " ".join((text or "").split()), re.I))


def requires_operator(text):
    normalized = unicodedata.normalize("NFKC", text).replace("-", " ")
    # A buyer stating their own revised bid is distinct from asking us for a
    # concession. Keep scanning the rest of the message for actual requests.
    normalized = re.sub(r"\b(?:my|our) (?:better|best|final|last) offer (?:is|of)\s*(?=[₹$]?\d)",
                        "my offer is ", " ".join(normalized.split()), flags=re.I)
    return bool(_EXCEPTION.search(normalized))


def hold(thread, message):
    thread.operator_message_id = message.id
    thread.status = "human_handling"
    thread.handler_type = "human"
