"""TMS webhook receiver: an early hint only, never the only path.

The TMS drops events. This route accepts any event shape, extracts AWBs, and
tries to start the conversation now. On any failure the AWB goes to the
poller queue. It always returns 200 fast so the TMS does not retry forever.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.db import get_db
from app.workflow import poller

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])


@router.post("/tms")
async def tms_webhook(request: Request, db: Session = Depends(get_db)):
    try:
        body = await request.json()
    except Exception:
        body = {}
    awbs = poller.extract_awbs(body)[: poller.MAX_HINT_BATCH]
    results: dict[str, str] = {}
    for awb in awbs:
        try:
            outcome = poller.handle_hint(db, awb)
        except Exception:
            db.rollback()
            poller.enqueue_awb(awb)
            outcome = "queued"
        results[outcome] = results.get(outcome, 0) + 1
    if awbs:
        logger.info("webhook received=%d outcomes=%s", len(awbs), results)
    return {"ok": True, "received": len(awbs), "outcomes": results}
