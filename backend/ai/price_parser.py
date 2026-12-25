"""Shared multilingual INR price and label parser (English, Hinglish, Hindi Devanagari)."""

from __future__ import annotations

import re
import unicodedata
from typing import Optional, Sequence

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

ASKING_LABELS: tuple[str, ...] = (
    "asking",
    "ask",
    "quoted",
    "quote",
    "listed",
    "list",
    "आस्किंग",
    "कीमत",
    "price",
)
TARGET_LABELS: tuple[str, ...] = (
    "target",
    "goal",
    "aim",
    "टारगेट",
    "लक्ष्य",
)
FLOOR_LABELS: tuple[str, ...] = (
    "floor",
    "minimum",
    "min",
    "lowest",
    "bottom",
    "walk-away",
    "walk away",
    "walkaway",
    "not below",
    "don't go below",
    "dont go below",
    "फ्लोर",
    "न्यूनतम",
    "सबसे कम",
    "नीचे नहीं",
    "कम से कम",
)

LABEL_PRESETS: dict[str, tuple[str, ...]] = {
    "asking": ASKING_LABELS,
    "target": TARGET_LABELS,
    "floor": FLOOR_LABELS,
}

_UNIT_PAT = (
    r"(?:crores?|cr(?![a-z])|millions?|mn(?![a-z])|m(?![a-z])|"
    r"lakhs?|lacs?|l(?![a-z])|thousand|hazaar|hazar|k(?![a-z])|"
    r"करोड़(?![\u0900-\u097f])|करोड(?![\u0900-\u097f])|"
    r"लाख(?![\u0900-\u097f])|हज़ार(?![\u0900-\u097f])|हजार(?![\u0900-\u097f]))"
)

_NON_PRICE_SUFFIX_RE = re.compile(
    r"^\s*(?:bhk(?![a-z])|बीएचके|%|percent|am(?![a-z])|pm(?![a-z])|"
    r"yrs?(?![a-z])|years?(?![a-z])|साल|months?(?![a-z])|महीने|"
    r"mins?(?![a-z])|minutes?(?![a-z])|मिनट|hrs?(?![a-z])|hours?(?![a-z])|घंटे|"
    r"sq\.?\s*ft|sqft|वर्ग|"
    r"floor(?![a-z])(?!\s*(?:price|is|at|of|:|=|₹|\d))|"
    r"फ्लोर(?!\s*(?:मूल्य|कीमत|है|:|=|₹|\d))|"
    r"मंज़िल|मंजिल|days?(?![a-z])|दिन)",
    re.IGNORECASE,
)

_AMOUNT_RE = re.compile(
    rf"(?:₹|rs\.?|inr)?\s*(\d[\d,]*(?:\.\d+)?)\s*({_UNIT_PAT})?",
    re.IGNORECASE,
)

_NON_ASKING_PREFIX_RE = re.compile(
    r"(?<!\bfloor\s)(?<!\bminimum\s)(?<!\bmin\s)(?<!\blowest\s)(?<!\bbottom\s)"
    r"(?<!\btarget\s)(?<!\bgoal\s)(?<!\bsecret\s)(?<!\bconfidential\s)"
    r"(?<!फ्लोर\s)(?<!न्यूनतम\s)(?<!टारगेट\s)(?<!लक्ष्य\s)"
    r"(?<!सबसे\sकम\s)(?<!कम\sसे\sकम\s)"
    r"\bprice\b",
    re.IGNORECASE,
)


def normalize_digits(text: str) -> str:
    """Normalize NFKC, apostrophes, and Devanagari digits to ASCII."""
    if not text:
        return ""
    norm = unicodedata.normalize("NFKC", text).translate(_DEVANAGARI_DIGITS)
    return norm.replace("’", "'")


def unit_multiplier(unit: Optional[str]) -> Optional[int]:
    """Return INR multiplier for an English, Hinglish, or Devanagari unit."""
    u = (unit or "").strip().lower()
    if not u:
        return None
    if u.startswith("cr") or u in ("करोड़", "करोड"):
        return 10_000_000
    if u.startswith(("million", "mn")) or u == "m":
        return 1_000_000
    if u.startswith(("lakh", "lac")) or u == "l" or u == "लाख":
        return 100_000
    if u.startswith(("k", "thousand", "hazar", "hazaar")) or u in ("हज़ार", "हजार"):
        return 1_000
    return None


def _compute_amount(raw_num: str, unit: Optional[str], asking_price: Optional[int] = None) -> Optional[int]:
    cleaned = raw_num.replace(",", "")
    try:
        val = float(cleaned)
    except ValueError:
        return None
    if val <= 0:
        return None
    mult = unit_multiplier(unit)
    if mult is not None:
        if asking_price is not None and asking_price < 10_000:
            if mult == 10_000_000:
                return int(round(val * 100))
            if mult == 100_000:
                return int(round(val))
        return int(round(val * mult))
    # Bare formatted INR integer (e.g., 1,20,00,000 or 85,00,000)
    if "," in raw_num or val >= 10_000:
        return int(round(val))
    if asking_price is not None and asking_price >= 100_000 and val < 1_000:
        return int(round(val * 100_000))
    return int(round(val))


