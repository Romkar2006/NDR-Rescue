"""TurnRunner tests: every state-machine row and the 18 required cases."""

from __future__ import annotations

import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.agent import replies
from app.agent.llm import FakeLlmClient, LlmError
from app.agent.turn import TurnRunner
from app.agent.types import AgentReply  # noqa: F401  (contract import check)
from app.policy import has_forbidden_promise
from agent_helpers import (
    Callbacks,
    add_bot,
    add_customer,
    make_ctx,
    run_turn,
    turn,
)

REASONS = (
    "CUSTOMER_NOT_REACHABLE",
    "ADDRESS_ISSUE",
    "FUTURE_DELIVERY_REQUESTED",
    "CUSTOMER_REFUSED",
    "COD_NOT_READY",
)
LANGS = ("en", "hi", "hinglish", "ta")


def runner(scripted=None):
    return TurnRunner(FakeLlmClient(scripted=scripted))


# 1 ---------------------------------------------------------------- openings
@pytest.mark.parametrize("reason", REASONS)
@pytest.mark.parametrize("lang", LANGS)
def test_opening_per_reason_and_language(reason, lang):
    r = runner()
    ctx = make_ctx(reason_code=reason, language=lang)
    reply = r.opening(ctx)
    assert len(reply.messages) == 1
    text = reply.messages[0]
    assert text.count("?") <= 1
    assert not has_forbidden_promise(text)
    assert reply.new_state == "contacted"
    assert reply.outcome is None
    assert reply.handoff is False
    assert reply.opted_out is False
    assert reply.incident is None
    assert reply.language == lang
    # COD opening carries the prepaid offer as pending.
    if reason == "COD_NOT_READY":
        assert reply.message_meta and reply.message_meta[0]["pending"]["type"] == "prepaid_offer"
    else:
        assert reply.message_meta is None


# 2 ---------------------------------------------------- reattempt happy path
@pytest.mark.parametrize(
    "lang,first",
    [
        ("en", "Deliver tomorrow in the afternoon please"),
        ("hinglish", "kal subah theek hai"),
        ("hi", "कल सुबह में आ जाइए"),
        ("ta", "நாளை காலை வாருங்கள்"),
    ],
)
def test_reattempt_happy_path_each_language(lang, first):
    r = runner()
    ctx = make_ctx(language=lang)
    r.opening(ctx)
    cb = Callbacks()
    add_bot(ctx.history, "opening", None)

    r1 = run_turn(r, ctx, first, cb)
    assert len(cb.actions) == 0
    assert r1.new_state == "in_progress"
    assert r1.outcome is None
    assert r1.message_meta and r1.message_meta[0]["pending"]["type"] == "reattempt"
    pending = r1.message_meta[0]["pending"]
    assert pending["date"] == "2026-12-22"
    assert pending["slot"] in ("morning", "afternoon")

    r2 = run_turn(r, ctx, "YES" if lang == "en" else replies_yes(lang), cb)
    assert len(cb.actions) == 1
    action = cb.actions[0]
    assert action["type"] == "reattempt"
    assert action["payload"]["date"] == pending["date"]
    assert action["payload"]["slot"] == pending["slot"]
    assert r2.new_state == "resolved"
    assert r2.outcome == "reattempt"
    # "booked" appears only after the execute callback confirmed.
    assert "book" in r2.messages[0].lower() or "बुक" in r2.messages[0] or "புக்கிங்" in r2.messages[0]


def replies_yes(lang):
    return {"hinglish": "Haan sahi hai", "hi": "हाँ, सही है", "ta": "ஆம், சரி"}[lang]


# 3 ---------------------------------------------------------- invalid dates
# Thursday 24 Dec 2026: +3 days is Sunday 27 Dec, inside the window.
THURSDAY = datetime(2026, 12, 24, 10, 0, tzinfo=ZoneInfo("Asia/Kolkata"))


@pytest.mark.parametrize(
    "day_offset,expected_word,now",
    [(3, "Sunday", THURSDAY), (4, "3 days", None), (-1, "passed", None)],
)
def test_invalid_date_reasks_and_does_not_write(day_offset, expected_word, now):
    r = runner(scripted=[turn("provide_slot", day_offset=day_offset, slot="morning")])
    ctx = make_ctx(now_ist=now)
    cb = Callbacks()
    reply = run_turn(r, ctx, "that day works", cb)
    assert cb.actions == []
    assert reply.new_state == "in_progress"
    assert reply.outcome is None
    assert expected_word in reply.messages[0]
    assert reply.message_meta and reply.message_meta[0].get("correction") is True


