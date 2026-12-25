import logging

from app.tms.client import TmsClient
from app.tms.fake import FakeTms
from app.tms.ratelimit import RateLimiter


def test_429_with_retry_after_waits_and_retries(caplog):
    fake = FakeTms()
    fake.rate_limit_next(1, retry_after=1)
    sleeps = []
    limiter = RateLimiter(1000)
    client = TmsClient(
        api_key="k",
        transport=fake.transport(),
        rate_limiter=limiter,
        sleep_fn=sleeps.append,
    )
    with caplog.at_level(logging.INFO, logger="app.tms.client"):
        page = client.list_ndr(per_page=2)
    assert len(page.items) == 2
    assert len(fake.requests) == 2
    assert any(1.0 <= s <= 1.1 for s in sleeps)
    assert "outcome=rate_limited" in caplog.text
    assert "attempt=2 status=200" in caplog.text
