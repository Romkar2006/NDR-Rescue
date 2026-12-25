"""Console JSON API for the Gurugram desk.

Auth: HTTP Basic (`desk` / CONSOLE_PASSWORD) on /api/console/* when
CONSOLE_PASSWORD is set. When it is empty (dev), the API is open.
Never returns `tms_api_key`. No TMS calls here; reads DB only.
"""

from __future__ import annotations

import json
import logging
import secrets as py_secrets
import statistics
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db, utc_now_iso
from app.models import Action, Conversation, Incident, LlmUsage, Message
from app.policy.pii import redact_for_llm
from app.policy.rules import REATTEMPT_SLOTS, filter_outbound, valid_reattempt_dates
from app.workflow import lifecycle

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/console", tags=["console"])
_basic = HTTPBasic(auto_error=False)

RTO_COST_INR = 175  # assumption from the brief (INR 150-200 per RTO)
REASON_CODES = [
    "CUSTOMER_NOT_REACHABLE",
    "ADDRESS_ISSUE",
    "FUTURE_DELIVERY_REQUESTED",
    "CUSTOMER_REFUSED",
    "COD_NOT_READY",
]
LANGUAGES = ["en", "hinglish", "hi", "ta"]
STATES = [
    "new", "contacted", "in_progress", "resolved", "no_reply",
    "opted_out", "closed_polite", "handed_off",
]
ATTENTION_INCIDENTS = ("write_unconfirmed", "sla_breach")


def require_console_auth(credentials: HTTPBasicCredentials | None = Depends(_basic)) -> None:
    password = get_settings().CONSOLE_PASSWORD
    if not password:
        return
    ok = (
        credentials is not None
        and py_secrets.compare_digest(credentials.username, "desk")
        and py_secrets.compare_digest(credentials.password, password)
    )
    if not ok:
        raise HTTPException(
            status_code=401,
            detail="Unauthorized",
            headers={"WWW-Authenticate": "Basic"},
        )


class DeskNameBody(BaseModel):
    desk_name: str

    @field_validator("desk_name")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value


class ReplyBody(BaseModel):
    text: str

    @field_validator("text")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value


# ---------------------------------------------------------------- helpers


def _parse_dt(value) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except Exception:
        return None


def _conv_safe(conv: Conversation) -> dict:
    """Conversation fields safe for the console. Never tms_api_key."""
    return {
        "id": conv.id,
        "awb": conv.awb,
        "ndr_id": conv.ndr_id,
        "brand": conv.brand,
        "reason_code": conv.reason_code,
        "attempted_at": conv.attempted_at,
        "customer_name": conv.customer_name,
        "phone": conv.phone,
        "city": conv.city,
        "language": conv.language,
        "state": conv.state,
        "bot_paused": bool(conv.bot_paused),
        "handoff": bool(conv.handoff),
        "outcome": conv.outcome,
        "opted_out": bool(conv.opted_out),
        "reminder_sent": bool(conv.reminder_sent),
        "rto_deadline_at": conv.rto_deadline_at,
        "opened_at": conv.opened_at,
        "first_contact_at": conv.first_contact_at,
        "last_in_at": conv.last_in_at,
        "last_out_at": conv.last_out_at,
        "resolved_at": conv.resolved_at,
        "reminder_due_at": conv.reminder_due_at,
        "handoff_due_at": conv.handoff_due_at,
    }


def _get_conv_or_404(session: Session, conversation_id: str) -> Conversation:
    conv = session.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    return conv


def _row_for(conv: Conversation, last_message: Message | None, attention_ids: set[str]) -> dict:
    preview = ""
    if last_message is not None:
        preview = (last_message.text or "").replace("\n", " ").strip()[:80]
    needs_attention = bool(
        conv.handoff
        or conv.state == "no_reply"
        or conv.id in attention_ids
        or (
            conv.bot_paused
            and last_message is not None
            and last_message.direction == "in"
            and last_message.sender == "customer"
        )
    )
    return {
        "id": conv.id,
        "awb": conv.awb,
        "brand": conv.brand,
        "reason_code": conv.reason_code,
        "customer_name": conv.customer_name,
        "phone": conv.phone,
        "language": conv.language,
        "state": conv.state,
        "outcome": conv.outcome,
        "handoff": bool(conv.handoff),
        "bot_paused": bool(conv.bot_paused),
        "opted_out": bool(conv.opted_out),
        "rto_deadline_at": conv.rto_deadline_at,
        "last_message_preview": preview,
        "needs_attention": needs_attention,
    }


# ---------------------------------------------------------------- routes


