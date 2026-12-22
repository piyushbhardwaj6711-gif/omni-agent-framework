"""Read-only, chat-scoped answers about WhatsApp sends.

Only IDs placed in agent metadata by the command handler link a web chat to
WhatsApp. User text, model assertions and workspace-wide activity are not proof.
"""
import re

from sqlalchemy import select

from agents.base import AgentResponse
from ai import whatsapp_voice as voice
from db.base import open_session
from db.models import WhatsAppMessage as Message, WhatsAppScheduledTask as Task
from db.whatsapp import FollowUp
from connectors.whatsapp.phones import stored_phone


_REPLY_TEXT = re.compile(
    r"\b(?:what did (?:they|he|she|(?:the )?(?:client|customer)) (?:say|reply|respond|write)|"
    r"what was (?:their|his|her) (?:reply|response)|(?:show|read) (?:their|his|her) (?:reply|response)|"
    r"(?:usne|unhone) kya (?:kaha|bola|likha)|kya reply aaya)\b|उन्होंने क्या कहा", re.I)


# Questions and ambiguous short prompts must never reach a dispatch-capable planner.
_STATUS = re.compile(
    r"^(?:(?:please |pls )?(?:send|sent|message|text|forward|resend)(?: (?:the |a |that |my |last )?"
    r"(?:msg|message|text|it|them|him|her|whatsapp|that))?(?: please| now| again)?|"
    r"(?:(?:did|have|has|was|is|were|had) (?:you |u |it |that |the |my |he |she |they |already )*"
    r"(?:send|sent|deliver|delivered|read|replied|reply|respond|responded|message|msg|text|contact|whatsapp|forward)\b.*)|"
    r"(?:to |from |on |at |in )?(?:which|what|whose|kis|kaunse|konse|kons[ae]|kaunsa) "
    r"(?:phone |mobile |whatsapp |contact )?(?:number|no|recipient|contact|phone|mobile|naam|naam pe|नंबर)\b.*|"
    r"(?:did (?:it|that|the message|the msg) go through|has (?:it|that) gone through|any updates? (?:on|about) (?:the|that|my) (?:msg|message))|"
    r"(?:what (?:was|is) (?:that|the|their|his|her) (?:phone |whatsapp )?number|who received (?:that|it|the message))|"
    r"(?:who|whom|to whom|where|when|what|why|how).{0,55}\b(?:send|sent|messaged|texted|contacted|delivered|replied|bheja)\b.*|"
    r"(?:what (?:was|is) (?:the |my |your |that )?(?:last )?(?:msg|message|recipient|text)|"
    r"(?:any |their |client |customer |new )?(?:reply|replies|response|delivered|read|recipient|phone number|number|message status|delivery status))|"
    r"(?:kya |aapne |tumne |usko |message |msg |whatsapp )*(?:bhej diya|bhej di|bheja|bheji|kisko|kise|reply aaya|jawab aaya)\b.*|"
    r"(?:किस|किसे|किसको|भेजा|भेज दिया|मैसेज भेजा|क्या आपने भेजा).*)$", re.I)
_CLAIM = re.compile(
    r"\b(?:i|we)(?:['’]ve| have)? (?:already |just |successfully )*(?:sent|messaged|texted|contacted|forwarded|delivered|scheduled|reached out)\b|"
    r"\b(?:message|msg|whatsapp|text|reminder).{0,40}\b(?:sent|delivered|scheduled|forwarded|on its way)\b|"
    r"\b(?:bhej|send|forward) (?:diya|di|kar diya|ho gaya|kar di)|भेज (?:दिया|दी|चुका)|मैसेज भेज", re.I)


def asks_status(text):
    question = " ".join(text.lower().split()).strip(" .!?,।")
    if _STATUS.fullmatch(question) or _REPLY_TEXT.search(question):
        return True
    return bool(re.search(
        r"\b(?:did you send|have you sent|has (?:the |my )?(?:msg|message) been sent|"
        r"(?:msg|message|whatsapp) (?:bheja|bheji|bhej diya|gaya)|kis number (?:pe|par)|"
        r"(?:they|he|she|customer|client) (?:reply|replied)|did (?:they|he|she) respond)\b", question))


def recall_preferences(question, context):
    if not re.search(
        r"\b(?:(?:what (?:was|is|did i say)|do you remember|can you recall) my (?:budget|area|location|bhk|preferences?)|"
        r"my preferences|mera budget kya)\b|मेरा बजट क्या", question, re.I
    ):
        return None
    profile = context.get("customer_profile") or {}
    locations = profile.get("preferred_locations") or []
    facts = {"preferred_budget_lakhs": profile.get("budget_max"),
             "preferred_location": locations[0] if locations else None, "preferred_bhk": profile.get("bhk")}
    result = voice.contextual(question, voice.style(question), facts, [])
    if result:
        return AgentResponse(message=result, actions_taken=["recalled_chat_preferences"])


def unsupported_claim(text):
    return bool(_CLAIM.search(text or ""))


def _last_action(messages):
    for turn in reversed(messages):
        if turn.role.value != "AGENT":
            continue
        meta = (turn.metadata or {}).get("metadata") or {}
        if meta.get("whatsapp_action") in {
            "SEND_WHATSAPP_MESSAGE", "CUSTOM_TASK", "NEGOTIATE_DEAL", "SCHEDULED_CUSTOM_TASK",
            "SCHEDULED_NEGOTIATE_DEAL", "REVIEW", "ERROR", "CANCELLED", "INVALID_PHONE",
        }:
            return meta
    return {}


