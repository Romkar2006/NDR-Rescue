import pytest

from app.tms.client import TmsClient
from app.tms.errors import TmsServerError
from app.tms.fake import FakeTms
from app.tms.ratelimit import RateLimiter


def _client(fake, sleeps):
    return TmsClient(
        api_key="k",
        transport=fake.transport(),
        rate_limiter=RateLimiter(1000),
        sleep_fn=sleeps.append,
    )


def test_500_500_200_succeeds_with_three_attempts():
    fake = FakeTms()
    fake.fail_next(2, 500)
    sleeps = []
    client = _client(fake, sleeps)
    page = client.list_ndr(per_page=2)
    assert len(page.items) == 2
    assert len(fake.requests) == 3
    # Backoff sleeps 0.5, then 1.0 (plus jitter).
    assert len(sleeps) == 2
    assert 0.5 <= sleeps[0] <= 0.8
    assert 1.0 <= sleeps[1] <= 1.3


def test_three_failures_then_success_on_fourth_attempt():
    fake = FakeTms()
    fake.fail_next(3, 503)
    client = _client(fake, [])
    page = client.list_ndr(per_page=2)
    assert page.items
    assert len(fake.requests) == 4


def test_all_retries_fail_raises_server_error():
    fake = FakeTms()
    fake.fail_next(10, 500)
    client = _client(fake, [])
    with pytest.raises(TmsServerError):
        client.list_ndr(per_page=2)
    assert len(fake.requests) == 4  # 1 initial + 3 retries
