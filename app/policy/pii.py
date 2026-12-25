"""PII masking for the LLM, logs and TMS snippets. Pure functions."""

from __future__ import annotations

import re
from typing import Any

from app.policy.address_parse import parse_address_local

# Indian mobile with optional +91 / 91 prefix.
PHONE_RE = re.compile(r"(?<!\d)(?:\+?91[\-\s]?)?[6-9]\d{9}(?!\d)")
# Any other long digit run (8+ digits) that is not a phone.
LONG_NUM_RE = re.compile(r"(?<!\d)\d{8,}(?!\d)")
# Standalone 6-digit number (pincode shape, no leading zero).
PIN_RE = re.compile(r"(?<!\d)[1-9]\d{5}(?!\d)")

_SECRET_KEYS = {
    "tms_api_key", "api_key", "apikey", "authorization", "token",
    "password", "secret", "phone", "mobile", "line1", "landmark",
    "pincode", "name", "customer_name", "address", "customer", "email",
}
_SECRET_SUBSTRINGS = ("api_key", "secret", "password", "token", "authorization")


def _mask_phone(text: str) -> str:
    return PHONE_RE.sub("[PHONE]", text)


def _mask_numbers(text: str) -> str:
    text = _mask_phone(text)
    text = LONG_NUM_RE.sub("[NUM]", text)
    text = PIN_RE.sub("[PIN]", text)
    return text


# Words that show a message is about an address even when the parser found
# no landmark or pincode yet.
_ADDRESS_SIGNAL_WORDS = (
    "address", "pata", "पता", "मुखपता", "முகவரி", "house", "flat",
    "plot", "sector", "nagar", "colony", "lane", "cross", "apartment", "road",
    "street", "floor", "block", "landmark", "pincode", "pin code", "पिनकोड",
    "பின்கோடு",
)


def _looks_like_address(text: str, parsed: dict) -> bool:
    """True only when the parser found address parts or the text names one."""
    if parsed.get("ok") or parsed.get("landmark"):
        return True
    if parsed.get("pincode") or parsed.get("pincode_candidate"):
        return True
    low = text.lower()
    return any(word in low for word in _ADDRESS_SIGNAL_WORDS)


def redact_for_llm(text) -> str:
    """Mask phone, pincode and address spans before text goes to the LLM.

    Address spans are replaced only when the message looks like an address
    (parser found parts, or it names an address). Plain chat with a comma
    ("Haan chahiye, parso subah") keeps its date and slot words. Phones,
    long digit runs and 6-digit pincodes are always masked. Never throws.
    """
    if not isinstance(text, str):
        return ""
    try:
        out = text
        parsed = parse_address_local(text)
        if _looks_like_address(text, parsed):
            spans = parsed.get("spans") or {}
            replacements = []
            for key, label in (
                ("line1_span", "[ADDRESS]"),
                ("landmark_span", "[ADDRESS]"),
                ("pincode_span", "[PIN]"),
            ):
                span = spans.get(key)
                if isinstance(span, str) and span.strip():
                    replacements.append((span, label))
            # Replace longer spans first so a line1 span that contains a shorter
            # span is not split.
            for span, label in sorted(replacements, key=lambda x: -len(x[0])):
                out = out.replace(span, label)
        out = _mask_numbers(out)
        return out
    except Exception:
        try:
            return _mask_numbers(text)
        except Exception:
            return "[REDACTED]"


def _key_is_secret(key: str) -> bool:
    low = key.lower()
    if low in _SECRET_KEYS:
        return True
    return any(sub in low for sub in _SECRET_SUBSTRINGS)


def redact_for_log(value) -> Any:
    """Recursive redaction for logs and stored meta. Never throws."""
    try:
        if isinstance(value, str):
            return _mask_numbers(value)
        if isinstance(value, dict):
            out = {}
            for key, item in value.items():
                key_str = str(key)
                if _key_is_secret(key_str):
                    out[key_str] = "[REDACTED]"
                else:
                    out[key_str] = redact_for_log(item)
            return out
        if isinstance(value, (list, tuple)):
            return [redact_for_log(item) for item in value]
        if isinstance(value, (int, float, bool)) or value is None:
            return value
        return _mask_numbers(str(value))
    except Exception:
        return "[REDACTED]"


# Alias used in the hard rules and by the Lead for log records.
redact_obj = redact_for_log

# Default allowlist for TMS response snippets kept in DB and logs.
# Never includes name, phone, line1, landmark, pincode or address.
SAFE_KEYS = {
    "ok", "status", "http_status", "detail", "idempotency_key",
    "date", "slot", "note", "mode", "reason", "city", "brand", "address",
    "payment_mode", "next_attempt", "opted_out", "attempt_no",
    "reason_code", "page", "per_page", "total", "next_page",
    "serviceable", "valid",
}


def safe_json_snippet(obj, allow_keys=None) -> Any:
    """Keep only allowlisted keys, so raw shipment data cannot leak."""
    allowed = set(SAFE_KEYS if allow_keys is None else allow_keys)

    def _walk(item):
        if isinstance(item, dict):
            out = {}
            for key, value in item.items():
                key_str = str(key)
                if key_str not in allowed:
                    continue
                if isinstance(value, (dict, list, tuple)):
                    out[key_str] = _walk(value)
                elif isinstance(value, str):
                    out[key_str] = _mask_numbers(value)
                else:
                    out[key_str] = value
            return out
        if isinstance(item, (list, tuple)):
            return [_walk(x) for x in item]
        if isinstance(item, str):
            return _mask_numbers(item)
        return item

    try:
        return _walk(obj)
    except Exception:
        return {}
