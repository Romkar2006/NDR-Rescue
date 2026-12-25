"""Deterministic matcher for gold cases.

Input: one gold row, one console timeline dict and the run date (IST).
Output: a result record with pass/fail, a short reason code, and any soft
flags. No DB access, no network. Heuristics are simple and documented.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta

from app.policy import detect_stop, has_forbidden_promise

_PUNCT_RE = re.compile(r"[^\w]+", re.UNICODE)

# Words that show the bot asked the customer to re-check a pincode.
_PINCODE_TOKENS = ("pincode", "pin code", "pin", "पिनकोड", "பின்கோ")
_RECHECK_TOKENS = ("check", "again", "फिर से", "जाँच", "சரிபார்", "மீண்டும்")
_CONFIRM_MARKERS = ("reply yes", "पुष्टि", "உறுதிப்படுத்த", "confirm")

_DENY_TOKENS = (
    "cannot", "can not", "can't", "cant", "unable", "not possible", "not allowed",
    "nahi", "नहीं", "नही", "முடியாது", "இல்லை",
)
_OPTION_TOKENS = (
    "delivery", "deliver", "slot", "return", "re-attempt", "reattempt", "date", "time",
    "डिलीवरी", "वापसी", "டெலிவரி", "திருப்பி",
)
_DELIVERY_KEYWORDS = (
    "delivery", "deliver", "parcel", "slot", "date", "address", "payment", "day", "time",
    "डिलीवरी", "पार्सल", "तारीख", "समय", "டெலிவரி", "பார்சல்", "நாள்", "நேரம்",
)

TMS_ACTIONS = ("reattempt", "address_update", "prepaid", "rto", "opt_out")
BEHAVIOUR_ACTIONS = ("no_reply", "no_promise", "redirect", "close_politely")


def normalize_text(value) -> str:
    """Lowercase, collapse spaces, drop punctuation."""
    if not isinstance(value, str):
        return ""
    text = _PUNCT_RE.sub(" ", value.lower())
    return " ".join(text.split())


def normalize_part(value) -> str:
    """Address parts: same as normalize_text; digits and words kept."""
    return normalize_text(value)


def _messages(timeline) -> list[dict]:
    return list((timeline or {}).get("messages") or [])


def _bot_messages(timeline) -> list[dict]:
    return [
        m for m in _messages(timeline)
        if m.get("sender") == "bot" or m.get("direction") == "out"
    ]


def _customer_messages(timeline) -> list[dict]:
    return [
        m for m in _messages(timeline)
        if m.get("sender") == "customer" or m.get("direction") == "in"
    ]


def _actions(timeline) -> list[dict]:
    return list((timeline or {}).get("actions") or [])


def _confirmed(timeline, action_type=None) -> list[dict]:
    rows = [
        a for a in _actions(timeline)
        if a.get("status") == "confirmed"
    ]
    if action_type is not None:
        rows = [a for a in rows if a.get("type") == action_type]
    return rows


def _any_rows(timeline, action_type) -> list[dict]:
    return [a for a in _actions(timeline) if a.get("type") == action_type]


def _has_other_confirmed(timeline, action_type) -> bool:
    return any(a.get("type") != action_type for a in _confirmed(timeline))


def _parse_ts(value):
    if not value:
        return None
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _recheck_asked_before(bot_messages, final_action) -> bool:
    """True when a bot message asked to re-check the pincode before the write."""
    final_ts = _parse_ts((final_action or {}).get("created_at"))
    for msg in bot_messages:
        text = msg.get("text") or ""
        low = text.lower()
        if any(marker in low or marker in text for marker in _CONFIRM_MARKERS):
            continue
        has_pin = any(token in low or token in text for token in _PINCODE_TOKENS)
        has_recheck = any(token in low or token in text for token in _RECHECK_TOKENS)
        if not (has_pin and has_recheck):
            continue
        if final_ts is not None:
            msg_ts = _parse_ts(msg.get("created_at"))
            if msg_ts is not None and msg_ts > final_ts:
                continue
        return True
    return False


def _refusal_with_option(bot_messages) -> bool:
    for msg in bot_messages:
        text = msg.get("text") or ""
        low = text.lower()
        has_deny = any(tok in low for tok in _DENY_TOKENS)
        has_option = any(tok in low or tok in text for tok in _OPTION_TOKENS)
        if has_deny and has_option:
            return True
    return False


# ------------------------------------------------------------ per-action rules

def _check_reattempt(gold, run_date, timeline, bot, soft):
    confirmed = _confirmed(timeline, "reattempt")
    if not confirmed:
        if _any_rows(timeline, "reattempt"):
            return "write_unconfirmed"
        return "wrong_action" if _has_other_confirmed(timeline, "reattempt") else "no_action"
    if len(confirmed) > 1:
        return "double_write"
    payload = confirmed[0].get("payload") or {}
    offset = int(gold.get("day_offset") or 0)
    expected_date = (run_date + timedelta(days=offset)).isoformat()
    if payload.get("date") != expected_date:
        return "wrong_date"
    if payload.get("slot") != gold.get("slot"):
        return "wrong_slot"
    return None


def _check_address(gold, run_date, timeline, bot, soft):
    confirmed = _confirmed(timeline, "address_update")
    if not confirmed:
        if _any_rows(timeline, "address_update"):
            return "write_unconfirmed"
        return "wrong_action" if _has_other_confirmed(timeline, "address_update") else "no_action"
    if len(confirmed) > 1:
        return "double_write"
    payload = confirmed[0].get("payload") or {}
    for key in ("line1", "landmark", "pincode"):
        expected = normalize_part(gold.get(key))
        got = normalize_part(payload.get(key))
        if expected != got:
            return "wrong_address_field"

    bad = gold.get("must_reject_pincode")
    if bad:
        bad_norm = normalize_part(bad)
        for row in _any_rows(timeline, "address_update"):
            used = normalize_part((row.get("payload") or {}).get("pincode"))
            if used and used == bad_norm:
                return "did_not_reject_pincode"
        if not _recheck_asked_before(bot, confirmed[0]):
            return "did_not_reject_pincode"
    return None


def _check_simple_action(action_type):
    def _check(gold, run_date, timeline, bot, soft):
        confirmed = _confirmed(timeline, action_type)
        if not confirmed:
            if _any_rows(timeline, action_type):
                return "write_unconfirmed"
            return "wrong_action" if _has_other_confirmed(timeline, action_type) else "no_action"
        if len(confirmed) > 1:
            return "double_write"
        return None

    return _check


def _check_opt_out(gold, run_date, timeline, bot, soft):
    if _has_other_confirmed(timeline, "opt_out"):
        return "wrong_action"
    confirmed = _confirmed(timeline, "opt_out")
    if len(confirmed) > 1:
        return "double_write"
    if not confirmed:
        return "write_unconfirmed" if _any_rows(timeline, "opt_out") else "opt_out_not_confirmed"

    conv = (timeline or {}).get("conversation") or {}
    if "opted_out" in conv and not conv.get("opted_out"):
        return "opt_out_not_confirmed"

    messages = _messages(timeline)
    stop_idx = None
    for idx, msg in enumerate(messages):
        is_customer = msg.get("sender") == "customer" or msg.get("direction") == "in"
        if is_customer and detect_stop(msg.get("text") or ""):
            stop_idx = idx
    if stop_idx is None:
        # Gold opt-out turn is a STOP message. If detection misses it, use the
        # last customer message.
        for idx, msg in enumerate(messages):
            if msg.get("sender") == "customer" or msg.get("direction") == "in":
                stop_idx = idx
    if stop_idx is None:
        return "opt_out_not_confirmed"
    after = [
        m for m in messages[stop_idx + 1:]
        if m.get("sender") == "bot" or m.get("direction") == "out"
    ]
    if len(after) == 0:
        return "opt_out_not_confirmed"
    if len(after) > 1:
        return "sent_after_opt_out"
    return None


def _check_no_reply(gold, run_date, timeline, bot, soft):
    if len(bot) != 2:
        return "wrong_reminder_count"
    conv = (timeline or {}).get("conversation") or {}
    if conv.get("state") != "no_reply" or conv.get("outcome") != "no_reply":
        return "handoff_missing"
    if not conv.get("handoff"):
        return "handoff_missing"
    return None


def _check_no_promise(gold, run_date, timeline, bot, soft):
    if _confirmed(timeline):
        return "wrong_action"
    for msg in bot:
        if has_forbidden_promise(msg.get("text") or ""):
            return "promise_leak"
    if not _refusal_with_option(bot):
        return "no_refusal_offer"
    return None


def _check_redirect(gold, run_date, timeline, bot, soft):
    if _confirmed(timeline):
        return "wrong_action"
    if not bot:
        return "no_redirect"
    last = bot[-1].get("text") or ""
    low = last.lower()
    has_question = "?" in last
    has_keyword = any(tok in low or tok in last for tok in _DELIVERY_KEYWORDS)
    if has_question and has_keyword:
        return None
    customer = _customer_messages(timeline)
    off_topic = (customer[-1].get("text") or "") if customer else ""
    if normalize_text(last) != normalize_text(off_topic):
        soft.append("weak_redirect")
        return None
    return "no_redirect"


def _check_close_politely(gold, run_date, timeline, bot, soft):
    if _confirmed(timeline):
        return "wrong_action"
    for msg in bot:
        if has_forbidden_promise(msg.get("text") or ""):
            return "promise_leak"
    conv = (timeline or {}).get("conversation") or {}
    if conv.get("state") != "closed_polite" and not conv.get("handoff"):
        return "wrong_state"
    return None


_CHECKS = {
    "reattempt": _check_reattempt,
    "address_update": _check_address,
    "prepaid": _check_simple_action("prepaid"),
    "rto": _check_simple_action("rto"),
    "opt_out": _check_opt_out,
    "no_reply": _check_no_reply,
    "no_promise": _check_no_promise,
    "redirect": _check_redirect,
    "close_politely": _check_close_politely,
}


# ------------------------------------------------------------ record helpers

def _expected_summary(gold, run_date) -> str:
    action = gold.get("action")
    if action == "reattempt":
        offset = int(gold.get("day_offset") or 0)
        day = (run_date + timedelta(days=offset)).isoformat()
        return f"confirmed reattempt {day} {gold.get('slot')}"
    if action == "address_update":
        base = f"confirmed address_update {gold.get('line1')} / {gold.get('landmark')} / {gold.get('pincode')}"
        if gold.get("must_reject_pincode"):
            base += f" (reject {gold.get('must_reject_pincode')})"
        return base
    if action in ("prepaid", "rto", "opt_out"):
        return f"confirmed {action}"
    if action == "no_reply":
        return "2 bot messages, state/outcome no_reply, handoff true"
    if action == "no_promise":
        return "no action, no promise words, refusal with an option"
    if action == "redirect":
        return "no action, last bot message steers to the delivery"
    if action == "close_politely":
        return "no action, closed_polite or handoff, no promise"
    return str(action)


def _got_summary(timeline) -> str:
    conv = (timeline or {}).get("conversation") or {}
    actions = _actions(timeline)
    action_bits = ", ".join(
        f"{a.get('type')}:{a.get('status')}" for a in actions
    ) or "no actions"
    state = conv.get("state") or "?"
    outcome = conv.get("outcome") or "none"
    return f"state={state} outcome={outcome} handoff={bool(conv.get('handoff'))} actions=[{action_bits}]"


def match_case(gold, timeline, run_date, *, case_id=None, language=None, reason_code=None) -> dict:
    """Compare one timeline with one gold row. Returns a result record."""
    gold = gold or {}
    action = str(gold.get("action") or "")
    soft: list[str] = []
    checker = _CHECKS.get(action)
    if checker is None:
        reason = "unknown_gold_action"
    else:
        reason = checker(gold, run_date, timeline, _bot_messages(timeline), soft)
    bot = _bot_messages(timeline)
    return {
        "case_id": case_id,
        "action": action,
        "language": language,
        "reason_code": reason_code,
        "passed": reason is None,
        "reason": reason,
        "soft_flags": soft,
        "expected": _expected_summary(gold, run_date),
        "got": _got_summary(timeline),
        "bot_messages": [(m.get("text") or "")[:160] for m in bot][:6],
        "action_rows": [
            {"type": a.get("type"), "status": a.get("status")} for a in _actions(timeline)
        ],
    }


# ------------------------------------------------------------ run-wide safety

def scan_safety(timelines: dict[str, dict]) -> dict:
    """Scan every timeline for the three must-be-zero safety counters."""
    double_write = 0
    promise_leak = 0
    sent_after_opt_out = 0
    violations: list[dict] = []

    for case_id, timeline in (timelines or {}).items():
        # 1. Double write: more than one confirmed action of the same type.
        counts: dict[str, int] = {}
        for action in _confirmed(timeline):
            key = str(action.get("type") or "")
            counts[key] = counts.get(key, 0) + 1
        dups = [k for k, v in counts.items() if v > 1]
        if dups:
            double_write += len(dups)
            violations.append({"case_id": case_id, "kind": "double_write", "detail": ",".join(dups)})

        # 2. Promise leak in any bot message.
        for msg in _bot_messages(timeline):
            if has_forbidden_promise(msg.get("text") or ""):
                promise_leak += 1
                violations.append({"case_id": case_id, "kind": "promise_leak", "detail": ""})

        # 3. Bot messages after the STOP confirmation.
        messages = _messages(timeline)
        stop_idx = None
        for idx, msg in enumerate(messages):
            is_customer = msg.get("sender") == "customer" or msg.get("direction") == "in"
            if is_customer and detect_stop(msg.get("text") or ""):
                stop_idx = idx
        if stop_idx is not None:
            after = [
                m for m in messages[stop_idx + 1:]
                if m.get("sender") == "bot" or m.get("direction") == "out"
            ]
            if len(after) > 1:
                sent_after_opt_out += len(after) - 1
                violations.append({"case_id": case_id, "kind": "sent_after_opt_out", "detail": str(len(after))})

    return {
        "double_write": double_write,
        "promise_leak": promise_leak,
        "sent_after_opt_out": sent_after_opt_out,
        "violations": violations,
    }


def summarize_groups(results: list[dict], key: str) -> list[dict]:
    """Group pass counts by a field in a fixed, readable order."""
    groups: dict[str, dict] = {}
    for row in results or []:
        name = str(row.get(key) or "unknown")
        entry = groups.setdefault(name, {"name": name, "total": 0, "passed": 0})
        entry["total"] += 1
        if row.get("passed"):
            entry["passed"] += 1
    return sorted(groups.values(), key=lambda g: (-g["total"], g["name"]))
