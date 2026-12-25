import uuid
from datetime import timedelta

from app.models import Conversation
from app.policy.rules import ist_today


def valid_date() -> str:
    day = ist_today() + timedelta(days=1)
    if day.weekday() == 6:
        day += timedelta(days=1)
    return day.isoformat()


def make_conv(session, awb="DLVSAMPLE100000", **kw):
    conv = Conversation(
        id=f"conv_{uuid.uuid4().hex}",
        awb=awb,
        tms_api_key="test-key",
        brand="Wakefit",
        reason_code="CUSTOMER_NOT_REACHABLE",
        city="Mumbai",
        customer_name="Test User",
        phone="9000000001",
        state="in_progress",
        **kw,
    )
    session.add(conv)
    session.commit()
    return conv
