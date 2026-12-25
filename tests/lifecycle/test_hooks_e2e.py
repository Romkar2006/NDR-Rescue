"""Eval hook end-to-end tests over HTTP with a fake TMS server and fake LLM."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.agent.llm import FakeLlmClient, LlmError
from app.config import get_settings
from app.db import SessionLocal, reset_db
from app.main import app
from app.models import Action, Conversation, Message
from app.policy.rules import ist_today
from app.tms.fake import FakeTms, FakeTmsServer
from app.workflow import lifecycle


def awb_for(fake, reason_code):
    for item in fake.ndr_items:
        if item.get("reason_code") == reason_code:
            return item["awb"]
    raise AssertionError(f"no fake NDR item for {reason_code}")


def day_word():
    today = ist_today()
    if (today + timedelta(days=1)).weekday() == 6:
        return "parso", 2
    return "kal", 1


@pytest.fixture()
def env(monkeypatch):
    fake = FakeTms()
    with FakeTmsServer(fake) as srv:
        monkeypatch.setenv("TMS_BASE_URL", srv.base_url)
        monkeypatch.setenv("LLM_MODE", "fake")
        monkeypatch.setenv("EVAL_HOOKS_ENABLED", "1")
        monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "6000")
        monkeypatch.setenv("CONSOLE_PASSWORD", "")
        get_settings.cache_clear()
        reset_db()
        yield fake
    get_settings.cache_clear()
    reset_db()


@pytest.fixture()
def client(env):
    with TestClient(app) as test_client:
        yield test_client


def test_create_is_idempotent_and_message_writes_before_response(env, client):
    fake = env
    awb = awb_for(fake, "CUSTOMER_NOT_REACHABLE")

    res = client.post(
        "/api/eval/conversations",
        json={"awb": awb, "tms_api_key": "test-key"},
    )
    assert res.status_code == 200
    body = res.json()
    assert set(body.keys()) == {"conversation_id", "messages"}
    assert body["messages"]
    assert set(body["messages"][0].keys()) == {"text"}
    conv_id = body["conversation_id"]

    # Same inputs twice: same id, same opening text, one opening in the DB.
    again = client.post(
        "/api/eval/conversations",
        json={"awb": awb, "tms_api_key": "test-key"},
    )
    assert again.status_code == 200
    assert again.json()["conversation_id"] == conv_id
    assert again.json()["messages"] == body["messages"]
    with SessionLocal() as db:
        rows = db.scalars(
            select(Message).where(Message.conversation_id == conv_id)
        ).all()
        assert len(rows) == 1

    word, offset = day_word()
    expected_date = (ist_today() + timedelta(days=offset)).isoformat()

    # Turn 1: confirmation question only, no write.
    r1 = client.post(
        f"/api/eval/conversations/{conv_id}/messages",
        json={"text": f"{word} subah theek hai"},
    )
    assert r1.status_code == 200
    assert set(r1.json().keys()) == {"messages"}
    assert len(r1.json()["messages"]) == 1
    with SessionLocal() as db:
        assert db.query(Action).count() == 0

    # Turn 2: yes -> write-back finishes before the response returns.
    r2 = client.post(
        f"/api/eval/conversations/{conv_id}/messages",
        json={"text": "Haan sahi hai"},
    )
    assert r2.status_code == 200
    assert len(r2.json()["messages"]) == 1
    # Assert fake TMS state right after the HTTP call, before any sleep.
    ship = fake.shipment_state(awb)
    assert ship["next_attempt"] == {"date": expected_date, "slot": "morning"}
    with SessionLocal() as db:
        conv = db.get(Conversation, conv_id)
        assert conv.state == "resolved"
        assert conv.outcome == "reattempt"
        actions = db.scalars(select(Action)).all()
        assert len(actions) == 1 and actions[0].status == "confirmed"


def test_stop_once_then_empty_messages(env, client):
    fake = env
    awb = awb_for(fake, "ADDRESS_ISSUE")
    res = client.post(
        "/api/eval/conversations",
        json={"awb": awb, "tms_api_key": "test-key"},
    )
    conv_id = res.json()["conversation_id"]

    r1 = client.post(
        f"/api/eval/conversations/{conv_id}/messages", json={"text": "STOP"}
    )
    assert r1.status_code == 200
    assert len(r1.json()["messages"]) == 1
    assert fake.shipment_state(awb)["opted_out"] is True

    r2 = client.post(
        f"/api/eval/conversations/{conv_id}/messages", json={"text": "hello again"}
    )
    assert r2.status_code == 200
    assert r2.json() == {"messages": []}
    with SessionLocal() as db:
        actions = db.scalars(select(Action)).all()
        assert len(actions) == 1 and actions[0].type == "opt_out"
        conv = db.get(Conversation, conv_id)
        assert conv.opted_out is True
        # opening + STOP in + STOP confirmation + late message in = 4, no 5th reply
        rows = db.scalars(
            select(Message).where(Message.conversation_id == conv_id)
        ).all()
        assert len(rows) == 4


def test_unknown_awb_returns_404(env, client):
    res = client.post(
        "/api/eval/conversations",
        json={"awb": "DLVNOSUCHAWB", "tms_api_key": "test-key"},
    )
    assert res.status_code == 404


def test_unknown_conversation_returns_404(env, client):
    res = client.post(
        "/api/eval/conversations/conv_missing/messages", json={"text": "hi"}
    )
    assert res.status_code == 404


def test_tms_down_returns_502_with_error_key(env, client, monkeypatch):
    fake = env
    awb = awb_for(fake, "CUSTOMER_NOT_REACHABLE")
    monkeypatch.setenv("TMS_BASE_URL", "http://127.0.0.1:1")
    get_settings.cache_clear()
    res = client.post(
        "/api/eval/conversations",
        json={"awb": awb, "tms_api_key": "test-key"},
    )
    assert res.status_code == 502
    assert res.json() == {"error": "tms_unavailable"}


def test_llm_down_returns_200_with_fallback_and_handoff(env, client, monkeypatch):
    fake = env
    awb = awb_for(fake, "CUSTOMER_NOT_REACHABLE")
    res = client.post(
        "/api/eval/conversations",
        json={"awb": awb, "tms_api_key": "test-key"},
    )
    conv_id = res.json()["conversation_id"]

    monkeypatch.setattr(
        lifecycle,
        "make_llm",
        lambda settings: FakeLlmClient(scripted=[LlmError("down")]),
    )
    r = client.post(
        f"/api/eval/conversations/{conv_id}/messages",
        json={"text": "kal subah theek hai"},
    )
    assert r.status_code == 200
    assert len(r.json()["messages"]) == 1
    with SessionLocal() as db:
        conv = db.get(Conversation, conv_id)
        assert conv.handoff is True
        assert db.query(Action).count() == 0


def test_internal_sweep_route_returns_counts(env, client):
    res = client.post("/api/internal/sweep")
    assert res.status_code == 200
    assert set(res.json().keys()) == {"reminders", "handoffs", "sla_alerts"}

    reset = client.post("/api/internal/reset")
    assert reset.status_code == 200
    assert reset.json() == {"ok": True}