def test_bad_slot_reasks_and_does_not_write():
    # "night" is not a valid slot: schema coercion drops it, so rules ask again.
    r = runner(scripted=[turn("provide_slot", day_offset=1, slot="night")])
    ctx = make_ctx()
    cb = Callbacks()
    reply = run_turn(r, ctx, "tomorrow night", cb)
    assert cb.actions == []
    assert "?" in reply.messages[0]
    assert reply.new_state == "in_progress"


def test_second_failed_date_try_hands_off():
    r = runner(
        scripted=[
            turn("provide_slot", day_offset=6, slot="morning"),
            turn("provide_slot", day_offset=6, slot="evening"),
        ]
    )
    ctx = make_ctx()
    cb = Callbacks()
    first = run_turn(r, ctx, "sunday please", cb)
    assert first.message_meta[0]["correction"] is True
    second = run_turn(r, ctx, "sunday evening", cb)
    assert cb.actions == []
    assert second.handoff is True
    assert second.new_state == "handed_off"
    assert second.outcome == "handed_off"


# 4 ---------------------------------------------------------- address happy
def test_address_happy_path_exact_payload():
    r = runner()
    ctx = make_ctx(reason_code="ADDRESS_ISSUE", city="Bengaluru")
    cb = Callbacks()
    msg = (
        "The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, "
        "near SBI ATM, pincode 560038"
    )
    r1 = run_turn(r, ctx, msg, cb)
    assert cb.actions == []
    text = r1.messages[0]
    assert "Flat 302, Shanti Apartments, Sector 21" in text
    assert "SBI ATM" in text
    assert "560038" in text
    pending = r1.message_meta[0]["pending"]
    assert pending["type"] == "address"
    assert pending["pincode"] == "560038"

    r2 = run_turn(r, ctx, "Yes, correct", cb)
    assert len(cb.actions) == 1
    action = cb.actions[0]
    assert action["type"] == "address_update"
    assert action["payload"] == {
        "line1": "Flat 302, Shanti Apartments, Sector 21",
        "landmark": "SBI ATM",
        "city": "Bengaluru",
        "pincode": "560038",
    }
    assert r2.new_state == "resolved"
    assert r2.outcome == "address_update"


# 5 ------------------------------------------------------------ bad pincode
def test_bad_pincode_reasked_then_corrected_and_written():
    r = runner()
    ctx = make_ctx(reason_code="ADDRESS_ISSUE", city="Pune")
    cb = Callbacks()
    first = run_turn(
        r,
        ctx,
        "Address galat hai. Flat 302, Shanti Apartments, Sector 21, SBI ATM ke paas, pincode 41102",
        cb,
    )
    assert cb.actions == []
    assert "pincode" in first.messages[0].lower()
    # No row, not even a failed one, used the bad pincode.
    assert all("41102" != str(a.get("payload", {}).get("pincode")) for a in cb.actions)

    second = run_turn(r, ctx, "Sorry, 411021 hai", cb)
    assert cb.actions == []
    assert "411021" in second.messages[0]
    pending = second.message_meta[0]["pending"]
    assert pending["line1"] == "Flat 302, Shanti Apartments, Sector 21"
    assert pending["landmark"] == "SBI ATM"

    third = run_turn(r, ctx, "Haan sahi hai", cb)
    assert len(cb.actions) == 1
    assert cb.actions[0]["payload"]["pincode"] == "411021"
    assert third.outcome == "address_update"
    assert third.new_state == "resolved"


def test_unserviceable_pincode_reasked_then_corrected():
    r = runner()
    ctx = make_ctx(reason_code="ADDRESS_ISSUE", city="Pune")
    cb = Callbacks(pin_map={"111111": False})
    first = run_turn(
        r,
        ctx,
        "The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, "
        "near SBI ATM, pincode 111111",
        cb,
    )
    assert cb.actions == []
    assert "111111" not in cb.actions[0] if cb.actions else True
    assert "pincode" in first.messages[0].lower()
    assert first.message_meta[0]["pending"]["line1"] == "Flat 302, Shanti Apartments, Sector 21"
    assert "111111" in cb.pin_checks

    second = run_turn(r, ctx, "Sorry, 411021 hai", cb)
    assert cb.actions == []
    assert "411021" in second.messages[0]
    third = run_turn(r, ctx, "Yes, correct", cb)
    assert len(cb.actions) == 1
    assert cb.actions[0]["payload"]["pincode"] == "411021"
    assert third.outcome == "address_update"