def parse_inr_amount(text: str, *, asking_price: Optional[int] = None) -> Optional[int]:
    """Parse an INR amount expression such as '95 लाख', '1.2 करोड़', '50 हज़ार', or '1,20,00,000'."""
    norm = normalize_digits(text)
    if not norm.strip():
        return None
    for match in _AMOUNT_RE.finditer(norm):
        tail = norm[match.end() : match.end() + 16]
        if _NON_PRICE_SUFFIX_RE.match(tail):
            continue
        amount = _compute_amount(match.group(1), match.group(2), asking_price=asking_price)
        if amount is not None and amount > 0:
            return amount
    return None


def _label_pattern(labels: Sequence[str] | str) -> str:
    items = LABEL_PRESETS[labels] if isinstance(labels, str) else tuple(labels)
    parts: list[str] = []
    for raw_label in items:
        lbl = normalize_digits(raw_label).strip().lower()
        if not lbl:
            continue
        if lbl == "price":
            parts.append(_NON_ASKING_PREFIX_RE.pattern)
        elif any("\u0900" <= ch <= "\u097f" for ch in lbl):
            escaped = re.escape(lbl).replace(r"\ ", r"\s+")
            parts.append(rf"(?<![A-Za-z0-9\u0900-\u097f]){escaped}(?![A-Za-z0-9\u0900-\u097f])")
        else:
            escaped = re.escape(lbl).replace(r"\ ", r"\s+").replace(r"\-", r"[- ]?")
            parts.append(rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])")
    return "|".join(parts)


def extract_labeled_price(text: str, labels: Sequence[str] | str) -> Optional[int]:
    """Extract the INR price attached to any label in *labels* (or preset name 'asking'|'target'|'floor')."""
    norm = normalize_digits(text)
    if not norm.strip():
        return None
    pat = _label_pattern(labels)
    if not pat:
        return None
    connector = r"(?:\s+(?:price|मूल्य|कीमत|amount|value|is|at|of|है|तक|से|above))*"
    m = re.search(
        rf"(?:{pat}){connector}\s*(?::|=|—|-)?\s*(?:₹|rs\.?|inr)?\s*(\d[\d,]*(?:\.\d+)?)\s*({_UNIT_PAT})?",
        norm,
        re.IGNORECASE,
    )
    if m:
        tail = norm[m.end() : m.end() + 16]
        if not _NON_PRICE_SUFFIX_RE.match(tail):
            amount = _compute_amount(m.group(1), m.group(2))
            if amount is not None and amount > 0:
                return amount

    # Handle Hindi postfix floor phrasing: "85 लाख से नीचे नहीं" / "85 लाख से कम नहीं"
    is_floor = labels == "floor" or (
        not isinstance(labels, str) and any(str(x).lower() in ("floor", "फ्लोर", "नीचे नहीं", "न्यूनतम") for x in labels)
    )
    if is_floor:
        m_post = re.search(
            rf"(?:₹|rs\.?|inr)?\s*(\d[\d,]*(?:\.\d+)?)\s*({_UNIT_PAT})?\s*(?:से\s*)?(?:नीचे\s+नहीं|कम\s+नहीं|se\s+neeche\s+nahi|se\s+kam\s+nahi)",
            norm,
            re.IGNORECASE,
        )
        if m_post:
            amount = _compute_amount(m_post.group(1), m_post.group(2))
            if amount is not None and amount > 0:
                return amount
    return None


def extract_floor_and_asking(text: str) -> tuple[Optional[int], Optional[int]]:
    """Return ``(floor_price, asking_price)`` extracted from multilingual text."""
    return (
        extract_labeled_price(text, "floor"),
        extract_labeled_price(text, "asking"),
    )


def extract_price_terms(text: str) -> dict[str, Optional[int]]:
    """Return asking, target, and floor prices extracted from multilingual text."""
    floor, asking = extract_floor_and_asking(text)
    target = extract_labeled_price(text, "target")
    return {
        "asking_price": asking,
        "target_price": target,
        "floor_price": floor,
    }


def extract_currency_amounts(text: str) -> list[int]:
    """Return all explicit currency/unit amounts found in *text* (ignoring bare small numbers)."""
    norm = normalize_digits(text)
    found: list[int] = []
    explicit_re = re.compile(
        rf"(?:(₹|rs\.?|inr)\s*)?(\d[\d,]*(?:\.\d+)?)\s*({_UNIT_PAT})?",
        re.IGNORECASE,
    )
    for m in explicit_re.finditer(norm):
        currency_mark, raw_num, unit = m.group(1), m.group(2), m.group(3)
        if not currency_mark and not unit and "," not in raw_num:
            continue
        tail = norm[m.end() : m.end() + 16]
        if _NON_PRICE_SUFFIX_RE.match(tail):
            continue
        amt = _compute_amount(raw_num, unit)
        if amt is not None and amt > 0:
            found.append(amt)
    return found
