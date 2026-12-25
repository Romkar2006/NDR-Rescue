from datetime import timedelta

from app.policy.rules import ist_today
from app.tms.client import TmsClient
from app.tms.fake import FakeTms, FakeTmsServer
from app.tms.ratelimit import RateLimiter


def _date() -> str:
    day = ist_today() + timedelta(days=1)
    if day.weekday() == 6:
        day += timedelta(days=1)
    return day.isoformat()


def test_real_client_over_real_http_against_fake_server():
    fake = FakeTms()
    with FakeTmsServer(fake) as srv:
        client = TmsClient(
            api_key="real-http-key",
            base_url=srv.base_url,
            rate_limiter=RateLimiter(1000),
            sleep_fn=lambda s: None,
        )
        try:
            page = client.list_ndr(status="open", page=1, per_page=2)
            assert len(page.items) == 2
            assert page.next_page == 2
            awb = page.items[0]["awb"]

            ship = client.get_shipment(awb)
            assert ship["awb"] == awb
            assert ship["status"] == "NDR"
            assert ship["opted_out"] is False

            pin = client.check_pincode("400013")
            assert pin["serviceable"] is True
            bad = client.check_pincode("000000")
            assert bad["serviceable"] is False

            date = _date()
            res = client.schedule_reattempt(awb, date, "morning")
            assert res["ok"] is True
            assert res["status"] == "confirmed"
            assert res["readback"]["next_attempt"] == {"date": date, "slot": "morning"}

            res2 = client.opt_out(awb)
            assert res2["ok"] is True
            assert fake.shipment_state(awb)["opted_out"] is True
            assert fake.requests[0]["headers"]["authorization"] == "Bearer real-http-key"
        finally:
            client.close()
