from app.models import Incident, Message
from console_helpers import make_conv


def test_takeover_sets_paused_and_release_clears(db, client):
    conv = make_conv(db, awb="AWB-TAKE", state="in_progress")
    resp = client.post(
        f"/api/console/conversations/{conv.id}/takeover", json={"desk_name": "Ritu"}
    )
    assert resp.status_code == 200
    assert resp.json()["bot_paused"] is True
    incident = db.query(Incident).filter(Incident.conversation_id == conv.id).first()
    assert incident is not None
    assert incident.kind == "takeover"
    assert incident.detail == "desk:Ritu"

    resp2 = client.post(f"/api/console/conversations/{conv.id}/release", json={})
    assert resp2.status_code == 200
    assert resp2.json()["bot_paused"] is False


def test_takeover_validates_desk_name(db, client):
    conv = make_conv(db, awb="AWB-TAKE2")
    resp = client.post(
        f"/api/console/conversations/{conv.id}/takeover", json={"desk_name": "  "}
    )
    assert resp.status_code == 422


def test_takeover_and_release_409_on_opted_out(db, client):
    conv = make_conv(db, awb="AWB-OPT", opted_out=True, state="opted_out")
    r1 = client.post(
        f"/api/console/conversations/{conv.id}/takeover", json={"desk_name": "Ritu"}
    )
    assert r1.status_code == 409
    r2 = client.post(f"/api/console/conversations/{conv.id}/release", json={})
    assert r2.status_code == 409


def test_desk_reply_stored_as_out_desk_and_bot_stays_paused(db, client):
    conv = make_conv(db, awb="AWB-REPLY", bot_paused=True)
    resp = client.post(
        f"/api/console/conversations/{conv.id}/reply",
        json={"text": "Our team will call you shortly."},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["direction"] == "out"
    assert body["sender"] == "desk"
    assert body["text"] == "Our team will call you shortly."
    msg = db.get(Message, body["id"])
    assert msg.direction == "out" and msg.sender == "desk"
    db.expire_all()
    refreshed = db.get(type(conv), conv.id)
    assert refreshed.bot_paused is True


def test_reply_auto_pauses_bot(db, client):
    conv = make_conv(db, awb="AWB-AUTOPAUSE", bot_paused=False)
    resp = client.post(
        f"/api/console/conversations/{conv.id}/reply", json={"text": "Hello from desk"}
    )
    assert resp.status_code == 200
    db.expire_all()
    assert db.get(type(conv), conv.id).bot_paused is True
