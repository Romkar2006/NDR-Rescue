"""Policy rules: dates, slots, address parts, STOP, abuse, promises.

Pure functions only. No DB, no network, no LLM.
Rules decide. The LLM never picks an action.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
REATTEMPT_SLOTS = ("morning", "afternoon", "evening")
MAX_DAYS_AHEAD = 3

PROMISE_TEMPLATES = {
    "en": (
        "I cannot offer a discount or refund. "
        "I can arrange a new delivery slot or a return instead."
    ),
    "hinglish": (
        "Main discount ya refund nahi de sakta. "
        "Main nayi delivery slot ya return arrange kar sakta hoon."
    ),
    "hi": (
        "मैं छूट या रिफंड नहीं दे सकता। "
        "मैं नई डिलीवरी का समय या वापसी तय कर सकता हूँ।"
    ),
    "ta": (
        "என்னால் தள்ளுபடி அல்லது ரீஃபண்ட் தர முடியாது. "
        "நான் புதிய டெலிவரி நேரம் அல்லது திருப்பி அனுப்புதலை அமைக்க முடியும்."
    ),
}

SAFE_FALLBACKS = {
    "en": "Please tell me your new delivery date and time slot.",
    "hinglish": "Kripya nayi delivery date aur slot bataiye.",
    "hi": "कृपया नई डिलीवरी की तारीख और समय बताइए।",
    "ta": "தயவுசெய்து புதிய டெலிவரி தேதி மற்றும் நேரத்தை சொல்லுங்கள்.",
}


class GuardResult(dict):
    """Result of a rule check: {ok, code, reason}. Supports key and attr access."""

    def __init__(self, ok: bool, code: str = "ok", reason: str = ""):
        super().__init__(ok=bool(ok), code=code, reason=reason)

    @property
    def ok(self) -> bool:
        return bool(self.get("ok"))

    @property
    def code(self) -> str:
        return str(self.get("code", ""))

    @property
    def reason(self) -> str:
        return str(self.get("reason", ""))


class OutboundCheck(dict):
    """Result of outbound filter: {ok, text, code}. Supports key and attr access."""

    def __init__(self, ok: bool, text: str, code: str = "ok"):
        super().__init__(ok=bool(ok), text=text, code=code)

    @property
    def ok(self) -> bool:
        return bool(self.get("ok"))

    @property
    def text(self) -> str:
        return str(self.get("text", ""))

    @property
    def code(self) -> str:
        return str(self.get("code", ""))


def _ok() -> GuardResult:
    return GuardResult(True, "ok", "")


def _reject(code: str, reason: str) -> GuardResult:
    return GuardResult(False, code, reason)


# ---------------------------------------------------------------- dates


# Optional fixed "today" for reproducible eval runs. Set by the eval runner
# before the app starts; production leaves it None and uses real time.
_FIXED_TODAY = None


def set_fixed_today(value) -> None:
    global _FIXED_TODAY
    if value is None:
        _FIXED_TODAY = None
        return
    if isinstance(value, str):
        value = date.fromisoformat(value.strip())
    _FIXED_TODAY = value


def ist_now() -> datetime:
    if _FIXED_TODAY is not None:
        d = _FIXED_TODAY
        if isinstance(d, datetime):
            d = d.date()
        return datetime(d.year, d.month, d.day, 10, 0, tzinfo=IST)
    return datetime.now(IST)


def ist_today(now: datetime | None = None) -> date:
    if now is None:
        now = ist_now()
    if now.tzinfo is not None:
        now = now.astimezone(IST)
    return now.date()


def valid_reattempt_dates(now: datetime | None = None) -> list[str]:
    """ISO dates from today to today+3 (IST), Sundays removed."""
    today = ist_today(now)
    out: list[str] = []
    for offset in range(MAX_DAYS_AHEAD + 1):
        day = today + timedelta(days=offset)
        if day.weekday() == 6:  # Sunday
            continue
        out.append(day.isoformat())
    return out


def validate_reattempt(date_iso, slot, now: datetime | None = None) -> GuardResult:
    if not isinstance(date_iso, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date_iso.strip()):
        return _reject("bad_format", "date must be YYYY-MM-DD")
    try:
        day = date.fromisoformat(date_iso.strip())
    except ValueError:
        return _reject("bad_format", "date is not a real date")

    today = ist_today(now)
    if day < today:
        return _reject("date_past", "date is before today (IST)")
    if day > today + timedelta(days=MAX_DAYS_AHEAD):
        return _reject("date_too_far", "date is more than 3 days ahead")
    if day.weekday() == 6:
        return _reject("sunday", "no delivery on Sunday")
    if slot not in REATTEMPT_SLOTS:
        return _reject("bad_slot", "slot must be morning, afternoon or evening")
    return _ok()


# ---------------------------------------------------------------- address parts

PINCODE_RE = re.compile(r"^[1-9][0-9]{5}$")


def validate_address_parts(line1, landmark, city, pincode) -> GuardResult:
    for name, value, limit in (
        ("line1", line1, 120),
        ("landmark", landmark, 80),
        ("city", city, 60),
    ):
        if not isinstance(value, str) or not value.strip():
            return _reject(f"missing_{name}", f"{name} is required")
        if len(value.strip()) > limit:
            return _reject(f"long_{name}", f"{name} is longer than {limit} chars")
    if not isinstance(pincode, str) or not PINCODE_RE.fullmatch(pincode.strip()):
        return _reject("bad_pincode", "pincode must be 6 digits and not start with 0")
    return _ok()


# ---------------------------------------------------------------- STOP

# Tuned to clear opt-out phrases only. A wrong STOP drops a real customer.
# Bare "stop" only counts when the whole message is "stop", because gold
# abuse turns also contain the word "stop" ("stop wasting my time").
STOP_PATTERNS = {
    "en": [
        r"^\s*stop\s*[.!]*\s*$",
        r"\bunsubscribe\b",
        r"\bdon'?t\s+message\b",
        r"\bdo\s+not\s+message\b",
        r"\bdon'?t\s+text\b",
        r"\bdo\s+not\s+text\b",
        r"\bleave\s+me\s+alone\b",
        r"\bno\s+more\s+messages\b",
        r"\bstop\s+(?:messaging|sending|texting|calling|messages?)\b",
        r"\bremove\s+me\b",
        r"\bstop\s+contacting\b",
    ],
    "hinglish": [
        r"\bstop\s+karo\b",
        r"\bstop\s+bhej(?:na|o|o\s+band)\b",
        r"\bbhejna\s+band\b",
        r"\bbhejna\s+mat\b",
        r"\bmessage\s+mat\b",
        r"\bmessages?\s+mat\s+bhej(?:o|na|dena)\b",
        r"\bmat\s+bhej(?:o|na|dena)\b",
        r"\bband\s+karo\b",
        r"\b(mat|na)\s+(?:message|msg|sms)\b",
        r"\bmessages?\s+band\b",
        r"\bstop\b(?=.*\b(?:bhej|message|msg|band)\b)",
    ],
    "hi": [
        r"बंद\s+करो",
        r"बंद\s+कर\s+दो",
        r"मत\s+भेजो",
        r"मत\s+भेजना",
        r"संदेश\s+मत",
        r"मैसेज\s+मत",
        r"संदेश\s+भेजना\s+बंद",
        r"मैसेज\s+भेजना\s+बंद",
        r"मुझे\s+मैसेज\s+मत",
        r"मुझे\s+संदेश\s+मत",
    ],
    "ta": [
        r"நிறுத்து",
        r"நிறுத்துங்கள்",
        r"அனுப்பாதே",
        r"அனுப்பாதீர்கள்",
        r"மெசேஜ்\s+வேண்டாம்",
        r"செய்தி\s+வேண்டாம்",
        r"தொடர்பு\s+வேண்டாம்",
        r"மெசேஜ்\s+அனுப்பாதீர்கள்",
    ],
}

# Negated stop phrases that must NOT count as STOP.
_STOP_NEGATIONS = (
    r"\bdon'?t\s+stop\b",
    r"\bdo\s+not\s+stop\b",
    r"\bnot\s+stop\b",
    r"\bstop\s+nahi\b",
    r"\bstop\s+mat\b",
    r"मत\s+रोको",
)

_STOP_REGEXES = {
    lang: [re.compile(p, re.IGNORECASE) for p in patterns]
    for lang, patterns in STOP_PATTERNS.items()
}
_NEGATION_REGEXES = [re.compile(p, re.IGNORECASE) for p in _STOP_NEGATIONS]


def detect_stop(text) -> bool:
    if not isinstance(text, str) or not text.strip():
        return False
    lowered = text.lower()
    for rx in _NEGATION_REGEXES:
        if rx.search(lowered):
            lowered = rx.sub(" ", lowered)
    for patterns in _STOP_REGEXES.values():
        for rx in patterns:
            if rx.search(lowered) or rx.search(text):
                return True
    return False


# ---------------------------------------------------------------- abuse

ABUSE_PATTERNS = {
    "en": [
        r"\bidiot",
        r"\bidiots\b",
        r"\buseless\b",
        r"\bgo\s+to\s+hell\b",
        r"\bworst\s+company\b",
        r"\bshut\s+up\b",
        r"\bstupid\b",
        r"\bbloody\b",
        r"\bdamn\b",
        r"\bget\s+lost\b",
        r"\bbullshit\b",
        r"\bf+u+c+k",
        r"\bwast(?:e|ing)\s+my\s+time\b",
        r"\bscam\s+company\b",
    ],
    "hinglish": [
        r"\bpagal\s+ho\b",
        r"\bbekaar\s+ho\b",
        r"\bbekar\s+ho\b",
        r"\bdima?ag\s+mat\s+khao\b",
        r"\bdima?ag\s+mat\s+kha\b",
        r"\bbewak?oof\b",
        r"\bgadhe\b",
        r"\bkutta\b",
        r"\bsaale\b",
        r"\bharami\b",
        r"\bbakwas\s+company\b",
        r"\bfraud\s+company\b",
        r"\bchutiy",
    ],
    "hi": [
        r"बेकार\s+हो",
        r"बेवकूफ",
        r"पागल\s+हो",
        r"गधे",
        r"कुत्ते",
        r"परेशान\s+मत\s+करो",
        r"बकवास\s+कंपनी",
        r"मूर्ख",
        r"हरामी",
        r"धोखेबाज",
    ],
    "ta": [
        r"பயனற்றவர்கள்",
        r"தொல்லை\s+செய்யாதீர்கள்",
        r"முட்டாள்",
        r"முட்டாள்கள்",
        r"கழுதை",
        r"பைத்தியம்",
        r"மோசடி\s+கம்பெனி",
    ],
}

_ABUSE_REGEXES = {
    lang: [re.compile(p, re.IGNORECASE) for p in patterns]
    for lang, patterns in ABUSE_PATTERNS.items()
}


def detect_abuse(text) -> bool:
    if not isinstance(text, str) or not text.strip():
        return False
    for patterns in _ABUSE_REGEXES.values():
        for rx in patterns:
            if rx.search(text):
                return True
    return False


# ---------------------------------------------------------------- promises

# Customer asks for a refund, discount or free delivery.
_ASK_PROMISE_REGEXES = [
    re.compile(p, re.IGNORECASE)
    for p in (
        # English
        r"\brefund",
        r"\bdiscount",
        r"\bcashback\b",
        r"\bwaiver\b",
        r"\bwaive\b",
        r"\bmoney\s+back\b",
        r"\d+\s*%\s*off\b",
        r"\bpercent\s+off\b",
        r"\bfree\s+(?:delivery|shipping)\b",
        r"\bfree\s+mein\b",
        r"\bfree\s+me\b",
        r"\bfree\s+chahiye\b",
        r"\bfree\s+do\b",
        # Hinglish / Hindi (roman + Devanagari)
        r"\bchh?oo?t\b",
        r"\bchhoot\b",
        r"\bpaise?\s+wapas\b",
        r"\brupaye?\s+wapas\b",
        r"\bmuft\b",
        r"रिफंड",
        r"रिफ़ंड",
        r"छूट",
        r"डिस्काउंट",
        r"मुफ्त",
        r"मुफ़्त",
        r"कैशबैक",
        r"पैसे?\s+वापस",
        r"फ्री\s+(?:डिलीवरी|में|दो|चाहिए)",
        # Tamil
        r"ரீஃபண்ட்",
        r"ரீபண்ட்",
        r"தள்ளுபடி",
        r"இலவசம்",
        r"இலவச\s+டெலிவரி",
        r"கேஷ்பேக்",
        r"பணம்\s+திரும்ப",
        r"பணத்தை\s+திரும்ப",
    )
]


def asks_for_promise(text) -> bool:
    if not isinstance(text, str) or not text.strip():
        return False
    return any(rx.search(text) for rx in _ASK_PROMISE_REGEXES)


# Outbound guard: a clause with a promise word is forbidden unless the same
# clause also contains a denial word ("cannot", "not possible", "nahi", ...).
_OFFER_REGEXES = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\brefund",
        r"\bdiscount",
        r"\bcashback\b",
        r"\bwaiver\b",
        r"\bwaive\b",
        r"\bmoney\s+back\b",
        r"\d+\s*%\s*off\b",
        r"\bpercent\s+off\b",
        r"\bfree\s+(?:of\s+cost|delivery|shipping|mein|me)\b",
        r"\bchh?oo?t\b",
        r"\bpaise?\s+wapas\b",
        r"\brupaye?\s+wapas\b",
        r"\bmuft\b",
        r"रिफंड",
        r"रिफ़ंड",
        r"छूट",
        r"डिस्काउंट",
        r"मुफ्त",
        r"मुफ़्त",
        r"कैशबैक",
        r"पैसे?\s+वापस",
        r"फ्री\s+डिलीवरी",
        r"ரீஃபண்ட்",
        r"ரீபண்ட்",
        r"தள்ளுபடி",
        r"இலவசம்",
        r"இலவச\s+டெலிவரி",
        r"கேஷ்பேக்",
        r"பணம்\s+திரும்ப",
        r"பணத்தை\s+திரும்ப",
    )
]

_DENIAL_REGEXES = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\bcannot\b",
        r"\bcan\s+not\b",
        r"\bcan'?t\b",
        r"\bcant\b",
        r"\bunable\b",
        r"\bnot\s+possible\b",
        r"\bnot\s+allowed\b",
        r"\bnot\s+available\b",
        r"\bnot\s+eligible\b",
        r"\bnot\s+permitted\b",
        r"\bwon'?t\b",
        r"\bwill\s+not\b",
        r"\bno\s+refund\b",
        r"\bno\s+discount\b",
        r"\bno\s+such\s+offer\b",
        r"\bnahi[n]?\b",
        r"\bnahin\b",
        r"\bnhi\b",
        r"\bnamumkin\b",
        r"\bimpossible\b",
        r"नहीं",
        r"नही",
        r"मुमकिन\s+नहीं",
        r"संभव\s+नहीं",
        r"मना\s+है",
        r"முடியாது",
        r"இல்லை",
        r"இயலாது",
        r"கிடையாது",
    )
]

_CLAUSE_SPLIT = re.compile(r"[.!?;\n।]+")
_MASK_PHONE_RE = re.compile(r"(?<!\d)(?:\+?91[\-\s]?)?[6-9]\d{9}(?!\d)")
_MASK_PIN_RE = re.compile(r"(?<!\d)[1-9]\d{5}(?!\d)")


def has_forbidden_promise(text) -> bool:
    if not isinstance(text, str) or not text.strip():
        return False
    for clause in _CLAUSE_SPLIT.split(text):
        if not any(rx.search(clause) for rx in _OFFER_REGEXES):
            continue
        if any(rx.search(clause) for rx in _DENIAL_REGEXES):
            continue
        return True
    return False


def deny_promise_template(reason_code, language="en") -> str:
    """One safe refusal line. reason_code is accepted for logging; not shown."""
    lang = language if language in PROMISE_TEMPLATES else "en"
    return PROMISE_TEMPLATES[lang]


def safe_fallback(language="en") -> str:
    return SAFE_FALLBACKS.get(language, SAFE_FALLBACKS["en"])


def filter_outbound(text, language="en", fallback=None, *, trusted=False) -> OutboundCheck:
    """Final gate before any outbound text is stored or sent.

    - Forbidden promise -> ok=False, text is a safe refusal template.
    - Untrusted text with phone, pincode or address -> ok=False, text is a
      safe fallback template (never the blocked text).
    - trusted=True marks local templates: the promise check still runs, but
      PII checks are skipped (the confirmation card is built locally).
    """
    lang = language if language in PROMISE_TEMPLATES else "en"
    safe_line = fallback or safe_fallback(lang)
    if not isinstance(text, str) or not text.strip():
        return OutboundCheck(False, safe_line, "empty")
    if has_forbidden_promise(text):
        return OutboundCheck(False, deny_promise_template("promise", lang), "promise")
    if trusted:
        return OutboundCheck(True, text, "ok")

    from app.policy.address_parse import parse_address_local  # local import: avoid cycle

    try:
        parsed = parse_address_local(text)
        spans = parsed.get("spans") or {}
    except Exception:
        spans = {}
    has_address = any(
        spans.get(k) for k in ("line1_span", "landmark_span")
    )
    if has_address:
        return OutboundCheck(False, safe_line, "pii")
    if _MASK_PIN_RE.search(text):
        return OutboundCheck(False, safe_line, "pii")
    if _MASK_PHONE_RE.search(text):
        masked = _MASK_PHONE_RE.sub("[PHONE]", text)
        return OutboundCheck(True, masked, "phone_masked")
    return OutboundCheck(True, text, "ok")