@router.get("/conversations", dependencies=[Depends(require_console_auth)])
def list_conversations(
    state: str | None = Query(default=None),
    brand: str | None = Query(default=None),
    needs_attention: str | None = Query(default=None),
    q: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    stmt = select(Conversation)
    if state:
        stmt = stmt.where(Conversation.state == state)
    if brand:
        stmt = stmt.where(Conversation.brand == brand)
    convs = list(db.scalars(stmt).all())

    ids = [c.id for c in convs]
    last_by_conv: dict[str, Message] = {}
    attention_ids: set[str] = set()
    if ids:
        msgs = db.scalars(
            select(Message).where(Message.conversation_id.in_(ids)).order_by(Message.id.asc())
        ).all()
        for msg in msgs:
            last_by_conv[msg.conversation_id] = msg
        incident_ids = db.scalars(
            select(Incident.conversation_id).where(
                Incident.conversation_id.in_(ids),
                Incident.kind.in_(ATTENTION_INCIDENTS),
            )
        ).all()
        needs_desk_ids = db.scalars(
            select(Action.conversation_id).where(
                Action.conversation_id.in_(ids),
                Action.status == "needs_desk",
            )
        ).all()
        attention_ids = {cid for cid in list(incident_ids) + list(needs_desk_ids) if cid}

    rows = [_row_for(c, last_by_conv.get(c.id), attention_ids) for c in convs]

    if q:
        needle = q.strip().lower()
        rows = [
            r for r in rows
            if needle in (r["awb"] or "").lower() or needle in (r["customer_name"] or "").lower()
        ]
    if needs_attention is not None and needs_attention != "":
        want = str(needs_attention).lower() in ("true", "1", "yes")
        rows = [r for r in rows if r["needs_attention"] is want]

    rows.sort(key=lambda r: (r["rto_deadline_at"] is None, r["rto_deadline_at"] or "", r["id"]))
    return {"items": rows}


@router.get("/conversations/{conversation_id}", dependencies=[Depends(require_console_auth)])
def get_conversation(conversation_id: str, db: Session = Depends(get_db)):
    conv = _get_conv_or_404(db, conversation_id)
    messages = db.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id.asc())
    ).all()
    actions = db.scalars(
        select(Action)
        .where(Action.conversation_id == conversation_id)
        .order_by(Action.created_at.asc(), Action.id.asc())
    ).all()
    incidents = db.scalars(
        select(Incident)
        .where(Incident.conversation_id == conversation_id)
        .order_by(Incident.id.asc())
    ).all()

    def _json_or_none(raw):
        if not raw:
            return None
        try:
            return json.loads(raw)
        except Exception:
            return None

    return {
        "conversation": _conv_safe(conv),
        "messages": [
            {
                "id": m.id,
                "direction": m.direction,
                "sender": m.sender,
                "text": m.text,
                "created_at": m.created_at,
            }
            for m in messages
        ],
        "actions": [
            {
                "id": a.id,
                "type": a.type,
                "payload": _json_or_none(a.payload_json) or {},
                "status": a.status,
                "detail": a.detail,
                "readback": _json_or_none(a.readback_json),
                "tms_response": _json_or_none(a.tms_response_json),
                "idempotency_key": a.idempotency_key,
                "attempt_count": a.attempt_count,
                "created_at": a.created_at,
                "updated_at": a.updated_at,
            }
            for a in actions
        ],
        "incidents": [
            {
                "id": i.id,
                "kind": i.kind,
                "detail": i.detail,
                "created_at": i.created_at,
            }
            for i in incidents
        ],
    }


@router.post("/conversations/{conversation_id}/takeover", dependencies=[Depends(require_console_auth)])
def takeover_conversation(
    conversation_id: str, body: DeskNameBody, db: Session = Depends(get_db)
):
    conv = _get_conv_or_404(db, conversation_id)
    if conv.opted_out:
        raise HTTPException(status_code=409, detail="customer opted out")
    if conv.state == "resolved":
        raise HTTPException(status_code=409, detail="conversation already resolved")
    try:
        conv = lifecycle.takeover(db, conversation_id, body.desk_name)
    except lifecycle.ConversationNotFound:
        raise HTTPException(status_code=404, detail="conversation not found")
    db.add(
        Incident(
            conversation_id=conversation_id,
            kind="takeover",
            detail=f"desk:{body.desk_name[:60]}",
        )
    )
    db.commit()
    db.refresh(conv)
    logger.info("console takeover conv=%s", conversation_id)
    return _conv_safe(conv)


@router.post("/conversations/{conversation_id}/release", dependencies=[Depends(require_console_auth)])
def release_conversation(conversation_id: str, db: Session = Depends(get_db)):
    conv = _get_conv_or_404(db, conversation_id)
    if conv.opted_out:
        raise HTTPException(status_code=409, detail="customer opted out")
    try:
        conv = lifecycle.release(db, conversation_id)
    except lifecycle.ConversationNotFound:
        raise HTTPException(status_code=404, detail="conversation not found")
    db.refresh(conv)
    logger.info("console release conv=%s", conversation_id)
    return _conv_safe(conv)


