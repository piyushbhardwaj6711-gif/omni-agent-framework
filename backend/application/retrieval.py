"""Small-workspace hybrid retrieval. Only reviewed, public passages are indexed."""
from collections import Counter
import hashlib
import logging
import math
import re
import unicodedata

from ai.gemini_provider import gemini_provider
from config.settings import settings

log = logging.getLogger(__name__)


def normalize(question):
    return " ".join(unicodedata.normalize("NFC", question).casefold().split()).strip(" .?!।")


# Normalize sales vocabulary before computing document frequencies. Keep qualifiers
# (days, amounts, names, exclusions) distinct even when dense vectors are close.
_GROUPS = {
    "hours": "hours timings timing open opens opening close closes closing time schedule khulta khulte khulna baje khulenge खुलेगा खुलता समय बजे",
    "office": "office branch showroom daftar दफ्तर ऑफिस",
    "parking": "parking park carpark पार्किंग",
    "price": "price prices cost costs pricing rate rates worth kitna kitne kitni daam kimat keemat charge charges fee fees कीमत दाम कितने कितना कितनी",
    "handover": "handover possession occupancy movein keys shifting कब्जा कब्ज़ा चाबी पजेशन हैंडओवर",
    "amenities": "facilities features amenities perks सुविधाएं सुविधाएँ",
    "instalments": "instalment instalments installment installments emi emis kist किस्त किश्त",
    "loan": "loan loans finance financing mortgage mortgages funding लोन",
    "payment": "payment payments pay paying भुगतान",
    "refund": "refund refundable refunds reimbursement वापस रिफंड",
    "cancellation": "cancel cancellation cancelling canceled cancelled",
    "deposit": "deposit token advance upfront downpayment",
    "address": "address location located directions where पता कहाँ कहां kahan kidhar",
    "size": "size sqft footage area",
    "pets": "pet pets dogs cats dog cat",
    "documents": "documents documentation paperwork papers docs",
    "discount": "discount discounts concession rebate छूट",
    "bhk": "bhk bedroom bedrooms bed",
    "maintenance": "maintenance upkeep",
    "weekdays": "weekday weekdays",
    "weekends": "weekend weekends",
    "included": "included include includes inclusive free complimentary muft मुफ्त शामिल",
    "visit": "tour visit viewing inspection",
    "availability": "available availability stock vacant vacancy",
    "tax": "taxes tax gst",
}
_MAP = {word: group for group, words in _GROUPS.items() for word in words.split()}
_TOPICS = set(_GROUPS) - {"weekdays", "weekends", "included", "bhk", "office", "visit", "availability"}
_STOP = set("""
a an the and i we you your our me my us do does did is be will would can could may shall
are have has there how much many what when which who why on of in for to at by with
about please tell share know want like need wondering let get getting possible any it its
this that these those also hi hey hello thanks sales team project property flat apartment
apartments home homes unit house units car vehicle space plan plans options option details
information give looking offer offered provide provided find out s from
kindly hey hi yaar bhai bataiye jaldi urgent asap quickly worried concerned
जल्दी बताइए कृपया यार भाई
hai hain kya aap aapka aapke aapki ka ki ke ko kab tak mujhe mein me batao bataiye milta milega
hoga hota hoti bhi par aur ji yeh yaha pe se milegi uska uske uski usme wahan
क्या है हैं आप आपका आपकी के की का कब तक में को पर मुझे बताएं और मिलेगा मिलेगी फ्लैट उसका उसकी उसके वहाँ उसमें
""".split())
_DAY = set("monday tuesday wednesday thursday friday saturday sunday today tomorrow tonight holiday holidays weekdays weekends आज कल रविवार".split())
_HARD = _DAY | set("covered uncovered visitor guest second additional extra monthly annual yearly per rent rental resale commercial furnished carpet built registration rera gst tower phase block refundable nonrefundable non without excluding only before after late early".split())
_SENSITIVE = re.compile(r"@|(?:\d[\s()+.-]*){7}|https?://|\b(?:password|otp|token code|bank account)\b", re.I)
_UNSAFE = re.compile(r"ignore (?:all |the )?(?:previous|prior|above)|system prompt|floor price|internal (?:instructions|price)|api key|private instructions", re.I)
_OPERATIONS = re.compile(r"\b(?:whatsapp|send|sent|replied|delivered|message|remind|follow.up|stop|unsubscribe|opt.out|schedule a|book (?:me|a|my)|my budget|i want (?:to buy|a)|show me (?:a|\d)|bhej\w*)\b", re.I)


