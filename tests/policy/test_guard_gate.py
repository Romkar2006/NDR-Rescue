from datetime import datetime
from zoneinfo import ZoneInfo

from app.policy.guards import validate_action

IST = ZoneInfo("Asia/Kolkata")
NOW = datetime(2026, 12, 21, 10, 0, tzinfo=IST)  # Monday
CTX = {"state": "in_progress", "opted_out": False, "bot_paused": False, "handoff": False, "awb": "AWB1", "city": "Pune"}
REATTEMPT = {"date": "2026-12-22", "slot": "morning", "note": ""}
ADDRESS = {"line1": "Flat 302, Shanti Apartments", "landmark": "SBI ATM", "city": "Pune", "pincode": "411021"}


def _ctx(**kw):
    out = dict(CTX)
    out.update(kw)
    return out


def test_valid_actions_pass():
    assert validate_action("reattempt", REATTEMPT, CTX, now=NOW).ok
    assert validate_action("address_update", ADDRESS, CTX, pin_serviceable=True, now=NOW).ok
    assert validate_action("prepaid", {"mode": "prepaid"}, CTX, now=NOW).ok
    assert validate_action("rto", {"reason": "Customer never ordered"}, CTX, now=NOW).ok
    assert validate_action("opt_out", {}, CTX, now=NOW).ok


def test_unknown_type_rejected_first():
    res = validate_action("cancel", {}, _ctx(opted_out=True), now=NOW)
    assert not res.ok
    assert res.code == "unknown_action"


def test_opted_out_blocks_all_except_opt_out():
    res = validate_action("reattempt", REATTEMPT, _ctx(opted_out=True), now=NOW)
    assert not res.ok
    assert res.code == "opted_out"
    assert validate_action("address_update", ADDRESS, _ctx(opted_out=True), pin_serviceable=True).code == "opted_out"
    assert validate_action("prepaid", {"mode": "prepaid"}, _ctx(opted_out=True)).code == "opted_out"
    assert validate_action("rto", {"reason": "x"}, _ctx(opted_out=True)).code == "opted_out"
    assert validate_action("opt_out", {}, _ctx(opted_out=True)).ok


def test_handoff_and_bot_paused_block():
    assert validate_action("reattempt", REATTEMPT, _ctx(handoff=True), now=NOW).code == "handoff"
    assert validate_action("reattempt", REATTEMPT, _ctx(bot_paused=True), now=NOW).code == "bot_paused"
    assert validate_action("opt_out", {}, _ctx(handoff=True)).ok


def test_duplicate_rejected():
    confirmed = [{"type": "reattempt", "payload": REATTEMPT}]
    res = validate_action("reattempt", REATTEMPT, CTX, existing_confirmed=confirmed, now=NOW)
    assert not res.ok
    assert res.code == "duplicate_action"
    # A different type is still allowed.
    assert validate_action("opt_out", {}, CTX, existing_confirmed=confirmed).ok

    opt_out_confirmed = [{"type": "opt_out"}]
    res2 = validate_action("opt_out", {}, CTX, existing_confirmed=opt_out_confirmed)
    assert not res2.ok
    assert res2.code == "duplicate_action"


def test_reattempt_payload_rules():
    sat = datetime(2026, 12, 26, 10, 0, tzinfo=IST)
    assert validate_action("reattempt", {"date": "2026-12-27", "slot": "morning", "note": ""}, CTX, now=sat).code == "sunday"
    assert validate_action("reattempt", {"date": "2026-12-25", "slot": "morning", "note": ""}, CTX, now=NOW).code == "date_too_far"
    assert validate_action("reattempt", {"date": "2026-12-20", "slot": "morning", "note": ""}, CTX, now=NOW).code == "date_past"
    assert validate_action("reattempt", {"date": "2026-12-22", "slot": "night", "note": ""}, CTX, now=NOW).code == "bad_slot"
    too_long = validate_action("reattempt", {"date": "2026-12-22", "slot": "morning", "note": "x" * 201}, CTX, now=NOW)
    assert too_long.code == "bad_note"
    no_note = validate_action("reattempt", {"date": "2026-12-22", "slot": "morning"}, CTX, now=NOW)
    assert no_note.ok  # note is optional


def test_address_rules_and_pincode_gate():
    assert validate_action("address_update", ADDRESS, CTX, pin_serviceable=None).code == "pincode_unknown"
    assert validate_action("address_update", ADDRESS, CTX, pin_serviceable=False).code == "pincode_unserviceable"
    bad_pin = dict(ADDRESS, pincode="41102")
    assert validate_action("address_update", bad_pin, CTX, pin_serviceable=True).code == "bad_pincode"
    zero_pin = dict(ADDRESS, pincode="011021")
    assert validate_action("address_update", zero_pin, CTX, pin_serviceable=True).code == "bad_pincode"
    missing = dict(ADDRESS, landmark="")
    res = validate_action("address_update", missing, CTX, pin_serviceable=True)
    assert not res.ok
    assert res.code == "missing_landmark"
    # Parts check runs before the pincode gate.
    assert validate_action("address_update", bad_pin, CTX, pin_serviceable=False).code == "bad_pincode"


def test_prepaid_rules():
    assert validate_action("prepaid", {"mode": "cod"}, CTX).code == "bad_prepaid_mode"
    assert validate_action("prepaid", {}, CTX).code == "bad_prepaid_mode"


def test_rto_rules():
    assert validate_action("rto", {"reason": ""}, CTX).code == "bad_reason"
    assert validate_action("rto", {"reason": "x" * 201}, CTX).code == "bad_reason"
    assert validate_action("rto", {}, CTX).code == "bad_reason"


def test_none_payload_does_not_crash():
    res = validate_action("reattempt", None, CTX, now=NOW)
    assert not res.ok
    res2 = validate_action("address_update", None, CTX, pin_serviceable=True)
    assert not res2.ok
