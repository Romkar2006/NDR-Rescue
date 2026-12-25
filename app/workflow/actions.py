"""Action executor: one logical TMS write, safe and idempotent.

Four layers against double-booking:
1. Per-AWB process lock.
2. DB check for an already confirmed action of the same type.
3. Reuse of the row and idempotency key for pending/failed rows.
4. Idempotency-Key header on every HTTP attempt + read-back confirm.
"""

from __future__ import annotations

import json
import logging
import threading
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import utc_now_iso
from app.models import Action, Conversation, Incident
from app.policy.pii import redact_for_log, safe_json_snippet
from app.tms.errors import TmsError

logger = logging.getLogger(__name__)

_awb_locks_guard = threading.Lock()
_awb_locks: dict[str, threading.Lock] = {}


def awb_lock(awb: str) -> threading.Lock:
    with _awb_locks_guard:
        lock = _awb_locks.get(awb)
        if lock is None:
            lock = threading.Lock()
            _awb_locks[awb] = lock
        return lock


def _outcome(ok, confirmed, detail="", action_id="", readback=None) -> dict:
    return {
        "ok": bool(ok),
        "confirmed": bool(confirmed),
        "detail": detail,
        "action_id": action_id,
        "readback": readback,
    }


def _canonical(payload: dict) -> str:
    return json.dumps(payload or {}, sort_keys=True, ensure_ascii=False)


def _confirmed_result(existing: Action, detail: str = "duplicate_existing") -> dict:
    try:
        readback = json.loads(existing.readback_json) if existing.readback_json else None
    except Exception:
        readback = None
    return _outcome(True, True, detail, existing.id, readback)


def _add_incident(session: Session, conversation_id: str | None, kind: str, detail: str):
    try:
        session.add(
            Incident(
                conversation_id=conversation_id,
                kind=kind,
                detail=redact_for_log(detail)[:500],
            )
        )
    except Exception:
        pass


def execute_action(session: Session, tms, conversation: Conversation, action: dict) -> dict:
    """Run one TMS write. Never raises. Returns an ActionOutcome dict."""
    action_type = str((action or {}).get("type") or "")
    payload = (action or {}).get("payload") or {}
    if not isinstance(payload, dict):
        payload = {}
    awb = getattr(conversation, "awb", "")
    conv_id = getattr(conversation, "id", "")

    try:
        with awb_lock(awb):
            # Refresh rows under the lock: another thread may have finished.
            try:
                session.expire_all()
            except Exception:
                pass
            conv = session.get(Conversation, conv_id) or conversation

            # Layer 2: already confirmed action of the same type for this AWB.
            existing = session.scalars(
                select(Action)
                .where(
                    Action.awb == awb,
                    Action.type == action_type,
                    Action.status == "confirmed",
                )
                .order_by(Action.created_at.asc())
            ).first()
            if existing is not None:
                logger.info(
                    "executor duplicate type=%s awb=%s action=%s",
                    action_type,
                    awb,
                    existing.id,
                )
                return _confirmed_result(existing)

            # Layer 3: reuse a pending/failed row with the same payload.
            payload_json = _canonical(payload)
            row = session.scalars(
                select(Action)
                .where(
                    Action.conversation_id == conv_id,
                    Action.type == action_type,
                    Action.payload_json == payload_json,
                    Action.status.in_(("pending", "failed")),
                )
                .order_by(Action.created_at.asc())
            ).first()
            if row is None:
                row = Action(
                    id=f"act_{uuid.uuid4().hex}",
                    conversation_id=conv_id,
                    awb=awb,
                    type=action_type,
                    payload_json=payload_json,
                    idempotency_key=f"{awb}:{action_type}:{uuid.uuid4().hex}",
                    status="pending",
                    attempt_count=0,
                )
                session.add(row)
                session.flush()

            # Address write needs a serviceable pincode first. No write on fail.
            if action_type == "address_update":
                pincode = str(payload.get("pincode") or "")
                try:
                    pin = tms.check_pincode(pincode)
                except TmsError as exc:
                    row.status = "failed"
                    row.detail = redact_for_log(f"pincode_check_failed:{type(exc).__name__}")
                    session.commit()
                    return _outcome(False, False, "pincode_check_failed", row.id)
                if not bool(pin.get("serviceable")):
                    row.status = "failed"
                    row.detail = "pincode_not_serviceable"
                    session.commit()
                    return _outcome(False, False, "pincode_not_serviceable", row.id)

            # Layer 4: client write with the stored idempotency key.
            if action_type == "reattempt":
                result = tms.schedule_reattempt(
                    awb,
                    payload.get("date"),
                    payload.get("slot"),
                    payload.get("note", "") or "",
                    idempotency_key=row.idempotency_key,
                )
            elif action_type == "address_update":
                result = tms.update_address(
                    awb,
                    payload.get("line1"),
                    payload.get("landmark"),
                    payload.get("city"),
                    payload.get("pincode"),
                    idempotency_key=row.idempotency_key,
                )
            elif action_type == "prepaid":
                result = tms.change_payment_mode(
                    awb,
                    payload.get("mode", "prepaid"),
                    idempotency_key=row.idempotency_key,
                )
            elif action_type == "rto":
                result = tms.mark_rto(
                    awb,
                    payload.get("reason", ""),
                    idempotency_key=row.idempotency_key,
                )
            elif action_type == "opt_out":
                result = tms.opt_out(awb, idempotency_key=row.idempotency_key)
            else:
                row.status = "failed"
                row.detail = "unknown_action"
                session.commit()
                return _outcome(False, False, "unknown_action", row.id)

            status = (result or {}).get("status")
            try:
                attempts = int((result or {}).get("attempts") or 1)
            except (TypeError, ValueError):
                attempts = 1
            row.attempt_count = int(row.attempt_count or 0) + max(0, attempts)

            safe_response = safe_json_snippet((result or {}).get("response") or {})
            safe_readback = safe_json_snippet((result or {}).get("readback") or {})
            row.tms_response_json = json.dumps(safe_response, ensure_ascii=False)
            row.readback_json = json.dumps(safe_readback, ensure_ascii=False)
            row.detail = redact_for_log(str((result or {}).get("detail") or ""))[:500]

            if status == "confirmed":
                row.status = "confirmed"
                conv.state = "opted_out" if action_type == "opt_out" else "resolved"
                conv.outcome = action_type
                if action_type == "opt_out":
                    conv.opted_out = True
                conv.resolved_at = utc_now_iso()
                session.commit()
                logger.info(
                    "executor confirmed type=%s awb=%s action=%s",
                    action_type,
                    awb,
                    row.id,
                )
                return _outcome(True, True, "confirmed", row.id, safe_readback or None)

            if status == "needs_check":
                row.status = "needs_desk"
                _add_incident(session, conv_id, "write_unconfirmed", f"{action_type}:{row.detail}")
                session.commit()
                logger.warning(
                    "executor needs_check type=%s awb=%s action=%s",
                    action_type,
                    awb,
                    row.id,
                )
                return _outcome(False, False, "needs_check", row.id, None)

            # failed
            row.status = "failed"
            session.commit()
            logger.info(
                "executor failed type=%s awb=%s action=%s detail=%s",
                action_type,
                awb,
                row.id,
                row.detail,
            )
            return _outcome(False, False, row.detail or "failed", row.id, None)

    except Exception:
        logger.exception("executor error type=%s awb=%s", action_type, awb)
        try:
            session.rollback()
        except Exception:
            pass
        return _outcome(False, False, "executor_error", "", None)