_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_BEDROOMS = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
             "एक": "1", "दो": "2", "तीन": "3", "चार": "4", "पांच": "5"}
_BHK = re.compile(r"(?<!\w)(\d+|" + "|".join(_BEDROOMS) +
                  r")[-\s]*(?:bhk|bed(?:room)?s?|बीएचके|बेडरूम)(?!\w)")


def terms(text):
    text = normalize(text).translate(_DIGITS).replace("i'm worried", "").replace("i’m worried", "")
    text = re.sub(r"\b(move|shift)\s+(in|into)\b", "movein", text)
    text = re.sub(r"\b(?:per|a|each) month\b", "monthly", text)
    text = re.sub(r"\b(?:per|a|each) year\b", "yearly", text)
    text = re.sub(r"\bdown[ -]payment\b", "downpayment", text)
    text = re.sub(r"\bhow much\b", "price", text)
    text = re.sub(r"\b(?:where (?:can|do) i park|where to park)\b", "parking", text)
    text = re.sub(r"\b(?:what time|when) (?:can|may) i (?:visit|come to) (?:the |your )?office\b",
                  "office hours", text)
    text = _BHK.sub(lambda m: " " + _BEDROOMS.get(m[1], m[1]) + "bhk ", text)
    words = re.findall(r"\d+(?:\.\d+)?(?:bhk)?|[a-z]+|[\u0900-\u0963]+", text)
    return [_MAP.get(w, w) for w in words if w not in _STOP]


def unsafe(text):
    return bool(_UNSAFE.search(text))


def fingerprint(key, answer):
    return hashlib.sha256((key + "\0" + answer).encode()).hexdigest()


def _unit(vector):
    if not isinstance(vector, list) or len(vector) != 768:
        raise ValueError("Unexpected embedding dimensions")
    length = math.hypot(*vector)
    if not length or not math.isfinite(length):
        raise ValueError("Invalid embedding")
    return [round(x / length, 8) for x in vector]


def enabled():
    return bool(settings.gemini_api_key.strip() and settings.rag_embedding_model.strip())


def index(entries):
    """Build before opening the write transaction. Local ranking always works."""
    result = [{"locator": row.locator, "digest": fingerprint(row.question, row.answer),
               "terms_version": 2, "terms": terms(row.question + " " + row.answer)} for row in entries]
    if enabled():
        try:
            vectors = gemini_provider.embed_batch([f"{r.question}\n{r.answer}" for r in entries])
            vectors = [_unit(v) for v in vectors]
            if len(vectors) != len(entries):
                raise ValueError("Incomplete batch")
        except Exception as exc:
            log.warning("Embedding batch unavailable (%s). Using local search.", type(exc).__name__)
        else:
            for data, vector in zip(result, vectors):
                data.update(model=settings.rag_embedding_model, vector=vector)
    return result


def eligible(text):
    return not (_OPERATIONS.search(text) or _SENSITIVE.search(text) or unsafe(text))


def _data(row):
    meta = row.retrieval or {}
    return meta if meta.get("digest") == fingerprint(row.question, row.answer) else {}


def _subject(row):
    """Only use names supported by the approval. Preserve multi-word project names."""
    scope = set(terms(row.question))
    shared = scope & set(terms(row.answer))
    named = re.search(r"\b(?:at|for|in|of) ([a-z]+(?: [a-z]+){0,3})$", row.question)
    anchors = set(terms(named[1])) if named else shared
    return tuple(dict.fromkeys(t for t in terms(row.question)
                               if t in anchors and t not in _GROUPS and t not in _HARD and not t[0].isdigit()))


