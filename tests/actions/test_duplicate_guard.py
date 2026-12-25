from app.models import Action, Conversation
from app.workflow.actions import execute_action

from action_helpers import make_conv, valid_date


def test_second_execute_returns_stored_confirmed_without_http(db, fake, tms):
    conv = make_conv(db)
    date = valid_date()
    action = {"type": "reattempt", "payload": {"date": date, "slot": "morning", "note": "after 5pm"}}

    first = execute_action(db, tms, conv, action)
    assert first["ok"] and first["confirmed"]
    requests_after_first = len(fake.requests)

    second = execute_action(db, tms, conv, action)
    assert second["ok"] and second["confirmed"]
    assert second["action_id"] == first["action_id"]
    assert second["detail"] == "duplicate_existing"
    assert len(fake.requests) == requests_after_first
    assert fake.write_count == 1

    rows = db.query(Action).filter(Action.awb == conv.awb).all()
    assert len(rows) == 1
    assert rows[0].status == "confirmed"
    refreshed = db.get(Conversation, conv.id)
    assert refreshed.state == "resolved"
    assert refreshed.outcome == "reattempt"
    assert refreshed.resolved_at


def test_confirmed_different_case_payload_still_blocks(db, fake, tms):
    conv = make_conv(db)
    date = valid_date()
    first = execute_action(
        db, tms, conv,
        {"type": "reattempt", "payload": {"date": date, "slot": "morning", "note": ""}},
    )
    assert first["confirmed"]
    second = execute_action(
        db, tms, conv,
        {"type": "reattempt", "payload": {"date": date, "slot": "evening", "note": "change"}},
    )
    assert second["confirmed"]
    assert second["detail"] == "duplicate_existing"
    assert fake.write_count == 1
    assert fake.shipment_state(conv.awb)["next_attempt"]["slot"] == "morning"