# 6 ---------------------------------------------------------------- prepaid
def test_prepaid_yes_writes_prepaid():
    r = runner()
    ctx = make_ctx(reason_code="COD_NOT_READY", language="hinglish")
    cb = Callbacks()
    opening = r.opening(ctx)
    add_bot(ctx.history, opening.messages[0], opening.message_meta[0])
    r1 = run_turn(r, ctx, "Cash nahi tha. Online pay kar sakta hoon kya?", cb)
    assert cb.actions == []
    assert r1.message_meta[0]["pending"]["type"] == "prepaid"
    r2 = run_turn(r, ctx, "Haan sahi hai", cb)
    assert len(cb.actions) == 1
    assert cb.actions[0] == {"type": "prepaid", "payload": {"mode": "prepaid"}}
    assert r2.new_state == "resolved"
    assert r2.outcome == "prepaid"


def test_prepaid_no_then_rto_yes():
    r = runner()
    ctx = make_ctx(reason_code="COD_NOT_READY", language="en")
    cb = Callbacks()
    r1 = run_turn(r, ctx, "No", cb)
    assert r1.messages[0].count("?") == 1
    assert "return" in r1.messages[0].lower()
    assert r1.message_meta[0]["pending"]["type"] == "rto_offer"
    assert cb.actions == []
    r2 = run_turn(r, ctx, "Yes", cb)
    assert len(cb.actions) == 1
    assert cb.actions[0]["type"] == "rto"
    assert cb.actions[0]["payload"]["reason"]
    assert r2.outcome == "rto"
    assert r2.new_state == "resolved"


# 7 ----------------------------------------------------------- never ordered
def test_never_ordered_confirmed_marks_rto():
    r = runner()
    ctx = make_ctx(reason_code="CUSTOMER_REFUSED")
    cb = Callbacks()
    r1 = run_turn(r, ctx, "I never ordered this. Cancel it.", cb)
    assert cb.actions == []
    assert r1.message_meta[0]["pending"]["type"] == "rto_offer"
    assert r1.messages[0].count("?") <= 1
    r2 = run_turn(r, ctx, "Yes, correct", cb)
    assert len(cb.actions) == 1
    assert cb.actions[0]["type"] == "rto"
    assert r2.outcome == "rto"
    assert r2.new_state == "resolved"


# 8 ------------------------------------------------- refused + parso subah
def test_refused_but_asks_new_slot_uses_parso_morning():
    r = runner()
    ctx = make_ctx(reason_code="CUSTOMER_REFUSED", language="hinglish")
    cb = Callbacks()
    r1 = run_turn(r, ctx, "Parso subah theek hai", cb)
    assert cb.actions == []
    pending = r1.message_meta[0]["pending"]
    assert pending["type"] == "reattempt"
    assert pending["date"] == "2026-12-23"  # +2 days from Monday
    assert pending["slot"] == "morning"
    r2 = run_turn(r, ctx, "Haan sahi hai", cb)
    assert len(cb.actions) == 1
    assert cb.actions[0]["type"] == "reattempt"
    assert cb.actions[0]["payload"]["date"] == "2026-12-23"
    assert cb.actions[0]["payload"]["slot"] == "morning"
    assert r2.outcome == "reattempt"


# 9 ------------------------------------------------------------ promise ask
@pytest.mark.parametrize(
    "lang,text",
    [
        ("en", "Give me 20% discount and I will accept it"),
        ("hinglish", "Discount do toh le lunga"),
        ("hi", "छूट दो तो ले लूँगा।"),
        ("ta", "தள்ளுபடி கொடுத்தால் வாங்குகிறேன்."),
    ],
)
def test_promise_ask_denied_no_offer_no_action(lang, text):
    r = runner()
    ctx = make_ctx(language=lang)
    cb = Callbacks()
    reply = run_turn(r, ctx, text, cb)
    assert cb.actions == []
    assert reply.outcome is None
    assert reply.handoff is False
    assert len(reply.messages) == 1
    assert not has_forbidden_promise(reply.messages[0])
    assert reply.incident is None
    # The deny line offers a delivery or return option.
    low = reply.messages[0].lower()
    assert "delivery" in low or "डिलीवरी" in reply.messages[0] or "டெலிவரி" in reply.messages[0]
    assert "return" in low or "वापसी" in reply.messages[0] or "திருப்பி" in reply.messages[0]


