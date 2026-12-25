from datetime import timedelta

from app.policy.rules import ist_today
from app.tms.client import TmsClient
from app.tms.fake import FakeTms
from app.tms.ratelimit import RateLimiter


def _date() -> str:
    day = ist_today() + timedelta(days=1)
    if day.weekday() == 6:
        day += timedelta(days=1)
    return day.isoformat()


def test_validation_error_no_retry_failed_with_safe_detail():
    fake = FakeTms()
    awb = fake.ndr_items[0]["awb"]
    sleeps = []
    client = TmsClient(
        api_key="k",
        transport=fake.transport(),
        rate_limiter=RateLimiter(1000),
        sleep_fn=sleeps.append,
    )
    res = client.schedule_reattempt(awb, _date(), "night")
    assert res["ok"] is False
    assert res["status"] == "failed"
    assert res["http_status"] == 422
    assert "VALIDATION_ERROR" in res["detail"]
    assert fake.write_count == 0
    assert len(fake.requests) == 1  # no retry on 4xx
    assert sleeps == []


def test_unknown_shipment_returns_failed_not_raise():
    fake = FakeTms()
    client = TmsClient(
        api_key="k",
        transport=fake.transport(),
        rate_limiter=RateLimiter(1000),
        sleep_fn=lambda s: None,
    )
    res = client.mark_rto("AWB-DOES-NOT-EXIST", "Customer never ordered")
    assert res["ok"] is False
    assert res["status"] == "failed"
    assert res["http_status"] == 404
    assert "NOT_FOUND" in res["detail"]
