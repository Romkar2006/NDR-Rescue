import pytest

from app.db import SessionLocal, reset_db
from app.tms.client import TmsClient
from app.tms.fake import FakeTms
from app.tms.ratelimit import RateLimiter


@pytest.fixture()
def db():
    reset_db()
    session = SessionLocal()
    yield session
    session.close()
    reset_db()


@pytest.fixture()
def fake():
    return FakeTms()


@pytest.fixture()
def tms(fake):
    client = TmsClient(
        api_key="test-key",
        transport=fake.transport(),
        rate_limiter=RateLimiter(10000),
        sleep_fn=lambda s: None,
    )
    yield client
    client.close()