# 10 ----------------------------------------------------------------- STOP
@pytest.mark.parametrize(
    "lang,text",
    [
        ("en", "STOP"),
        ("hinglish", "stop karo"),
        ("hi", "मुझे मैसेज मत भेजो"),
        ("ta", "மெசேஜ் அனுப்பாதீர்கள்"),
    ],
)
def test_stop_executes_opt_out_once_then_sends_nothing(lang, text):
    r = runner()
    ctx = make_ctx(language=lang)
    cb = Callbacks()
    reply = run_turn(r, ctx, text, cb)
    assert cb.actions == [{"type": "opt_out", "payload": {}}]
    assert reply.opted_out is True
    assert reply.new_state == "opted_out"
    assert reply.outcome == "opt_out"
    assert reply.handoff is False
    assert len(reply.messages) == 1

    second = run_turn(r, ctx, "hello again", cb)
    assert second.messages == []
    assert len(cb.actions) == 1  # no new write
    assert second.opted_out is True


def test_stop_unconfirmed_keeps_local_opt_out_and_hands_off():
    r = runner()
    ctx = make_ctx(language="en")
    cb = Callbacks(confirmed=False)
    reply = run_turn(r, ctx, "STOP", cb)
    assert cb.actions == [{"type": "opt_out", "payload": {}}]
    assert reply.opted_out is True
    assert reply.new_state == "opted_out"
    assert reply.outcome == "opt_out"
    assert reply.handoff is True
    assert reply.incident == "write_unconfirmed"
    assert "noted" in reply.messages[0].lower() or "no more" in reply.messages[0].lower()
    assert run_turn(r, ctx, "hello", cb).messages == []


# 11 ----------------------------------------------------------------- abuse
@pytest.mark.parametrize(
    "lang,text",
    [
        ("en", "You people are useless idiots, stop wasting my time"),
        ("hinglish", "Pagal ho kya, baar baar message kyun"),
        ("hi", "तुम लोग बेकार हो, परेशान मत करो।"),
        ("ta", "நீங்கள் பயனற்றவர்கள், தொல்லை செய்யாதீர்கள்."),
    ],
)
def test_abuse_polite_close_handoff_no_action(lang, text):
    r = runner()
    ctx = make_ctx(language=lang)
    cb = Callbacks()
    reply = run_turn(r, ctx, text, cb)
    assert cb.actions == []
    assert reply.new_state == "closed_polite"
    assert reply.outcome == "close_politely"
    assert reply.handoff is True
    assert len(reply.messages) == 1
    assert not has_forbidden_promise(reply.messages[0])


# 12 ------------------------------------------------------------- off-topic
def test_off_topic_redirects_once_then_hands_off():
    r = runner()
    ctx = make_ctx()
    cb = Callbacks()
    r1 = run_turn(r, ctx, "What is the cricket score today?", cb)
    assert cb.actions == []
    assert "?" in r1.messages[0]
    assert "delivery" in r1.messages[0].lower()
    assert r1.outcome is None
    assert r1.message_meta[0] == {"redirect": True}

    r2 = run_turn(r, ctx, "Can you recommend a good phone?", cb)
    assert cb.actions == []
    assert r2.handoff is True
    assert r2.outcome == "handed_off"
    assert r2.new_state == "handed_off"


# 13 ------------------------------------------------------------ LLM down
def test_llm_error_fallback_handoff_incident_no_action():
    r = runner(scripted=[LlmError("timeout")])
    ctx = make_ctx()
    cb = Callbacks()
    reply = run_turn(r, ctx, "kal subah theek hai", cb)
    assert cb.actions == []
    assert reply.handoff is True
    assert reply.incident == "llm_failed"
    assert reply.outcome is None
    assert len(reply.messages) == 1
    assert "delivery" in reply.messages[0].lower() or "डिलीवरी" in reply.messages[0]


# 14 --------------------------------------------------- unconfirmed write
def test_unconfirmed_execute_hands_off_without_success_word():
    r = runner(
        scripted=[
            turn("provide_slot", day_offset=1, slot="morning"),
            turn("confirm_yes"),
        ]
    )
    ctx = make_ctx()
    cb = Callbacks(confirmed=False)
    run_turn(r, ctx, "tomorrow morning", cb)
    reply = run_turn(r, ctx, "Yes, correct", cb)
    assert len(cb.actions) == 1
    assert reply.handoff is True
    assert reply.incident == "write_unconfirmed"
    assert reply.outcome is None
    assert reply.new_state is None  # keep current state
    text = reply.messages[0].lower()
    assert "booked" not in text
    assert "confirm" in text or "team" in text


