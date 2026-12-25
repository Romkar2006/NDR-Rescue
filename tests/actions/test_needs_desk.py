from app.models import Action, Conversation, Incident
from app.workflow.actions import execute_action

from action_helpers import make_conv, valid_date


def test_unclear_readback_marks_needs_desk_and_incident(db, fake, tms):
    conv = make_conv(db)
    # Every request fails with 500: the write never confirms and read-back fails.
    fake.fail_next(100, 500)
    action = {"type": "reattempt", "payload": {"date": valid_date(), "slot": "morning", "note": ""}}
    out = execute_action(db, tms, conv, action)
    assert not out["ok"]
    assert not out["confirmed"]
    assert out["detail"] == "needs_check"
    row = db.get(Action, out["action_id"])
    assert row.status == "needs_desk"
    incidents = db.query(Incident).filter(Incident.conversation_id == conv.id).all()
    assert len(incidents) == 1
    assert incidents[0].kind == "write_unconfirmed"
    refreshed = db.get(Conversation, conv.id)
    assert refreshed.state == "in_progress"
    assert refreshed.outcome is None
    assert refreshed.resolved_at is None


def test_opt_out_confirms_and_sets_state(db, fake, tms):
    conv = make_conv(db)
    out = execute_action(db, tms, conv, {"type": "opt_out", "payload": {}})
    assert out["ok"] and out["confirmed"]
    refreshed = db.get(Conversation, conv.id)
    assert refreshed.opted_out is True
    assert refreshed.state == "opted_out"
    assert refreshed.outcome == "opt_out"
    assert fake.shipment_state(conv.awb)["opted_out"] is True


def test_opt_out_works_while_in_handoff(db, fake, tms):
    conv = make_conv(db, handoff=True)
    out = execute_action(db, tms, conv, {"type": "opt_out", "payload": {}})
    assert out["ok"] and out["confirmed"]