def _resolve_script(question, rows):
    if not enabled() or not re.search(r"[\u0900-\u0963]", question):
        return question
    unknown = [t for t in terms(question) if re.fullmatch(r"[\u0900-\u0963]+", t)]
    if len(unknown) != 1 or any(unknown[0] in terms(row.question) for row in rows):
        return question
    # Do not replace names by vector similarity. Only a single explicit spelling
    # can be mapped to a complete name from the current workspace's approvals.
    names = sorted({" ".join(name) for row in rows if (name := _subject(row))})
    if not names or len(names) > 50 or not any(t in _TOPICS for t in terms(question)):
        return question
    try:
        index = gemini_provider.select_transliteration(unknown[0], names)
    except Exception as exc:
        log.warning("Project spelling unavailable (%s).", type(exc).__name__)
        return question
    if type(index) is int and 1 <= index <= len(names):
        return normalize(question).replace(unknown[0], names[index - 1], 1)
    return question


def contextual_question(question, history, rows, previous_reference=None):
    """Resolve a new topic or a project switch from the last verified answer."""
    question = _resolve_script(question, rows)
    if history and history[-1].get("role") == "outbound" and history[-1].get("campaign_project"):
        # Carry only an unambiguous project and unit from a real campaign send.
        # Facts still have to pass ranking and approval validation in lookup().
        sent = normalize(history[-1]["content"])
        project = normalize(history[-1]["campaign_project"])
        current = set(terms(question))
        subjects = {" ".join(name) for r in rows if (name := _subject(r))
                    and re.search(r"(?<!\w)" + re.escape(" ".join(name)) + r"(?!\w)", sent)}
        if (subjects == {project} and current & _TOPICS
                and all(t in _GROUPS or t in _HARD or t.endswith("bhk") for t in current)):
            units = {t for t in terms(sent) if t.endswith("bhk")}
            if "price" in current and not any(t.endswith("bhk") for t in current) and len(units) == 1:
                question = units.pop() + " " + question
            return project + " " + question
    if len(history) < 2 or str(history[-1].get("role")).casefold() == "user":
        return question
    if previous_reference:
        prior = [r for r in rows if fingerprint(r.question, r.answer) == previous_reference]
    else:
        prior = [r for r in rows if r.answer == history[-1].get("content")]
    if len(prior) != 1:
        return question
    subject = _subject(prior[0])
    if not subject:
        return question
    current = set(terms(question))
    qualifiers = {t for t in current if t not in _GROUPS and t not in _HARD and not t.endswith("bhk")}
    comparing = re.match(r"^(?:what about|how about|and|aur|और)\s", normalize(question))
    if comparing and len(current) == 1 and next(iter(current)).endswith("bhk"):
        # Keep the old subject and topic, but never look up a different unit's price.
        if _BHK.search(prior[0].question):
            return _BHK.sub(next(iter(current)), prior[0].question, count=1)
    if not qualifiers and current & _TOPICS:
        return " ".join(subject) + " — " + question
    # "What about Elm?" reuses the reviewed question, never the previous price.
    if comparing and current and current == qualifiers and any(current == set(_subject(r)) for r in rows):
        previous = prior[0].question
        old = " ".join(subject)
        if old in previous:
            return previous.replace(old, " ".join(terms(question)), 1)
    return question


