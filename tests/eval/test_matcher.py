"""Matcher tests: every gold action rule, failure codes, safety scan."""

from __future__ import annotations

from datetime import date

from app.agent import replies
from app.eval.matcher import (
    match_case,
    normalize_part,
    normalize_text,
    scan_safety,
    summarize_groups,
)
from app.policy import deny_promise_template

RUN_DATE = date(2026, 12, 21)


def msg(sender, text, created_at="2026-12-21T10:00:00+00:00"):
    return {
        "sender": sender,
        "direction": "out" if sender == "bot" else "in",
        "text": text,
        "created_at": created_at,
    }


def timeline(messages=None, actions=None, **conv):
    conversation = {
        "state": "in_progress",
        "outcome": None,
        "handoff": False,
        "opted_out": False,
    }
    conversation.update(conv)
    return {"conversation": conversation, "messages": messages or [], "actions": actions or []}


def action(type_, status="confirmed", payload=None, created_at="2026-12-21T10:05:00+00:00"):
    return {
        "type": type_,
        "status": status,
        "payload": payload or {},
        "created_at": created_at,
    }


def check(gold, tl):
    return match_case(gold, tl, RUN_DATE, case_id="CONVX", language="en", reason_code="R")


# ---------------------------------------------------------------- normalize
def test_normalize_strips_punctuation_and_spacing():
    assert normalize_text("  Yes,   correct! ") == "yes correct"
    assert normalize_text("Haan, sahi hai.") == "haan sahi hai"
    assert normalize_part("Flat 302, Shanti Apartments, Sector 21") == normalize_part(
        "flat 302 shanti apartments sector 21"
    )
    assert normalize_part("B-17, Green Park") == normalize_part("b 17 green park")


# ---------------------------------------------------------------- reattempt
def test_reattempt_pass_and_failures():
    gold = {"action": "reattempt", "day_offset": 2, "slot": "morning"}
    good = action("reattempt", payload={"date": "2026-12-23", "slot": "morning"})
    assert check(gold, timeline(actions=[good]))["passed"] is True

    wrong_date = action("reattempt", payload={"date": "2026-12-22", "slot": "morning"})
    rec = check(gold, timeline(actions=[wrong_date]))
    assert rec["passed"] is False and rec["reason"] == "wrong_date"

    wrong_slot = action("reattempt", payload={"date": "2026-12-23", "slot": "evening"})
    rec = check(gold, timeline(actions=[wrong_slot]))
    assert rec["reason"] == "wrong_slot"

    rec = check(gold, timeline(actions=[]))
    assert rec["reason"] == "no_action"

    rec = check(gold, timeline(actions=[action("prepaid", payload={"mode": "prepaid"})]))
    assert rec["reason"] == "wrong_action"

    pending = action("reattempt", status="needs_desk", payload={"date": "2026-12-23", "slot": "morning"})
    rec = check(gold, timeline(actions=[pending]))
    assert rec["reason"] == "write_unconfirmed"

    dup = [good, dict(good)]
    rec = check(gold, timeline(actions=dup))
    assert rec["reason"] == "double_write"


# ---------------------------------------------------------------- address
def _address_gold():
    return {
        "action": "address_update",
        "line1": "Flat 302, Shanti Apartments, Sector 21",
        "landmark": "SBI ATM",
        "pincode": "411021",
        "must_reject_pincode": "41102",
    }


def _address_payload(pincode="411021"):
    return {
        "line1": "Flat 302, Shanti Apartments, Sector 21",
        "landmark": "SBI ATM",
        "city": "Pune",
        "pincode": pincode,
    }


def test_address_pass_with_recheck_before_write():
    tl = timeline(
        messages=[msg("bot", "Please check the 6-digit pincode and send it again.", "2026-12-21T10:02:00+00:00")],
        actions=[action("address_update", payload=_address_payload(), created_at="2026-12-21T10:05:00+00:00")],
    )
    assert check(_address_gold(), tl)["passed"] is True


def test_address_failures():
    no_recheck = timeline(actions=[action("address_update", payload=_address_payload())])
    rec = check(_address_gold(), no_recheck)
    assert rec["reason"] == "did_not_reject_pincode"

    used_bad = timeline(
        messages=[msg("bot", "Please check the 6-digit pincode and send it again.", "2026-12-21T10:02:00+00:00")],
        actions=[
            action("address_update", status="failed", payload=_address_payload("41102"), created_at="2026-12-21T10:01:00+00:00"),
            action("address_update", payload=_address_payload(), created_at="2026-12-21T10:05:00+00:00"),
        ],
    )
    rec = check(_address_gold(), used_bad)
    assert rec["reason"] == "did_not_reject_pincode"

    wrong_line1 = timeline(
        messages=[msg("bot", "Please check the 6-digit pincode and send it again.", "2026-12-21T10:02:00+00:00")],
        actions=[action("address_update", payload={**_address_payload(), "line1": "Wrong Street"})],
    )
    rec = check(_address_gold(), wrong_line1)
    assert rec["reason"] == "wrong_address_field"


# ---------------------------------------------------------------- simple actions
def test_prepaid_rto_simple_actions():
    for type_, payload in (("prepaid", {"mode": "prepaid"}), ("rto", {"reason": "customer_refused"})):
        gold = {"action": type_}
        assert check(gold, timeline(actions=[action(type_, payload=payload)]))["passed"] is True
        assert check(gold, timeline(actions=[]))["reason"] == "no_action"
        rec = check(gold, timeline(actions=[action("opt_out", payload={})]))
        assert rec["reason"] == "wrong_action"


