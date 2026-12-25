from datetime import timedelta

from app.policy.rules import ist_today
from app.tms.client import TmsClient
from app.tms.fake import FakeTms
from app.tms.ratelimit import RateLimiter


def valid_date() -> str:
    day = ist_today() + timedelta(days=1)
    if day.weekday() == 6:
        day += timedelta(days=1)
    return day.isoformat()


def _client(fake, sleeps=None):
    return TmsClient(
        api_key="k",
        transport=fake.transport(),
        rate_limiter=RateLimiter(1000),
        sleep_fn=(sleeps.append if sleeps is not None else (lambda s: None)),
    )


def test_lost_response_after_write_is_confirmed_by_readback():
    fake = FakeTms()
    awb = fake.ndr_items[0]["awb"]
    date = valid_date()
    fake.drop_response_after_write(1)
    client = _client(fake)

    res = client.schedule_reattempt(awb, date, "morning")
    assert res["ok"] is True
    assert res["status"] == "confirmed"
    assert res["detail"] == "readback_confirmed"
    assert fake.write_count == 1
    assert res["readback"]["next_attempt"] == {"date": date, "slot": "morning"}
    state = fake.shipment_state(awb)
    assert state["next_attempt"] == {"date": date, "slot": "morning"}

    # Second logical call with the same key: deduped, no second booking.
    again = client.schedule_reattempt(
        awb, date, "morning", idempotency_key=res["idempotency_key"]
    )
    assert again["ok"] is True
    assert again["status"] == "confirmed"
    assert fake.write_count == 1
    events = [e for e in state["timeline"] if e["event"] == "REATTEMPT_SCHEDULED"]
    assert len(events) == 1


def test_timeout_then_retry_uses_same_key_and_confirms():
    fake = FakeTms()
    awb = fake.ndr_items[0]["awb"]
    date = valid_date()
    fake.timeout_next(1)
    client = _client(fake)

    res = client.schedule_reattempt(awb, date, "evening")
    assert res["ok"] is True
    assert res["status"] == "confirmed"
    assert fake.write_count == 1
    write_keys = [
        r["headers"].get("idempotency-key")
        for r in fake.requests
        if r["method"] == "POST" and r["path"].endswith("/reattempt")
    ]
    assert len(write_keys) >= 1
    assert len(set(write_keys)) == 1
    assert fake.shipment_state(awb)["next_attempt"] == {"date": date, "slot": "evening"}