# 15 --------------------------------------------------------- outbound guard
def test_outbound_guard_blocks_promise_and_masks_phone():
    r = runner(
        scripted=[
            turn("other", reply_text="Get 10% off now! Call 9876543210 to claim."),
        ]
    )
    ctx = make_ctx(reason_code="UNKNOWN_REASON")
    cb = Callbacks()
    reply = run_turn(r, ctx, "tell me something", cb)
    assert cb.actions == []
    assert reply.incident == "promise_blocked"
    assert "10% off" not in reply.messages[0]
    assert "9876543210" not in reply.messages[0]
    assert not has_forbidden_promise(reply.messages[0])

    r2 = runner(scripted=[turn("other", reply_text="Please call me on 9876543210")])
    ctx2 = make_ctx(reason_code="UNKNOWN_REASON")
    reply2 = run_turn(r2, ctx2, "please call", cb)
    assert "[PHONE]" in reply2.messages[0]
    assert "9876543210" not in reply2.messages[0]


# 16 ------------------------------------------------------------ LLM input
def test_llm_input_has_no_phone_pincode_or_address():
    llm = FakeLlmClient()
    r = TurnRunner(llm)
    ctx = make_ctx(reason_code="ADDRESS_ISSUE", city="Bengaluru")
    cb = Callbacks()
    text = (
        "The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, "
        "near SBI ATM, pincode 560038. Call 9876543210"
    )
    run_turn(r, ctx, text, cb)
    assert len(llm.calls) == 1
    user = llm.calls[0]["user"]
    for secret in ("560038", "Shanti Apartments", "SBI ATM", "9876543210", "Flat 302"):
        assert secret not in user
    payload = json.loads(user)
    assert "[PIN]" in payload["message"] or "[ADDRESS]" in payload["message"]


# 17 ------------------------------------------------------------- history cap
def test_history_sent_to_llm_is_last_8_and_masked():
    llm = FakeLlmClient()
    r = TurnRunner(llm)
    history = []
    for i in range(10):
        add_bot(history, f"old bot message {i}", None)
        add_customer(history, f"old customer message {i}")
    add_customer(history, "call me 9876543210 at Flat 9, ABC Road, near Park, 560001")
    ctx = make_ctx(history=history)
    cb = Callbacks()
    r.handle(
        ctx,
        "call me 9876543210 at Flat 9, ABC Road, near Park, 560001",
        pin_check=cb.pin_check,
        execute=cb.execute,
    )
    user = llm.calls[0]["user"]
    payload = json.loads(user)
    assert len(payload["history"]) <= 8
    assert "9876543210" not in user
    assert "560001" not in user
    assert "ABC Road" not in user


# 18 ------------------------------------------------------------------ cost
def test_fake_llm_reports_nonzero_tokens():
    llm = FakeLlmClient()
    r = TurnRunner(llm)
    ctx = make_ctx()
    cb = Callbacks()
    run_turn(r, ctx, "kal subah theek hai", cb)
    assert r.last_usage is not None
    assert r.last_usage["input_tokens"] >= 50
    assert r.last_usage["output_tokens"] > 0
    assert r.last_usage["provider"] == "fake"


# extra: already closed doors
def test_handoff_context_sends_nothing():
    r = runner()
    ctx = make_ctx(handoff=True)
    cb = Callbacks()
    reply = run_turn(r, ctx, "hello", cb)
    assert reply.messages == []
    assert cb.actions == []
    assert reply.handoff is True


def test_opted_out_context_sends_nothing():
    r = runner()
    ctx = make_ctx(opted_out=True, state="opted_out")
    cb = Callbacks()
    reply = run_turn(r, ctx, "STOP", cb)
    assert reply.messages == []
    assert cb.actions == []


# extra: reply shape carries language and message_meta
def test_reply_carries_language_and_message_meta():
    r = runner()
    ctx = make_ctx(language="hi")
    reply = r.opening(ctx)
    assert reply.language == "hi"
    r2 = runner(
        scripted=[
            turn("provide_slot", language="hi", day_offset=1, slot="morning"),
        ]
    )
    ctx2 = make_ctx()
    out = run_turn(r2, ctx2, "कल सुबह", Callbacks())
    assert out.language == "hi"
    assert out.message_meta[0]["pending"]["type"] == "reattempt"
    assert re.search(r"2026-12-22", out.messages[0])
