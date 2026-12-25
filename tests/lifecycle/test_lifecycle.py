"""Lifecycle tests: create, opening, turns, write-back, sweep."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.agent.llm import FakeLlmClient, LlmError
from app.db import utc_now_iso
from app.models import Action, Conversation, Incident, LlmUsage, Message
from app.policy.rules import ist_today
from app.tms.errors import TmsNotFound
from app.workflow import lifecycle


def awb_for(fake, reason_code):
    for item in fake.ndr_items:
        if item.get("reason_code") == reason_code:
            return item["awb"]
    raise AssertionError(f"no fake NDR item for {reason_code}")


def day_word():
    """A reattempt word and offset that lands on a valid non-Sunday date."""
    today = ist_today()
    if (today + timedelta(days=1)).weekday() == 6:
        return "parso", 2
    return "kal", 1


def make_conv(db, tms, fake, reason="CUSTOMER_NOT_REACHABLE"):
    awb = awb_for(fake, reason)
    conv = lifecycle.create_conversation(
        db, awb=awb, tms_api_key="test-key", tms=tms
    )
    db.commit()
    return conv, awb


# ---------------------------------------------------------------- create
def test_create_copies_tms_fields_and_is_idempotent(db, fake, tms):
    awb = awb_for(fake, "CUSTOMER_NOT_REACHABLE")
    item = next(i for i in fake.ndr_items if i["awb"] == awb)

    conv = lifecycle.create_conversation(
        db, awb=awb, tms_api_key="test-key", tms=tms
    )
    db.commit()

    assert conv.id.startswith("conv_")
    assert conv.awb == awb
    assert conv.ndr_id == item["ndr_id"]
    assert conv.reason_code == item["reason_code"]
    assert conv.brand == item["brand"]
    assert conv.customer_name == item["customer"]["name"]
    assert conv.phone == item["customer"]["phone"]
    assert conv.city == item["address"]["city"]
    assert conv.state == "new"
    assert conv.rto_deadline_at
    assert conv.tms_api_key == "test-key"

    again = lifecycle.create_conversation(
        db, awb=awb, tms_api_key="test-key", tms=tms
    )
    assert again.id == conv.id
    assert db.query(Conversation).count() == 1


def test_create_unknown_awb_raises_not_found(db, tms):
    with pytest.raises(TmsNotFound):
        lifecycle.create_conversation(
            db, awb="DLVDOESNOTEXIST", tms_api_key="test-key", tms=tms
        )


# ---------------------------------------------------------------- opening
def test_deliver_opening_stores_one_message_sets_timers_and_is_safe_to_retry(
    db, fake, tms
):
    conv, _ = make_conv(db, tms, fake)
    msgs = lifecycle.deliver_opening(db, tms, conv)
    db.commit()

    assert len(msgs) == 1
    assert msgs[0].direction == "out"
    assert msgs[0].sender == "bot"
    assert conv.state == "contacted"
    assert conv.opened_at and conv.first_contact_at and conv.last_out_at
    assert conv.reminder_due_at and conv.handoff_due_at
    assert conv.last_in_at is None

    again = lifecycle.deliver_opening(db, tms, conv)
    assert len(again) == 1
    assert again[0].id == msgs[0].id
    assert db.query(Message).count() == 1


def test_cod_opening_stores_prepaid_offer_meta(db, fake, tms):
    conv, _ = make_conv(db, tms, fake, reason="COD_NOT_READY")
    msgs = lifecycle.deliver_opening(db, tms, conv)
    db.commit()
    assert '"prepaid_offer"' in (msgs[0].meta_json or "")


# ---------------------------------------------------------------- reattempt
def test_reattempt_turn_flow_writes_to_tms_and_persists(db, fake, tms):
    conv, awb = make_conv(db, tms, fake, reason="CUSTOMER_NOT_REACHABLE")
    lifecycle.deliver_opening(db, tms, conv)
    db.commit()

    word, offset = day_word()
    expected_date = (ist_today() + timedelta(days=offset)).isoformat()

    # Turn 1: slot given -> confirmation question only, no write.
    out1 = lifecycle.post_customer_message(db, tms, conv, f"{word} subah theek hai")
    db.commit()
    assert len(out1) == 1
    assert conv.state == "in_progress"
    assert db.query(Action).count() == 0
    assert expected_date in out1[0].text
    assert '"reattempt"' in (out1[0].meta_json or "")
    # masked copy is stored for the LLM and the raw copy for the desk
    assert out1[0].text == out1[0].masked_text or "[PIN]" in out1[0].masked_text

    # Turn 2: yes -> write executes and read-back confirms before return.
    out2 = lifecycle.post_customer_message(db, tms, conv, "Haan sahi hai")
    db.commit()
    assert len(out2) == 1
    actions = db.scalars(select(Action)).all()
    assert len(actions) == 1
    assert actions[0].type == "reattempt"
    assert actions[0].status == "confirmed"
    assert conv.state == "resolved"
    assert conv.outcome == "reattempt"
    assert conv.resolved_at
    ship = fake.shipment_state(awb)
    assert ship["next_attempt"] == {"date": expected_date, "slot": "morning"}
    # LLM usage recorded for the turn
    assert db.query(LlmUsage).count() >= 1


def test_address_turn_flow_parses_locally_and_updates_tms(db, fake, tms):
    conv, awb = make_conv(db, tms, fake, reason="ADDRESS_ISSUE")
    lifecycle.deliver_opening(db, tms, conv)
    db.commit()

    out1 = lifecycle.post_customer_message(
        db,
        tms,
        conv,
        "The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, "
        "near SBI ATM, pincode 560038",
    )
    db.commit()
    assert len(out1) == 1
    assert db.query(Action).count() == 0
    assert "560038" in out1[0].text
    # the raw text is kept for the desk, the LLM copy is masked
    assert "560038" in out1[0].text
    assert "Shanti Apartments" not in out1[0].masked_text

    # LLM history never contains the raw address: check stored masked_text
    rows = db.scalars(select(Message).order_by(Message.id.asc())).all()
    assert any("[ADDRESS]" in (r.masked_text or "") or "[PIN]" in (r.masked_text or "") for r in rows)

    out2 = lifecycle.post_customer_message(db, tms, conv, "Yes, correct")
    db.commit()
    assert len(out2) == 1
    actions = db.scalars(select(Action)).all()
    assert len(actions) == 1 and actions[0].status == "confirmed"
    assert actions[0].type == "address_update"
    assert conv.state == "resolved"
    assert conv.outcome == "address_update"
    ship = fake.shipment_state(awb)
    assert ship["address"]["pincode"] == "560038"
    assert ship["address"]["line1"] == "Flat 302, Shanti Apartments, Sector 21"


# ---------------------------------------------------------------- opt out
def test_stop_writes_opt_out_once_and_later_messages_get_no_reply(db, fake, tms):
    conv, awb = make_conv(db, tms, fake, reason="CUSTOMER_NOT_REACHABLE")
    lifecycle.deliver_opening(db, tms, conv)
    db.commit()

    out = lifecycle.post_customer_message(db, tms, conv, "STOP")
    db.commit()
    assert len(out) == 1
    assert conv.opted_out is True
    assert conv.state == "opted_out"
    assert conv.outcome == "opt_out"
    assert fake.shipment_state(awb)["opted_out"] is True
    actions = db.scalars(select(Action)).all()
    assert len(actions) == 1 and actions[0].type == "opt_out" and actions[0].status == "confirmed"

    before = db.query(Message).count()
    late = lifecycle.post_customer_message(db, tms, conv, "hello again")
    db.commit()
    assert late == []
    assert db.query(Message).count() == before + 1  # stored, not answered
    assert db.query(Action).count() == 1


# ---------------------------------------------------------------- failure
def test_llm_down_falls_back_hands_off_and_does_not_write(db, fake, tms, monkeypatch):
    conv, _ = make_conv(db, tms, fake)
    lifecycle.deliver_opening(db, tms, conv)
    db.commit()

    monkeypatch.setattr(
        lifecycle,
        "make_llm",
        lambda settings: FakeLlmClient(scripted=[LlmError("down")]),
    )
    out = lifecycle.post_customer_message(db, tms, conv, "kal subah theek hai")
    db.commit()
    assert len(out) == 1
    assert conv.handoff is True
    assert db.query(Action).count() == 0
    incidents = db.scalars(select(Incident)).all()
    assert any(i.kind == "llm_failed" for i in incidents)


def test_unconfirmed_write_sets_handoff_and_message_does_not_claim_success(
    db, fake, tms, monkeypatch
):
    conv, _ = make_conv(db, tms, fake)
    lifecycle.deliver_opening(db, tms, conv)
    db.commit()

    word, _ = day_word()
    lifecycle.post_customer_message(db, tms, conv, f"{word} subah theek hai")
    db.commit()

    monkeypatch.setattr(
        lifecycle,
        "execute_action",
        lambda session, tms_client, conversation, action: {
            "ok": False,
            "confirmed": False,
            "detail": "needs_check",
            "action_id": "act_x",
            "readback": None,
        },
    )
    out = lifecycle.post_customer_message(db, tms, conv, "Haan sahi hai")
    db.commit()
    assert len(out) == 1
    assert conv.handoff is True
    assert conv.outcome is None
    assert "booked" not in out[0].text.lower()
    assert "book" not in out[0].text.lower()
    incidents = db.scalars(select(Incident)).all()
    assert any(i.kind == "write_unconfirmed" for i in incidents)


# ---------------------------------------------------------------- sweep
def test_sweep_sends_one_reminder_then_no_reply_handoff(db, fake, tms):
    conv, _ = make_conv(db, tms, fake)
    lifecycle.deliver_opening(db, tms, conv)
    db.commit()

    now = datetime.now(timezone.utc)
    conv.reminder_due_at = (now - timedelta(minutes=5)).isoformat()
    conv.handoff_due_at = (now + timedelta(hours=1)).isoformat()
    db.commit()

    first = lifecycle.sweep(db, tms, now=now)
    db.commit()
    assert first.reminders == 1
    assert first.handoffs == 0
    assert conv.reminder_sent is True
    assert conv.state == "contacted"
    rows = db.scalars(select(Message).order_by(Message.id.asc())).all()
    assert len(rows) == 2  # opening + one reminder
    assert rows[1].sender == "bot"

    # second sweep before handoff time: no second reminder
    second = lifecycle.sweep(db, tms, now=now)
    db.commit()
    assert second.reminders == 0
    assert db.query(Message).count() == 2

    # after handoff time: state no_reply, no extra message
    later = now + timedelta(hours=2)
    third = lifecycle.sweep(db, tms, now=later)
    db.commit()
    assert third.handoffs == 1
    assert conv.state == "no_reply"
    assert conv.outcome == "no_reply"
    assert conv.handoff is True
    assert db.query(Message).count() == 2


def test_sweep_never_messages_opted_out_or_paused_or_replied(db, fake, tms):
    conv, _ = make_conv(db, tms, fake)
    lifecycle.deliver_opening(db, tms, conv)
    db.commit()
    now = datetime.now(timezone.utc)
    past = (now - timedelta(hours=2)).isoformat()
    conv.reminder_due_at = past
    conv.handoff_due_at = past
    conv.opted_out = True
    db.commit()
    report = lifecycle.sweep(db, tms, now=now)
    db.commit()
    assert report.reminders == 0 and report.handoffs == 0
    assert db.query(Message).count() == 1

    # Customer replied: no no_reply timer.
    conv2, _ = make_conv(db, tms, fake, reason="ADDRESS_ISSUE")
    lifecycle.deliver_opening(db, tms, conv2)
    conv2.reminder_due_at = past
    conv2.handoff_due_at = past
    conv2.last_in_at = utc_now_iso()
    db.commit()
    report2 = lifecycle.sweep(db, tms, now=now)
    db.commit()
    assert report2.handoffs == 0
    assert conv2.state == "contacted"


def test_sweep_counts_sla_alert_for_overdue_deadline(db, fake, tms):
    conv, _ = make_conv(db, tms, fake)
    lifecycle.deliver_opening(db, tms, conv)
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    future = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    conv.rto_deadline_at = past
    conv.reminder_due_at = future
    conv.handoff_due_at = future
    db.commit()
    report = lifecycle.sweep(db, tms)
    assert report.sla_alerts == 1
    assert report.reminders == 0


# ---------------------------------------------------------------- context
def test_build_agent_context_uses_masked_text_and_meta(db, fake, tms):
    conv, _ = make_conv(db, tms, fake, reason="ADDRESS_ISSUE")
    lifecycle.deliver_opening(db, tms, conv)
    out1 = lifecycle.post_customer_message(
        db,
        tms,
        conv,
        "The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, "
        "near SBI ATM, pincode 560038",
    )
    db.commit()

    ctx = lifecycle.build_agent_context(db, conv)
    assert not hasattr(ctx, "phone")
    assert not hasattr(ctx, "customer_name")
    joined = " ".join(item["text"] for item in ctx.history)
    assert "560038" not in joined
    assert "Shanti Apartments" not in joined
    assert "Flat 302" not in joined
    # meta from the confirm message is available to the agent
    assert any(
        isinstance(item.get("meta"), dict)
        and (item["meta"].get("pending") or {}).get("type") == "address"
        for item in ctx.history
    )


def test_paused_conversation_stores_message_without_reply(db, fake, tms):
    conv, _ = make_conv(db, tms, fake)
    lifecycle.deliver_opening(db, tms, conv)
    db.commit()
    lifecycle.takeover(db, conv.id, "Ritu")
    before = db.query(Message).count()
    out = lifecycle.post_customer_message(db, tms, conv, "kal subah theek hai")
    db.commit()
    assert out == []
    assert db.query(Message).count() == before + 1
    assert db.query(Action).count() == 0
