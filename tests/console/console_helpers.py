import os
import uuid
from contextlib import contextmanager

from app.config import get_settings
from app.models import Conversation


@contextmanager
def console_password(password: str):
    old = os.environ.get("CONSOLE_PASSWORD")
    os.environ["CONSOLE_PASSWORD"] = password
    get_settings.cache_clear()
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("CONSOLE_PASSWORD", None)
        else:
            os.environ["CONSOLE_PASSWORD"] = old
        get_settings.cache_clear()


def make_conv(session, **kw) -> Conversation:
    idx = uuid.uuid4().hex[:10]
    data = {
        "id": f"conv_{idx}",
        "awb": f"AWB{idx}",
        "tms_api_key": "super-secret-tms-key",
        "brand": "Wakefit",
        "reason_code": "CUSTOMER_NOT_REACHABLE",
        "customer_name": "Asha Rao",
        "phone": "9000000001",
        "city": "Pune",
        "language": "en",
        "state": "in_progress",
    }
    data.update(kw)
    conv = Conversation(**data)
    session.add(conv)
    session.commit()
    return conv
