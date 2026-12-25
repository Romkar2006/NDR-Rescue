from fastapi.testclient import TestClient

from app.main import app
from app.models import Conversation, Message
from app.tms.client import TmsClient
from app.tms.fake import FakeTms
from app.tms.ratelimit import RateLimiter
from app.workflow import lifecycle, poller

from test_poller_no_duplicates import make_create, make_deliver


def _client(fake):
    return TmsClient(
        api_key="hook-key",
        transport=fake.transport(),
        rate_limiter=RateLimiter(1000),
        sleep_fn=lambda s: None,
    )


def test_webhook_creates_conversation_once(db, monkeypatch):
    poller.reset_state()
    fake = FakeTms()
    tms_client = _client(fake)
    monkeypatch.setattr(poller, "TmsClient", lambda api_key: tms_client)
    monkeypatch.setattr(lifecycle, "create_conversation", make_create)
    monkeypatch.setattr(lifecycle, "deliver_opening", make_deliver)
    awb = fake.ndr_items[0]["awb"]

    with TestClient(app) as client:
        r1 = client.post("/api/webhooks/tms", json={"event": "ndr.created", "data": {"awb": awb}})
        r2 = client.post("/api/webhooks/tms", json={"events": [{"awb": awb}]})
        r3 = client.post("/api/webhooks/tms", json={"data": {"awb": "AWB-NOT-REAL"}})

    assert r1.status_code == 200
    assert r1.json()["received"] == 1
    assert r1.json()["outcomes"] == {"created": 1}
    assert r2.status_code == 200
    assert r3.status_code == 200

    db.expire_all()
    convs = db.query(Conversation).all()
    assert len(convs) == 1
    assert convs[0].awb == awb
    assert db.query(Message).count() == 1


def test_webhook_failure_enqueues_hint_for_poller(db, monkeypatch):
    poller.reset_state()
    fake = FakeTms()
    tms_client = _client(fake)
    monkeypatch.setattr(poller, "TmsClient", lambda api_key: tms_client)

    def broken_create(session, *, awb, tms_api_key, tms):
        raise RuntimeError("boom")

    monkeypatch.setattr(lifecycle, "create_conversation", broken_create)
    awb = fake.ndr_items[0]["awb"]
    with TestClient(app) as client:
        resp = client.post("/api/webhooks/tms", json={"awb": awb})
    assert resp.status_code == 200
    assert resp.json()["outcomes"] == {"queued": 1}
    assert awb in poller.drain_hints()