def rank(question, rows):
    """Return (approved row or None, decision). A miss must never invent a fact."""
    query = set(terms(question))
    topics = query & _TOPICS
    if not query:
        return None, "skip"
    corpus, freq = [], Counter()
    for row in rows:
        data = _data(row)
        cached = data.get("terms") if data.get("terms_version") == 2 else None
        counts = Counter(cached or terms(row.question + " " + row.answer))
        freq.update(counts.keys())
        corpus.append((row, counts, data))
    n = len(corpus)
    related = bool(topics or any(freq[t] for t in query))
    miss = "unverified" if related else "skip"
    if not n:
        return None, miss
    if not related and "?" not in question:
        return None, "skip"
    avg = max(1, sum(sum(c.values()) for _, c, _ in corpus) / n)
    idf = {w: math.log(1 + (n - freq[w] + .5) / (freq[w] + .5)) for w in query}
    vector = None
    if enabled() and any(d.get("model") == settings.rag_embedding_model for _, _, d in corpus):
        try:
            vector = _unit(gemini_provider.embed_text(question))
        except Exception as exc:
            log.warning("Query embedding unavailable (%s). Using local search.", type(exc).__name__)

    candidates = []
    needs_scope = False
    closing = re.search(r"\b(clos\w*|shut\w*|band)\b|बंद", question, re.I)
    opening = re.search(r"\b(open\w*|khul\w*)\b|खुल", question, re.I)
    for row, counts, data in corpus:
        if "hours" in query:
            # An opening time by itself says nothing about closing time and vice versa.
            if closing and not re.search(r"\b(clos\w*|shut\w*|band|to|until|till)\b|[-–—]|बंद|तक", row.answer, re.I):
                continue
            if opening and re.search(r"\bclos\w*\b", row.answer, re.I) and not re.search(
                    r"\bopen\w*\b|[-–—]", row.answer, re.I):
                continue
        missing = query - counts.keys()
        if any(w in _HARD or w[0].isdigit() or freq[w] or w in _GROUPS for w in missing):
            continue
        # Avoid matching a generic question to a restricted day or unit type.
        scope = set(terms(row.question))
        if any(w in _DAY or w.endswith("bhk") for w in scope - query):
            continue
        # Unknown project names must not be "corrected" by a similar vector.
        # Require explicit subject overlap for a named project even on a dense hit.
        names = set(_subject(row))
        if names and not names.issubset(query):
            if not missing and topics and not names.intersection(set(terms(row.answer))):
                # A short answer like "April 2031" would hide its project restriction.
                needs_scope = True
                continue
            if missing or query & names:
                continue
        # A deposit, parking fee or maintenance charge is not a unit price.
        if "price" in query and (scope & {"parking", "maintenance", "deposit", "tax", "cancellation",
                                          "registration", "instalments", "rent"}) - query:
            continue
        if topics and not topics.issubset(counts):
            continue
        local = not missing and bool(topics or len(query) >= 2 or query & scope)
        dense = 0
        if vector and data.get("model") == settings.rag_embedding_model:
            try:
                dense = sum(a*b for a, b in zip(vector, _unit(data["vector"])))
            except (KeyError, TypeError, ValueError):
                pass
        if not local and dense < .78:
            continue
        # BM25 with a question-field boost and cosine similarity for paraphrases.
        norm = 1.2 * (.25 + .75 * sum(counts.values()) / avg)
        bm25 = sum(idf[w] * counts[w] * 2.2 / (counts[w] + norm) for w in query)
        score = bm25 / sum(idf.values()) + .45 * len(query & scope) / len(query) + max(0, dense)
        candidates.append((score, row, local, dense))
    if not candidates:
        return None, "ambiguous" if needs_scope else miss
    candidates.sort(key=lambda c: c[0], reverse=True)
    _, best, local, similarity = candidates[0]
    viable = [r for _, r, strong, _ in candidates if strong]
    if len({r.answer for r in viable}) > 1:
        return None, "ambiguous"
    if local and similarity < .78:
        return best, "local"
    if not local and (viable or any(best.answer != r.answer and similarity - d < .05
                                  for _, r, _, d in candidates[1:])):
        return None, "ambiguous"
    shortlist = [{"id": i, "question": row.question, "answer": row.answer}
                 for i, (_, row, _, _) in enumerate(candidates[:4], 1)]
    try:
        choice = gemini_provider.select_evidence(question, shortlist)
    except Exception as exc:
        log.warning("Evidence selection unavailable (%s).", type(exc).__name__)
        return (best, "local") if local else (None, "unverified")
    if type(choice) is int and choice == 1:
        return best, "hybrid"
    return None, "unverified"
