import json

from app.models import Action, Incident, Message
from console_helpers import make_conv


def test_detail_has_timeline_actions_readback_incidents_and_no_key(db, client):
    conv = make_conv(
        db,
        awb="AWB-DETAIL",
        tms_api_key="never-leak-this-key",
        customer_name="Asha Rao",
        phone="9000000001",
        city="Pune",
        language="hi",
    )
    db.add(
        Message(
            conversation_id=conv.id,
            direction="out",
            sender="bot",
            text="Namaste",
            masked_text="Namaste",
        )
    )
    db.add(
        Message(
            conversation_id=conv.id,
            direction="in",
            sender="customer",
            text="Yes, correct",
            masked_text="Yes, correct",
        )
    )
    db.add(
        Action(
            id="act_detail_1",
            conversation_id=conv.id,
            awb=conv.awb,
            type="reattempt",
            payload_json=json.dumps({"date": "2026-12-26", "slot": "morning", "note": ""}),
            idempotency_key="AWB-DETAIL:reattempt:abc",
            status="confirmed",
            tms_response_json=json.dumps({"status": "REATTEMPT_SCHEDULED"}),
            readback_json=json.dumps(
                {"status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-26", "slot": "morning"}}
            ),
            detail="confirmed",
        )
    )
    db.add(Incident(conversation_id=conv.id, kind="promise_blocked", detail="promise"))
    db.commit()

    resp = client.get(f"/api/console/conversations/{conv.id}")
    assert resp.status_code == 200
    body = resp.json()
    text = json.dumps(body)
    assert "never-leak-this-key" not in text
    assert "tms_api_key" not in text

    c = body["conversation"]
    assert c["awb"] == "AWB-DETAIL"
    assert c["customer_name"] == "Asha Rao"
    assert c["phone"] == "9000000001"
    assert c["city"] == "Pune"
    assert c["language"] == "hi"
    assert c["state"] == "in_progress"

    assert [m["direction"] for m in body["messages"]] == ["out", "in"]
    assert body["messages"][0]["sender"] == "bot"

    assert len(body["actions"]) == 1
    action = body["actions"][0]
    assert action["type"] == "reattempt"
    assert action["status"] == "confirmed"
    assert action["payload"]["date"] == "2026-12-26"
    assert action["readback"]["next_attempt"]["slot"] == "morning"
    assert action["idempotency_key"] == "AWB-DETAIL:reattempt:abc"

    assert len(body["incidents"]) == 1
    assert body["incidents"][0]["kind"] == "promise_blocked"


def test_detail_unknown_id_is_404(db, client):
    resp = client.get("/api/console/conversations/conv_missing")
    assert resp.status_code == 404
