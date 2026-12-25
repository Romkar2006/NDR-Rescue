import logging

from app.tms.client import TmsClient
from app.tms.fake import FakeTms
from app.tms.ratelimit import RateLimiter


def _client(fake, key="secret-key-123"):
    return TmsClient(
        api_key=key,
        transport=fake.transport(),
        rate_limiter=RateLimiter(1000),
        sleep_fn=lambda s: None,
    )


def test_every_request_has_bearer_and_key_not_in_logs(caplog):
    fake = FakeTms()
    client = _client(fake)
    with caplog.at_level(logging.INFO, logger="app.tms.client"):
        page = client.list_ndr(per_page=2)
        client.get_shipment(page.items[0]["awb"])
        client.check_pincode("400013")
        client.register_webhook("https://example.test/hook")
    assert len(fake.requests) == 4
    for req in fake.requests:
        assert req["headers"]["authorization"] == "Bearer secret-key-123"
        assert req["headers"]["accept"] == "application/json"
    assert "secret-key-123" not in caplog.text
    assert "tms GET /v1/ndr attempt=1 status=200" in caplog.text
