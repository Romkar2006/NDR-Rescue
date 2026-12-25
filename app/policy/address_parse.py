"""Local address parser. No LLM, no network.

Extracts line1, landmark and pincode from a customer message in English,
Hinglish, Hindi or Tamil. This keeps address data out of third-party AI logs.
"""

from __future__ import annotations

import re


class ParsedAddress(dict):
    """{line1, landmark, pincode, pincode_candidate, ok, reason, spans}.
    Supports key and attribute access."""

    _ATTRS = (
        "line1", "landmark", "pincode", "pincode_candidate",
        "ok", "reason", "spans",
    )

    def __init__(self, **kwargs):
        data = {k: kwargs.get(k) for k in self._ATTRS}
        data["ok"] = bool(data.get("ok"))
        data["reason"] = data.get("reason") or ""
        data["spans"] = data.get("spans") or {}
        super().__init__(data)

    def __getattr__(self, name):
        if name in self._ATTRS:
            return self.get(name)
        raise AttributeError(name)


_INTRO_RE = re.compile(
    r"^\s*(?:"
    r"the\s+address\s+is\s+wrong\.?\s*(?:it\s+is\s*)?"
    r"|address\s+is\s+wrong\.?\s*(?:it\s+is\s*)?"
    r"|house\s+no\.?\s+is\s+missing\.?\s*(?:full\s+address\s*[:\-]?\s*)?"
    r"|full\s+address\s*[:\-]?\s*"
    r"|address\s+galat\s+hai\.?\s*"
    r"|ghar\s+(?:ka\s+)?number\s+missing\s+tha\.?\s*"
    r"|मेरा\s+पता\s*(?:गलत\s+है|यह\s+है)?\s*[।.:]*\s*"
    r"|पता\s+गलत\s+है\s*[।.]?\s*"
    r"|முகவரி\s+தவறு\s*\.?\s*"
    r"|என்\s+முகவரி\s*:?\s*"
    r")",
    re.IGNORECASE,
)

_PIN_KEY_RE = re.compile(
    r"(?:(?<![A-Za-z])(?:pincode|pin\s*code|pin)|पिनकोड|पिन|பின்கோடு)"
    r"\s*[:\-]?\s*(\d{4,7})",
    re.IGNORECASE,
)

# "560038", "411021 hai", "it is 400021", "Sorry, 411021 hai"
_PIN_BARE_RE = re.compile(
    r"^(?:sorry[,\s]+)?(?:it\s+is|it'?s|is|hai)?\s*(\d{4,7})"
    r"\s*(?:hai|है|ஆம்)?\s*[.!]?$",
    re.IGNORECASE,
)

_LANDMARK_PREFIX_RE = re.compile(
    r"^(?:near|behind|beside|opposite|next\s+to|in\s+front\s+of"
    r"|landmark|लैंडमार्क|லேண்ட்மார்க்)\s*[:\-]?\s*(.+?)\s*$",
    re.IGNORECASE,
)

_LANDMARK_SUFFIX_RE = re.compile(
    r"^(.+?)\s+(?:ke\s+paas|ke\s+pass|ke\s+nazdik|ke\s+samne|ke\s+peeche"
    r"|ke\s+bagal|के\s+पास|के\s+सामने|के\s+पीछे|के\s+बगल"
    r"|அருகில்|பக்கத்தில்|எதிரில்|பின்புறம்)\s*[.!]?\s*$",
    re.IGNORECASE,
)

_TRAILING_GLUE_RE = re.compile(r"\s+(?:hai|है|ஆம்)\s*$", re.IGNORECASE)

_FILLERS = {
    "sorry", "yes", "correct", "yes, correct", "yes correct", "ok", "okay",
    "haan", "haan ji", "haanji", "haan sahi hai", "sahi hai",
    "हाँ", "हाँ सही है", "जी हाँ", "सही है",
    "ஆம்", "ஆம் சரி", "சரி",
    # correction words that open a second message
    "மன்னிக்கவும்", "माफ़ कीजिए", "माफ कीजिए", "माफ़ कीजिये",
}

_PINCODE_VALID_RE = re.compile(r"^[1-9]\d{5}$")


def _clean_landmark(value: str) -> str:
    value = _TRAILING_GLUE_RE.sub("", value.strip())
    return value.strip(" .!?;,")


def _match_landmark(segment: str) -> str | None:
    m = _LANDMARK_PREFIX_RE.match(segment)
    if m:
        value = _clean_landmark(m.group(1))
        return value or None
    m = _LANDMARK_SUFFIX_RE.match(segment)
    if m:
        value = _clean_landmark(m.group(1))
        return value or None
    return None


def parse_address_local(text) -> ParsedAddress:
    """Parse an address message. Never raises. Never uses the network or LLM."""
    if not isinstance(text, str) or not text.strip():
        return ParsedAddress(reason="not_address")
    original = text.strip()
    try:
        segments = [s.strip() for s in original.split(",")]
        line1_parts: list[str] = []
        line1_spans: list[str] = []
        landmark: str | None = None
        landmark_span: str | None = None
        candidate: str | None = None
        pincode_span: str | None = None

        for idx, raw in enumerate(segments):
            seg = raw.strip()
            if not seg:
                continue
            if idx == 0:
                seg = _INTRO_RE.sub("", seg, count=1).strip()
                if not seg:
                    continue
            seg = seg.strip(" .!?;।")
            if not seg:
                continue

            m = _PIN_KEY_RE.search(seg)
            if m:
                if candidate is None:
                    candidate = m.group(1)
                    pincode_span = candidate
                continue

            m = _PIN_BARE_RE.match(seg)
            if m:
                if candidate is None:
                    candidate = m.group(1)
                    pincode_span = candidate
                continue

            lm = _match_landmark(seg)
            if lm and landmark is None:
                landmark = lm
                landmark_span = seg
                continue

            low = seg.lower()
            if low in _FILLERS:
                continue

            line1_parts.append(seg)
            line1_spans.append(seg)

        # A single plain segment with no address signal is not an address.
        # This keeps normal chat text out of the [ADDRESS] span.
        if (
            len(segments) == 1
            and len(line1_parts) == 1
            and landmark is None
            and candidate is None
        ):
            line1_parts = []
            line1_spans = []

        line1 = ", ".join(line1_parts) if line1_parts else None
        pincode = candidate if candidate and _PINCODE_VALID_RE.fullmatch(candidate) else None

        spans: dict[str, str] = {}
        if line1_spans:
            spans["line1_span"] = ", ".join(line1_spans)
        if landmark_span:
            spans["landmark_span"] = landmark_span
        if pincode_span:
            spans["pincode_span"] = pincode_span

        if line1 is None and landmark is None:
            if pincode:
                reason = "pincode_only"
            elif candidate:
                reason = "bad_pincode_length"
            else:
                reason = "not_address"
            ok = False
        elif line1 is None:
            reason = "missing_line1"
            ok = False
        elif landmark is None:
            reason = "missing_landmark"
            ok = False
        elif pincode is None:
            reason = "bad_pincode_length" if candidate else "missing_pincode"
            ok = False
        else:
            reason = "ok"
            ok = True

        return ParsedAddress(
            line1=line1,
            landmark=landmark,
            pincode=pincode,
            pincode_candidate=candidate,
            ok=ok,
            reason=reason,
            spans=spans,
        )
    except Exception:
        return ParsedAddress(reason="not_address")
