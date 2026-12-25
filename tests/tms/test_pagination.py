from app.tms.client import TmsClient
from app.tms.fake import FakeTms
from app.tms.ratelimit import RateLimiter


def _client(fake):
    return TmsClient(
        api_key="k",
        transport=fake.transport(),
        rate_limiter=RateLimiter(1000),
        sleep_fn=lambda s: None,
    )


def test_collects_all_pages_and_stops_at_next_page_none():
    fake = FakeTms()
    fake.ndr_items = fake.ndr_items[:120]
    client = _client(fake)
    page = client.list_ndr(status="open", page=1, per_page=50)
    seen = list(page.items)
    pages = 1
    while page.next_page is not None:
        page = client.list_ndr(status="open", page=page.next_page, per_page=50)
        seen.extend(page.items)
        pages += 1
    assert pages == 3
    assert len(seen) == 120
    assert len({item["awb"] for item in seen}) == 120
    assert page.next_page is None
    assert page.page == 3


def test_per_page_is_capped_at_50():
    fake = FakeTms()
    client = _client(fake)
    page = client.list_ndr(per_page=500)
    assert len(page.items) == 50
    assert fake.requests[-1]["query"]["per_page"] == "50"


def test_single_awb_lookup():
    fake = FakeTms()
    awb = fake.ndr_items[5]["awb"]
    client = _client(fake)
    page = client.list_ndr(awb=awb, page=1, per_page=1)
    assert len(page.items) == 1
    assert page.items[0]["awb"] == awb
