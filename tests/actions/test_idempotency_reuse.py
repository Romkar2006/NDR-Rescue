from app.models import Action
from app.workflow.actions import execute_action

from action_helpers import make_conv, valid_date


def test_same_row_key_reused_and_one_booking_in_state(db, fake, tms):
    conv = make_conv(db)
    date = valid_date()
    action = {"type": "reattempt", "payload": {"date": date, "slot": "morning", "note": ""}}

    first = execute_action(db, tms, conv, action)
    assert first["ok"] and first["confirmed"]
    row = db.get(Action, first["action_id"])
    key = row.idempotency_key
    assert fake.write_count == 1
    assert len(fake.idempotency) == 1

    # Simulate a crash before commit: the row is back to pending with the same key.
    row.status = "pending"
    db.commit()
    db.expire_all()
    conv = db.get(type(conv), conv.id)

    second = execute_action(db, tms, conv, action)
    assert second["ok"] and second["confirmed"]
    assert second["action_id"] == first["action_id"]
    row = db.get(Action, first["action_id"])
    assert row.idempotency_key == key
    # Fake saw one unique key and applied one re-attempt only.
    assert len(fake.idempotency) == 1
    assert fake.write_count == 1
    state = fake.shipment_state(conv.awb)
    events = [e for e in state["timeline"] if e["event"] == "REATTEMPT_SCHEDULED"]
    assert len(events) == 1
    assert state["next_attempt"] == {"date": date, "slot": "morning"}


def test_failed_row_is_reused_with_same_key(db, fake, tms):
    conv = make_conv(db)
    date = valid_date()
    action = {"type": "reattempt", "payload": {"date": date, "slot": "morning", "note": ""}}

    # First call fails at validation (bad slot), no retry.
    bad = {"type": "reattempt", "payload": {"date": date, "slot": "night", "note": ""}}
    first = execute_action(db, tms, conv, bad)
    assert not first["ok"]
    row = db.get(Action, first["action_id"])
    assert row.status == "failed"
    key = row.idempotency_key

    # Same payload again: same row and key, same failure, no new row.
    second = execute_action(db, tms, conv, bad)
    assert second["action_id"] == first["action_id"]
    rows = db.query(Action).filter(Action.conversation_id == conv.id).all()
    assert len(rows) == 1
    assert rows[0].idempotency_key == key
