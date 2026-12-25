from app.models import Action
from app.workflow.actions import execute_action

from action_helpers import make_conv


def test_unserviceable_pincode_makes_zero_write_calls(db, fake, tms):
    conv = make_conv(db)
    action = {
        "type": "address_update",
        "payload": {
            "line1": "Flat 302, Shanti Apartments",
            "landmark": "SBI ATM",
            "city": "Pune",
            "pincode": "000000",
        },
    }
    out = execute_action(db, tms, conv, action)
    assert not out["ok"]
    assert not out["confirmed"]
    assert out["detail"] == "pincode_not_serviceable"
    assert fake.write_count == 0
    paths = [r["path"] for r in fake.requests]
    assert paths == ["/v1/pincodes/000000"]
    row = db.get(Action, out["action_id"])
    assert row.status == "failed"


def test_serviceable_pincode_writes_address_and_confirms(db, fake, tms):
    conv = make_conv(db)
    action = {
        "type": "address_update",
        "payload": {
            "line1": "Flat 302, Shanti Apartments",
            "landmark": "SBI ATM",
            "city": "Pune",
            "pincode": "411021",
        },
    }
    out = execute_action(db, tms, conv, action)
    assert out["ok"] and out["confirmed"]
    assert fake.write_count == 1
    state = fake.shipment_state(conv.awb)
    assert state["address"]["pincode"] == "411021"
    assert state["address"]["line1"] == "Flat 302, Shanti Apartments"
    assert state["address"]["city"] == "Pune"
    row = db.get(Action, out["action_id"])
    assert row.status == "confirmed"
    assert "landmark" not in (row.readback_json or "")
    assert "Phone" not in (row.tms_response_json or "")
