"""Canonical E.164 identities. Only the provider adapter strips the leading plus."""
import re

import phonenumbers as pn


def e164(value: str, *, indian_local: bool = True) -> str:
    raw = str(value or "").strip()
    error = "Enter a valid WhatsApp number with its country code, e.g. +91 98765 43210."
    if len(raw) > 48 or not re.fullmatch(r"\+?[0-9 ()\-\u00a0]+", raw):
        raise ValueError(error)
    digits = re.sub(r"[^0-9]", "", raw)
    if raw.startswith("00"):
        digits = digits[2:]
    elif not raw.startswith("+") and len(digits) <= 10:
        if indian_local and re.fullmatch(r"[6-9][0-9]{9}", digits):
            digits = "91" + digits
        else:
            raise ValueError(error)
    if not re.fullmatch(r"[1-9][0-9]{7,14}", digits):
        raise ValueError(error)
    try:
        number = pn.parse("+" + digits, None)
    except pn.NumberParseException as exc:
        raise ValueError(error) from exc
    if not pn.is_valid_number(number):
        raise ValueError(error)
    return pn.format_number(number, pn.PhoneNumberFormat.E164)


def stored_phone(value: str) -> str:
    # Database and webhook numbers are international digits, even for shorter plans.
    raw = str(value or "").strip()
    if raw.isascii() and raw.isdigit() and len(raw) <= 10:
        try:
            return e164("+" + raw)
        except ValueError:
            pass
    return e164(raw)