def status_answer(workspace, messages, context, question):
    action = _last_action(messages)
    tone = voice.style(question)
    if re.search(r"\b(?:kis|kisko|kise|bhej[aie]?|diya|kaunse|konse)\b", question, re.I):
        tone["language_code"] = "hinglish"

    def answer(state, body, **data):
        return AgentResponse(message=body, actions_taken=["checked_whatsapp_activity"],
                             metadata={"whatsapp_action": "SEND_STATUS", "send_status": state, **data})

    unknown = answer("unverified", voice.localized(tone,
        "I can’t verify a WhatsApp send in this chat. I haven’t sent anything in response to this question. Which number and message did you mean?",
        "Is chat mein WhatsApp message bhejne ka record nahi mila. Abhi kuch nahi bheja. Kaunsa number aur message tha?",
        "इस चैट में व्हाट्सऐप संदेश भेजने का रिकॉर्ड नहीं मिला। अभी कुछ नहीं भेजा। किस नंबर और संदेश की बात कर रहे हैं?"))
    pending = context.get("pending_wa_order")
    if pending:
        phone = pending.get("customer_phone")
        try:
            target = " for " + stored_phone(phone) if phone else ""
        except ValueError:
            target = ""
        return answer("draft", f"There’s an unfinished request{target}. No send is confirmed for it.")
    if not action:
        return unknown
    db = open_session()
    if db is None:
        return unknown
    with db:
        mid = action.get("message_id")
        review_id = action.get("review_id")
        if not mid and action.get("schedule_id"):
            task = db.scalar(select(Task).filter_by(id=action["schedule_id"], workspace_id=workspace))
            if not task:
                return unknown
            review_id = db.scalar(select(FollowUp.id).filter_by(workspace_id=workspace, task_id=task.id)
                                  .order_by(FollowUp.created_at.desc()).limit(1))
            mid = task.last_message_id
            if not mid and not review_id:
                return answer(task.status, f"The task for {stored_phone(task.customer_phone)} is {task.status}. "
                              "There’s no confirmed WhatsApp send for this task.")
        if review_id:
            review = db.scalar(select(FollowUp).filter_by(id=review_id, workspace_id=workspace))
            if not review:
                return unknown
            if review.state != "sent":
                label = {"pending": "awaiting operator approval", "sending": "being processed",
                         "rejected": "rejected", "cancelled": "cancelled", "failed": "marked failed"}.get(review.state, "unconfirmed")
                return answer(review.state, f"The proposal for {review.phone} is {label}. "
                              "There’s no confirmed send for this proposal.", review_id=review.id)
            mid = review.message_id
        if not mid:
            return unknown
        msg = db.scalar(select(Message).filter_by(id=mid, workspace_id=workspace, direction="outbound"))
        if not msg or (action.get("conversation_id") and msg.conversation_id != action["conversation_id"]):
            return unknown
        try:
            phone = stored_phone(msg.to_phone)
        except ValueError:
            return unknown
        status = msg.status
        if status == "failed":
            return answer("failed", f"WhatsApp reported a failure for {phone}. Check the inbox before retrying.")
        if status not in ("sent", "delivered", "read", "replied"):
            return unknown
        incoming = db.scalar(select(Message).filter_by(
            workspace_id=workspace, connection_id=msg.connection_id, conversation_id=msg.conversation_id,
            direction="inbound", from_phone=msg.to_phone).where(Message.created_at > msg.created_at)
            .order_by(Message.created_at.desc(), Message.id.desc()).limit(1))
        replied = status == "replied" or incoming is not None
        result = voice.localized(tone, f"WhatsApp accepted the message to {phone}.",
                                 f"WhatsApp ne {phone} ke liye message accept kiya.",
                                 f"व्हाट्सऐप ने {phone} के लिए संदेश स्वीकार किया।")
        if replied:
            result += voice.localized(tone, " The customer has replied.", " Reply aa gaya hai.", " जवाब आ गया है।")
        elif status == "sent":
            result += voice.localized(tone, " Delivery isn’t confirmed yet.", " Delivery abhi confirm nahi hui.",
                                      " डिलीवरी की पुष्टि अभी नहीं हुई है।")
        else:
            result += voice.localized(tone, f" Latest receipt — {status}.", f" Status — {status}.", f" स्थिति — {status}।")
        if _REPLY_TEXT.search(question) and incoming:
            result += "\n\n> " + incoming.body.replace("\n", "\n> ")
        elif not replied and (_REPLY_TEXT.search(question) or re.search(r"repl|respond|jawab|response|जवाब", question, re.I)):
            result += voice.localized(tone, " No reply yet.", " Abhi reply nahi aaya.", " अभी जवाब नहीं आया।")
        elif not _REPLY_TEXT.search(question) and re.search(
                r"\b(?:what did (?:you|u)|what was (?:the |my |your )?(?:message|text|msg)|what message|what text|kya bhej|content|exact wording)\b",
                question, re.I):
            result += f"\n\n> {msg.body}"
        return answer(status, result, message_id=msg.id, to_phone=phone, replied=replied)