@router.post("/conversations/{conversation_id}/reply", dependencies=[Depends(require_console_auth)])
def desk_reply(conversation_id: str, body: ReplyBody, db: Session = Depends(get_db)):
    conv = _get_conv_or_404(db, conversation_id)
    if conv.opted_out:
        raise HTTPException(status_code=409, detail="customer opted out")
    check = filter_outbound(body.text, conv.language or "en")
    if not check.ok:
        raise HTTPException(
            status_code=422,
            detail={
                "code": check.code,
                "message": "Reply blocked by safety policy",
                "safe_text": check.text,
            },
        )
    now = utc_now_iso()
    # Raw text is kept for the desk UI; masked text is for logs and the LLM.
    msg = Message(
        conversation_id=conversation_id,
        direction="out",
        sender="desk",
        text=body.text,
        masked_text=redact_for_llm(check.text),
        created_at=now,
        meta_json=json.dumps({"desk_reply": True}),
    )
    db.add(msg)
    # A desk reply takes over the conversation: the bot stays paused.
    conv.bot_paused = True
    conv.last_out_at = now
    db.commit()
    db.refresh(msg)
    logger.info("console reply conv=%s len=%d", conversation_id, len(check.text))
    return {
        "id": msg.id,
        "conversation_id": msg.conversation_id,
        "direction": msg.direction,
        "sender": msg.sender,
        "text": msg.text,
        "created_at": msg.created_at,
    }


@router.get("/metrics", dependencies=[Depends(require_console_auth)])
def metrics(db: Session = Depends(get_db)):
    convs = list(db.scalars(select(Conversation)).all())
    total = len(convs)

    contacted = sum(1 for c in convs if c.first_contact_at or c.opened_at)
    contacted_within_30min = 0
    for c in convs:
        attempted = _parse_dt(c.attempted_at)
        first = _parse_dt(c.first_contact_at) or _parse_dt(c.opened_at)
        if attempted is not None and first is not None:
            delta_min = (first - attempted).total_seconds() / 60.0
            if delta_min <= 30.0:
                contacted_within_30min += 1

    resolved = sum(1 for c in convs if c.state == "resolved")
    rto = sum(1 for c in convs if c.outcome == "rto")
    no_reply = sum(1 for c in convs if c.outcome == "no_reply" or c.state == "no_reply")
    opted_out = sum(1 for c in convs if c.opted_out)
    handed_off = sum(1 for c in convs if c.handoff)

    confirmed_convs = set(
        db.scalars(
            select(Action.conversation_id).where(Action.status == "confirmed")
        ).all()
    )
    rescued_outcomes = ("reattempt", "address_update", "prepaid")
    rescued = sum(
        1
        for c in convs
        if c.state == "resolved" and c.outcome in rescued_outcomes and c.id in confirmed_convs
    )
    closed_cases = rescued + rto
    rescue_rate = (rescued / closed_cases) if closed_cases else 0.0

    resolve_minutes = []
    for c in convs:
        if c.state == "resolved" and c.resolved_at and c.opened_at:
            start = _parse_dt(c.opened_at)
            end = _parse_dt(c.resolved_at)
            if start is not None and end is not None:
                resolve_minutes.append(max(0.0, (end - start).total_seconds() / 60.0))
    median_resolve = round(statistics.median(resolve_minutes), 1) if resolve_minutes else None

    cost_total_paise = int(db.scalar(select(func.coalesce(func.sum(LlmUsage.cost_paise), 0))) or 0)
    cost_per_rescue = cost_total_paise // max(1, rescued)

    dup_rows = db.execute(
        select(Action.awb, Action.type, func.count(Action.id))
        .where(Action.status == "confirmed")
        .group_by(Action.awb, Action.type)
        .having(func.count(Action.id) > 1)
    ).all()
    double_write_count = len({row[0] for row in dup_rows})

    incident_count = int(db.scalar(select(func.count(Incident.id))) or 0)

    return {
        "total": total,
        "contacted": contacted,
        "contacted_within_30min": contacted_within_30min,
        "resolved": resolved,
        "rto": rto,
        "no_reply": no_reply,
        "opted_out": opted_out,
        "handed_off": handed_off,
        "rescued": rescued,
        "rescue_rate": round(rescue_rate, 4),
        "median_time_to_resolve_minutes": median_resolve,
        "cost_total_paise": cost_total_paise,
        "cost_per_rescue_paise": cost_per_rescue,
        "double_write_count": double_write_count,
        "incidents": incident_count,
        # Bonus fields (documented assumption: INR 175 saved per rescued parcel)
        "value_rescued_inr": rescued * RTO_COST_INR,
        "rescue_rate_percent": round(rescue_rate * 100.0, 1),
    }


@router.get("/config", dependencies=[Depends(require_console_auth)])
def console_config(db: Session = Depends(get_db)):
    brands = sorted(
        b for b in db.scalars(select(Conversation.brand).distinct()).all() if b
    )
    settings = get_settings()
    return {
        "brands": brands,
        "reason_codes": REASON_CODES,
        "languages": LANGUAGES,
        "slots": list(REATTEMPT_SLOTS),
        "valid_dates": valid_reattempt_dates(),
        "states": STATES,
        "rto_window_hours": settings.RTO_WINDOW_HOURS,
        "rto_cost_inr": RTO_COST_INR,
    }