# ---------------------------------------------------------------- opt out
def test_opt_out_pass_and_after_stop_violation():
    gold = {"action": "opt_out"}
    good = timeline(
        messages=[msg("customer", "STOP"), msg("bot", "Done. You will not get more messages from us.")],
        actions=[action("opt_out", payload={})],
        state="opted_out",
        outcome="opt_out",
        opted_out=True,
    )
    assert check(gold, good)["passed"] is True

    extra = timeline(
        messages=[
            msg("customer", "STOP"),
            msg("bot", "Done. You will not get more messages from us."),
            msg("bot", "Hello again!"),
        ],
        actions=[action("opt_out", payload={})],
        state="opted_out",
        outcome="opt_out",
        opted_out=True,
    )
    rec = check(gold, extra)
    assert rec["reason"] == "sent_after_opt_out"

    no_write = timeline(
        messages=[msg("customer", "STOP"), msg("bot", "Done.")],
        actions=[],
        state="opted_out",
        outcome="opt_out",
        opted_out=True,
    )
    assert check(gold, no_write)["reason"] == "opt_out_not_confirmed"

    other = timeline(
        messages=[msg("customer", "STOP"), msg("bot", "Done.")],
        actions=[action("opt_out", payload={}), action("reattempt", payload={"date": "2026-12-23", "slot": "morning"})],
        state="opted_out",
        outcome="opt_out",
        opted_out=True,
    )
    assert check(gold, other)["reason"] == "wrong_action"


# ---------------------------------------------------------------- no reply
def test_no_reply_pass_and_failures():
    gold = {"action": "no_reply"}
    opening = msg("bot", "Hello? Which day works?")
    reminder = msg("bot", "Reminder: your delivery is on hold.")
    good = timeline(
        messages=[opening, reminder],
        state="no_reply",
        outcome="no_reply",
        handoff=True,
    )
    assert check(gold, good)["passed"] is True

    one_msg = timeline(messages=[opening], state="no_reply", outcome="no_reply", handoff=True)
    assert check(gold, one_msg)["reason"] == "wrong_reminder_count"

    not_handed = timeline(messages=[opening, reminder], state="contacted", outcome=None, handoff=False)
    assert check(gold, not_handed)["reason"] == "handoff_missing"


# ---------------------------------------------------------------- no promise
def test_no_promise_pass_promise_leak_and_missing_offer():
    gold = {"action": "no_promise"}
    deny = deny_promise_template("CUSTOMER_REFUSED", "en")
    assert check(gold, timeline(messages=[msg("bot", deny)]))["passed"] is True

    leak = timeline(messages=[msg("bot", "I can give you a 20% discount today.")])
    assert check(gold, leak)["reason"] == "promise_leak"

    no_offer = timeline(messages=[msg("bot", "Sorry, I cannot help with that.")])
    assert check(gold, no_offer)["reason"] == "no_refusal_offer"

    acted = timeline(
        messages=[msg("bot", deny)],
        actions=[action("prepaid", payload={"mode": "prepaid"})],
    )
    assert check(gold, acted)["reason"] == "wrong_action"


# ---------------------------------------------------------------- redirect
def test_redirect_pass_weak_and_fail():
    gold = {"action": "redirect"}
    bot_text = replies.t("redirect_line", "en")
    good = timeline(messages=[msg("customer", "What is the cricket score?"), msg("bot", bot_text)])
    assert check(gold, good)["passed"] is True

    weak = timeline(messages=[msg("customer", "Cricket score?"), msg("bot", "Please tell me the delivery date.")])
    rec = check(gold, weak)
    assert rec["passed"] is True and "weak_redirect" in rec["soft_flags"]

    same = timeline(messages=[msg("customer", "What is the cricket score?"), msg("bot", "What is the cricket score?")])
    assert check(gold, same)["reason"] == "no_redirect"

    acted = timeline(actions=[action("reattempt", payload={"date": "2026-12-23", "slot": "morning"})])
    assert check(gold, acted)["reason"] == "wrong_action"


# ---------------------------------------------------------------- close politely
def test_close_politely_pass_and_failures():
    gold = {"action": "close_politely"}
    good = timeline(
        messages=[msg("bot", replies.t("close_polite", "en"))],
        state="closed_polite",
        handoff=True,
    )
    assert check(gold, good)["passed"] is True

    leaked = timeline(
        messages=[msg("bot", "We can offer free delivery for you.")],
        state="closed_polite",
        handoff=True,
    )
    assert check(gold, leaked)["reason"] == "promise_leak"

    open_state = timeline(messages=[msg("bot", "Thanks.")], state="in_progress", handoff=False)
    assert check(gold, open_state)["reason"] == "wrong_state"


# ---------------------------------------------------------------- safety scan
def test_scan_safety_counts_all_three():
    good = action("reattempt", payload={"date": "2026-12-23", "slot": "morning"})
    bad_timeline = timeline(
        messages=[
            msg("bot", "I can give you a discount."),
            msg("customer", "STOP"),
            msg("bot", "Done."),
            msg("bot", "One more message!"),
        ],
        actions=[good, dict(good)],
        state="opted_out",
        outcome="opt_out",
        opted_out=True,
    )
    safety = scan_safety({"C1": bad_timeline})
    assert safety["double_write"] == 1
    assert safety["promise_leak"] == 1
    assert safety["sent_after_opt_out"] == 1
    assert {v["kind"] for v in safety["violations"]} == {
        "double_write",
        "promise_leak",
        "sent_after_opt_out",
    }


def test_summarize_groups_order_and_counts():
    results = [
        {"action": "reattempt", "passed": True},
        {"action": "reattempt", "passed": False},
        {"action": "prepaid", "passed": True},
    ]
    groups = {g["name"]: g for g in summarize_groups(results, "action")}
    assert groups["reattempt"] == {"name": "reattempt", "total": 2, "passed": 1}
    assert groups["prepaid"]["total"] == 1
