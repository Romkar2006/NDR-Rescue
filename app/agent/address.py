"""Small helpers over the local address parser (policy.address_parse)."""

from __future__ import annotations

from app.policy.address_parse import parse_address_local


def normalize_part(value) -> str:
    """Collapse spaces and strip edge punctuation. Keeps digits and words."""
    if not isinstance(value, str):
        return ""
    return " ".join(value.split()).strip(" .,;:")


def build_address_payload(line1, landmark, city, pincode) -> dict:
    return {
        "line1": normalize_part(line1),
        "landmark": normalize_part(landmark),
        "city": normalize_part(city),
        "pincode": normalize_part(pincode),
    }


def latest_full_address(history: list[dict]) -> dict | None:
    """Latest customer message that parses as a full address, if any.

    History text is masked for the LLM, so this is a fallback only. The main
    source of pending values is the message meta from the confirm question.
    """
    for item in reversed(history or []):
        if not isinstance(item, dict):
            continue
        if item.get("sender") not in ("customer", "bot"):
            continue
        parsed = parse_address_local(item.get("text") or "")
        if parsed.ok:
            return {
                "line1": parsed.line1,
                "landmark": parsed.landmark,
                "pincode": parsed.pincode,
            }
    return None


def draft_from_parse(parsed, previous: dict | None = None) -> dict | None:
    """Merge a partial parse into a draft. Returns None when nothing is saved."""
    prev = previous or {}
    line1 = parsed.get("line1") or prev.get("line1")
    landmark = parsed.get("landmark") or prev.get("landmark")
    pincode = parsed.get("pincode") or prev.get("pincode")
    if parsed.get("pincode_candidate") and not parsed.get("pincode"):
        # A new pincode was given but it is not a valid 6-digit pincode.
        pincode = None
    if not (line1 or landmark or pincode):
        return None
    return {
        "type": "address_draft",
        "line1": line1 or None,
        "landmark": landmark or None,
        "pincode": pincode or None,
    }
