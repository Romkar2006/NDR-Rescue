import uuid

from app.models import Conversation, Message, NdrSeen
from app.tms.client import TmsClient
from app.tms.fake import FakeTms
from app.tms.ratelimit import RateLimiter
from app.workflow import poller


def make_create(session, *, awb, tms_api_key, tms):
    ship = tms.get_shipment(awb)
    conv = Conversation(
        id=f"conv_{uuid.uuid4().hex}",
        awb=awb,
        tms_api_key=tms_api_key,
        brand=ship.get("brand", ""),
        reason_code="CUSTOMER_NOT_REACHABLE",
        city=(ship.get("address") or {}).get("city", ""),
        state="new",
    )
    session.add(conv)
    session.flush()
    return conv


def make_deliver(session, tms, conv):
    msg = Message(
        conversation_id=conv.id,
        direction="out",
        sender="bot",
        text="Opening",
        masked_text="Opening",
    )
    session.add(msg)
    conv.state = "contacted"
    session.flush()
    return [msg]


def _client(fake):
    return TmsClient(
        api_key="poll-key",
        transport=fake.transport(),
        rate_limiter=RateLimiter(1000),
        sleep_fn=lambda s: None,
    )


def test_poll_twice_creates_one_conversation_per_awb(db):
    poller.reset_state()
    fake = FakeTms()
    fake.ndr_items = fake.ndr_items[:3]
    tms = _client(fake)

    first = poller.poll_once(
        db, tms, create_fn=make_create, deliver_fn=make_deliver,
        full_scan=True, now=1000.0,
    )
    assert first["created"] == 3
    assert first["pages"] == 1

    second = poller.poll_once(
        db, tms, create_fn=make_create, deliver_fn=make_deliver,
        full_scan=True, now=2000.0,
    )
    assert second["created"] == 0
    assert second["existing"] == 3

    assert db.query(Conversation).count() == 3
    assert db.query(Message).count() == 3
    assert db.query(NdrSeen).count() == 3


def test_non_full_scan_reads_page_one_only(db):
    poller.reset_state()
    fake = FakeTms()
    fake.ndr_items = fake.ndr_items[:120]
    tms = _client(fake)
    report = poller.poll_once(
        db, tms, create_fn=make_create, deliver_fn=make_deliver,
        full_scan=False, now=1000.0,
    )
    assert report["pages"] == 1
    assert report["created"] == 50
    assert db.query(Conversation).count() == 50


def test_extract_awbs_from_any_shape():
    assert poller.extract_awbs({"event": "ndr.created", "data": {"awb": "A1"}}) == ["A1"]
    assert poller.extract_awbs({"events": [{"awb": "B2"}, {"nested": {"awb": "C3"}}]}) == ["B2", "C3"]
    assert poller.extract_awbs({"awb": "A1", "other": {"awb": "A1"}}) == ["A1"]
    assert poller.extract_awbs({}) == []
    assert poller.extract_awbs(None) == []
