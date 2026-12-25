from app.models import Conversation, Message
from console_helpers import make_conv


def test_desk_reply_with_promise_is_blocked_and_not_stored(db, client):
    conv = make_conv(db, awb="AWB-GUARD", bot_paused=True)
    for text in (
        "I can give you 10% discount",
        "We will refund your money",
        "Free delivery for you",
    ):
        resp = client.post(
            f"/api/console/conversations/{conv.id}/reply", json={"text": text}
        )
        assert resp.status_code == 422, text
        detail = resp.json()["detail"]
        assert detail["code"] == "promise"
        assert "10%" not in detail["safe_text"]
    assert db.query(Message).count() == 0


def test_safe_desk_reply_is_stored_and_masks_phone(db, client):
    conv = make_conv(db, awb="AWB-SAFE", bot_paused=True)
    resp = client.post(
        f"/api/console/conversations/{conv.id}/reply",
        json={"text": "Our team will confirm your new slot shortly."},
    )
    assert resp.status_code == 200
    rows = db.query(Message).all()
    assert len(rows) == 1
    assert rows[0].sender == "desk"
    assert rows[0].masked_text == "Our team will confirm your new slot shortly."

    # A phone number in desk text is masked for logs/LLM, raw kept for the UI.
    resp2 = client.post(
        f"/api/console/conversations/{conv.id}/reply",
        json={"text": "Please call 9876543210 for help"},
    )
    assert resp2.status_code == 200
    db.expire_all()
    msgs = db.query(Message).order_by(Message.id.asc()).all()
    assert msgs[-1].masked_text == "Please call [PHONE] for help"
    assert msgs[-1].text == "Please call 9876543210 for help"


def test_reply_blocked_for_opted_out(db, client):
    conv = make_conv(db, awb="AWB-OPT-REPLY", opted_out=True, state="opted_out")
    resp = client.post(
        f"/api/console/conversations/{conv.id}/reply", json={"text": "Hello"}
    )
    assert resp.status_code == 409
    assert db.query(Message).count() == 0
    assert db.get(Conversation, conv.id).opted_out is True
