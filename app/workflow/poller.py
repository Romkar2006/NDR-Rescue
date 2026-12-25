"""NDR poller and webhook hint handler.

Webhooks drop events, so the poll loop reads the NDR feed too:
- page 1 every POLL_INTERVAL_SECONDS,
- a full scan every FULL_SCAN_SECONDS (10 minutes).
Webhook events are hints: the handler tries to create the conversation right
away and falls back to the poller queue on any error.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import deque

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.models import Conversation, NdrSeen
from app.policy.pii import safe_json_snippet
from app.tms.client import TmsClient
from app.tms.errors import TmsNotFound

logger = logging.getLogger(__name__)

FULL_SCAN_SECONDS = 600.0
MAX_HINT_BATCH = 20

_state_lock = threading.Lock()
_hint_queue: deque[str] = deque()
_hint_set: set[str] = set()
_full_scan_last = 0.0


def enqueue_awb(awb: str) -> None:
    if not awb:
        return
    with _state_lock:
        if awb not in _hint_set:
            _hint_set.add(awb)
            _hint_queue.append(awb)


def drain_hints() -> list[str]:
    with _state_lock:
        items = list(_hint_queue)
        _hint_queue.clear()
        _hint_set.clear()
        return items


def clear_hints() -> None:
    with _state_lock:
        _hint_queue.clear()
        _hint_set.clear()


def reset_state() -> None:
    """Test helper: clear the queue and the full-scan timer."""
    global _full_scan_last
    clear_hints()
    with _state_lock:
        _full_scan_last = 0.0


def extract_awbs(payload) -> list[str]:
    """Collect AWB strings from any webhook shape. Order kept, duplicates removed."""
    found: list[str] = []

    def _walk(item):
        if isinstance(item, dict):
            for key, value in item.items():
                if str(key).lower() == "awb" and isinstance(value, (str, int)):
                    awb = str(value).strip()
                    if awb and awb not in found:
                        found.append(awb)
                else:
                    _walk(value)
        elif isinstance(item, (list, tuple)):
            for value in item:
                _walk(value)

    _walk(payload)
    return found


def _seen_payload(item: dict) -> str:
    """Small safe copy of the NDR item for ndr_seen. No name, phone, address."""
    safe = safe_json_snippet(item)
    data = {
        "awb": item.get("awb"),
        "ndr_id": item.get("ndr_id"),
        "brand": item.get("brand"),
        "reason_code": item.get("reason_code"),
        "attempted_at": item.get("attempted_at"),
        "city": (item.get("address") or {}).get("city"),
        "status": safe.get("status"),
    }
    return json.dumps(data, ensure_ascii=False)


def _conversation_for(session: Session, awb: str) -> Conversation | None:
    return session.scalars(
        select(Conversation).where(Conversation.awb == awb)
    ).first()


def _ensure_seen(session: Session, item: dict) -> NdrSeen | None:
    ndr_id = item.get("ndr_id") or item.get("awb")
    if not ndr_id:
        return None
    seen = session.get(NdrSeen, ndr_id)
    if seen is None:
        seen = NdrSeen(
            ndr_id=str(ndr_id),
            awb=str(item.get("awb") or ""),
            brand=str(item.get("brand") or ""),
            reason_code=str(item.get("reason_code") or ""),
            attempted_at=item.get("attempted_at"),
            payload_json=_seen_payload(item),
        )
        session.add(seen)
    return seen


def _process_item(session: Session, tms, item: dict, create_fn, deliver_fn) -> str:
    """Return 'created', 'existing', or 'error'."""
    awb = str(item.get("awb") or "").strip()
    if not awb:
        return "existing"
    try:
        seen = _ensure_seen(session, item)
        session.commit()
    except Exception:
        session.rollback()
        logger.exception("poller seen insert failed awb=%s", awb)
        return "error"

    existing = _conversation_for(session, awb)
    if existing is not None:
        try:
            if seen is not None and seen.conversation_id is None:
                seen.conversation_id = existing.id
                session.commit()
        except Exception:
            session.rollback()
        return "existing"

    try:
        conv = create_fn(
            session,
            awb=awb,
            tms_api_key=getattr(tms, "api_key", ""),
            tms=tms,
        )
        session.commit()
        deliver_fn(session, tms, conv)
        session.commit()
        try:
            if seen is not None:
                seen.conversation_id = conv.id
                session.commit()
        except Exception:
            session.rollback()
        return "created"
    except Exception:
        session.rollback()
        logger.exception("poller create failed awb=%s", awb)
        return "error"


def _default_lifecycle():
    from app.workflow import lifecycle

    return lifecycle.create_conversation, lifecycle.deliver_opening


def poll_once(
    session: Session,
    tms,
    *,
    create_fn=None,
    deliver_fn=None,
    full_scan: bool | None = None,
    now: float | None = None,
) -> dict:
    """Run one poll cycle. Returns counts. Never raises for one bad AWB."""
    global _full_scan_last
    default_create, default_deliver = _default_lifecycle()
    create_fn = create_fn or default_create
    deliver_fn = deliver_fn or default_deliver
    report = {"pages": 0, "seen": 0, "created": 0, "existing": 0, "hints": 0, "errors": 0}
    if not getattr(tms, "api_key", ""):
        return report

    clock = time.monotonic() if now is None else now
    with _state_lock:
        if full_scan is None:
            full_scan = (clock - _full_scan_last) >= FULL_SCAN_SECONDS or _full_scan_last == 0.0
        if full_scan:
            _full_scan_last = clock

    # First: webhook hints (fast path).
    hints = drain_hints()
    for awb in hints[:MAX_HINT_BATCH]:
        try:
            item = None
            page = tms.list_ndr(awb=awb, page=1, per_page=1)
            if page.items:
                item = page.items[0]
            else:
                ship = tms.get_shipment(awb)
                item = {
                    "awb": awb,
                    "ndr_id": awb,
                    "brand": ship.get("brand", ""),
                    "reason_code": "",
                    "attempted_at": None,
                    "address": ship.get("address") or {},
                }
            outcome = _process_item(session, tms, item, create_fn, deliver_fn)
            report["hints"] += 1
            report[outcome] = report.get(outcome, 0) + 1
        except TmsNotFound:
            continue
        except Exception:
            session.rollback()
            enqueue_awb(awb)
            report["errors"] += 1
            logger.exception("poller hint failed awb=%s", awb)
    for awb in hints[MAX_HINT_BATCH:]:
        enqueue_awb(awb)

    # Then: the NDR feed.
    try:
        page_no = 1
        while True:
            page = tms.list_ndr(status="open", page=page_no, per_page=50)
            report["pages"] += 1
            for item in page.items:
                report["seen"] += 1
                outcome = _process_item(session, tms, item, create_fn, deliver_fn)
                report[outcome] = report.get(outcome, 0) + 1
                if outcome == "error":
                    report["errors"] += 1
            next_page = page.next_page
            if not full_scan or next_page is None:
                break
            page_no = int(next_page)
    except Exception:
        session.rollback()
        report["errors"] += 1
        logger.exception("poller feed failed")

    return report


def handle_hint(
    session: Session,
    awb: str,
    *,
    tms=None,
    create_fn=None,
    deliver_fn=None,
) -> str:
    """Process one webhook AWB. Returns 'created', 'duplicate', 'not_found', 'queued'."""
    awb = str(awb or "").strip()
    if not awb:
        return "duplicate"
    try:
        existing = _conversation_for(session, awb)
        if existing is not None:
            return "duplicate"
        if tms is None:
            tms = TmsClient(api_key=get_settings().TMS_API_KEY)
        default_create, default_deliver = _default_lifecycle()
        create_fn = create_fn or default_create
        deliver_fn = deliver_fn or default_deliver
        try:
            conv = create_fn(
                session,
                awb=awb,
                tms_api_key=getattr(tms, "api_key", ""),
                tms=tms,
            )
            session.commit()
            deliver_fn(session, tms, conv)
            session.commit()
            return "created"
        except TmsNotFound:
            session.rollback()
            return "not_found"
    except Exception:
        try:
            session.rollback()
        except Exception:
            pass
        enqueue_awb(awb)
        logger.exception("webhook hint failed awb=%s", awb)
        return "queued"


def run_poll_loop(stop_event: threading.Event) -> None:
    """Background poll thread. Started by the Lead lifespan in S2."""
    interval = get_settings().POLL_INTERVAL_SECONDS
    while not stop_event.wait(interval):
        settings = get_settings()
        if not settings.TMS_API_KEY:
            continue
        session = SessionLocal()
        tms = TmsClient(api_key=settings.TMS_API_KEY)
        try:
            poll_once(session, tms)
        except Exception:
            session.rollback()
            logger.exception("poll cycle failed")
        finally:
            session.close()
            tms.close()
