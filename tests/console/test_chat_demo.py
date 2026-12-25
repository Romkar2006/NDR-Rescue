import json
import uuid

from app.models import Message
from app.workflow import lifecycle
from console_helpers import make_conv


def test_get_chat_hides_phone_address_and_key(db, client):
    conv = make_conv(
        db,
        awb="AWB-CHAT",
        tms_api_key="never-show-this-key",
        customer_name="Asha Rao",
        phone="9000000001",
        city="Pune",
        language="hi",
        brand="Wakefit",
    )
    db.add(
        Message(
            conversation_id=conv.id,
            direction="out",
            sender="bot",
            text="नमस्ते! क्या आपको कल डिलीवरी ठीक है?",
            masked_text="नमस्ते! क्या आपको कल डिलीवरी ठीक है?",
        )
    )
    db.commit()
    resp = client.get(f"/api/chat/{conv.id}")
    assert resp.status_code == 200
    body = resp.json()
    text = json.dumps(body)
    for secret in ("never-show-this-key", "9000000001", "Asha Rao", "Pune"):
        assert secret not in text
    assert "tms_api_key" not in text
    assert body["state"] == "in_progress"
    assert body["language"] == "hi"
    assert body["brand"] == "Wakefit"
    assert body["messages"][0]["sender"] == "bot"


def test_get_chat_unknown_id_404(db, client):
    assert client.get("/api/chat/conv_missing").status_code == 404
    assert client.post("/api/chat/conv_missing/messages", json={"text": "hi"}).status_code == 404


def _fake_turn(reply_text="Thanks, noted."):
    def fake_post(session, tms, conversation, text, sender="customer"):
        session.add(
            Message(
                conversation_id=conversation.id,
                direction="in",
                sender="customer",
                text=text,
                masked_text=text,
            )
        )
        if conversation.opted_out:
            session.commit()
            return []
        bot_msg = Message(
            conversation_id=conversation.id,
            direction="out",
            sender="bot",
            text=reply_text,
            masked_text=reply_text,
        )
        session.add(bot_msg)
        session.commit()
        return [bot_msg]

    return fake_post


def test_post_chat_message_stores_customer_and_returns_bot(db, client, monkeypatch):
    conv = make_conv(db, awb="AWB-CHAT2")
    monkeypatch.setattr(lifecycle, "post_customer_message", _fake_turn())
    resp = client.post(f"/api/chat/{conv.id}/messages", json={"text": "Yes, tomorrow morning"})
    assert resp.status_code == 200
    msgs = resp.json()["messages"]
    assert [m["text"] for m in msgs] == ["Thanks, noted."]
    stored = db.query(Message).filter(Message.conversation_id == conv.id).all()
    assert sorted(m.sender for m in stored) == ["bot", "customer"]
    assert any(m.text == "Yes, tomorrow morning" for m in stored)


def test_post_chat_opted_out_returns_empty(db, client, monkeypatch):
    conv = make_conv(db, awb="AWB-CHAT3", opted_out=True, state="opted_out")
    monkeypatch.setattr(lifecycle, "post_customer_message", _fake_turn())
    resp = client.post(f"/api/chat/{conv.id}/messages", json={"text": "hello"})
    assert resp.status_code == 200
    assert resp.json()["messages"] == []
    stored = db.query(Message).filter(Message.conversation_id == conv.id).all()
    assert [m.text for m in stored] == ["hello"]


def test_post_chat_blank_text_422(db, client):
    conv = make_conv(db, awb="AWB-CHAT4")
    resp = client.post(f"/api/chat/{conv.id}/messages", json={"text": "   "})
    assert resp.status_code == 422
