"""Conversation lifecycle: the orchestrator seam between TMS, agent, and API.

Owns conversation creation, opening message, one customer turn, the sweep
worker and the per-conversation lock. Talk to TMS and the agent only through
their public functions; no policy rules live here.
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent import replies
from app.agent.llm import make_llm
from app.agent.turn import TurnRunner
from app.config import get_settings
from app.db import SessionLocal, utc_now_iso
from app.models import Action, Conversation, Incident, LlmUsage, Message
from app.policy.pii import redact_for_llm
from app.policy.rules import filter_outbound
from app.workflow.actions import execute_action

logger = logging.getLogger(__name__)

AGENT_LANGS = ("en", "hi", "hinglish", "ta")
OPEN_STATES = ("new", "contacted", "in_progress")
FINAL_STATES = ("resolved", "opted_out", "closed_polite", "handed_off", "no_reply")


class ConversationNotFound(LookupError):
    """Raised when a conversation id is not in the database."""


@dataclass
class SweepReport:
    reminders: int = 0
    handoffs: int = 0
    sla_alerts: int = 0


# One lock per conversation, shared by the eval hook, the demo chat, and the
# worker. Same conversation is never processed in parallel.
_locks_guard = threading.Lock()
_locks: dict[str, threading.Lock] = {}


def conversation_lock(conversation_id: str) -> threading.Lock:
    with _locks_guard:
        lock = _locks.get(conversation_id)
        if lock is None:
            lock = threading.Lock()
            _locks[conversation_id] = lock
        return lock


def _get_conversation(session: Session, conversation_id: str) -> Conversation:
    conv = session.get(Conversation, conversation_id)
    if conv is None:
        raise ConversationNotFound(conversation_id)
    return conv


def _parse_ts(value) -> datetime | None:
    """Parse a stored ISO timestamp into an aware UTC datetime."""
    if not value:
        return None
    text = str(value).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _safe_lang(value) -> str | None:
    return value if value in AGENT_LANGS else None


def _add_incident(session: Session, conversation_id: str, kind: str, detail: str = "") -> None:
    try:
        session.add(
            Incident(
                conversation_id=conversation_id,
                kind=kind,
                detail=detail[:500] if detail else "",
            )
        )
    except Exception:
        logger.exception("could not add incident kind=%s conv=%s", kind, conversation_id)


def _record_usage(session: Session, conversation_id: str, usage: dict | None) -> None:
    if not usage:
        return
    settings = get_settings()
    in_tok = int(usage.get("input_tokens") or 0)
    out_tok = int(usage.get("output_tokens") or 0)
    cost = int(
        round(
            in_tok * settings.LLM_INPUT_COST_PAISE_PER_1K / 1000.0
            + out_tok * settings.LLM_OUTPUT_COST_PAISE_PER_1K / 1000.0
        )
    )
    session.add(
        LlmUsage(
            conversation_id=conversation_id,
            provider=str(usage.get("provider") or ""),
            model=str(usage.get("model") or ""),
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_paise=max(0, cost),
        )
    )


def _mask_message_text(text: str, meta: dict | None) -> str:
    """Safe copy of a message: mask pending address parts before numeric masking.

    Confirmation cards carry the new address so the customer can check it.
    The masked copy (logs, LLM history) must not keep that address. City stays:
    it is a safe key and is not part of the address span.
    """
    working = text if isinstance(text, str) else ""
    pending = meta.get("pending") if isinstance(meta, dict) else None
    if isinstance(pending, dict) and pending.get("type") in ("address", "address_draft"):
        for key in ("line1", "landmark"):
            value = pending.get(key)
            if isinstance(value, str) and value.strip():
                working = working.replace(value, "[ADDRESS]")
        pincode = pending.get("pincode")
        if isinstance(pincode, str) and pincode.strip():
            working = working.replace(pincode, "[PIN]")
    return redact_for_llm(working)


def _message_meta(reply, index: int) -> str | None:
    if not reply.message_meta or index >= len(reply.message_meta):
        return None
    meta = reply.message_meta[index]
    if not meta:
        return None
    try:
        return json.dumps(meta, ensure_ascii=False)
    except Exception:
        return None


def build_agent_context(session: Session, conversation: Conversation):
    """Build AgentContext for the LLM.

    History uses masked_text, not raw text: no name, phone, address, or
    pincode goes to the LLM. meta is server-side only; TurnRunner reads
    pending values from it and never sends it to the LLM.
    """
    from app.agent.types import AgentContext
    from app.policy.rules import ist_now

    history_rows = session.scalars(
        select(Message)
        .where(Message.conversation_id == conversation.id)
        .order_by(Message.id.asc())
    ).all()
    action_rows = session.scalars(
        select(Action)
        .where(
            Action.conversation_id == conversation.id,
            Action.status == "confirmed",
        )
        .order_by(Action.id.asc())
    ).all()

    history = []
    for m in history_rows:
        meta = None
        if m.meta_json:
            try:
                parsed = json.loads(m.meta_json)
                if isinstance(parsed, dict):
                    meta = parsed
            except Exception:
                meta = None
        history.append({"sender": m.sender, "text": m.masked_text, "meta": meta})

    return AgentContext(
        conversation_id=conversation.id,
        awb=conversation.awb,
        brand=conversation.brand,
        reason_code=conversation.reason_code,
        city=conversation.city,
        language=conversation.language,
        state=conversation.state,
        history=history,
        confirmed_actions=[
            {"type": a.type, "payload": json.loads(a.payload_json or "{}")}
            for a in action_rows
        ],
        opted_out=conversation.opted_out,
        handoff=conversation.handoff,
        now_ist=ist_now(),
    )


def takeover(session: Session, conversation_id: str, desk_name: str) -> Conversation:
    """Pause the bot so the desk owns the next messages.

    The schema has no desk column. desk_name is kept for the audit log only.
    """
    conv = _get_conversation(session, conversation_id)
    conv.bot_paused = True
    session.commit()
    logger.info("desk takeover conv=%s desk=%s", conversation_id, desk_name)
    return conv


def release(session: Session, conversation_id: str) -> Conversation:
    """Give control back to the bot."""
    conv = _get_conversation(session, conversation_id)
    conv.bot_paused = False
    session.commit()
    logger.info("desk release conv=%s", conversation_id)
    return conv


def create_conversation(session, *, awb, tms_api_key, tms) -> Conversation:
    """Create one conversation per AWB from TMS NDR + shipment data.

    Idempotent: an existing conversation for the AWB is returned untouched.
    The NDR feed item gives reason_code and customer fields; the shipment
    read gives brand, city and status. Raises TmsNotFound / TmsUnavailable
    through to the caller.
    """
    awb = str(awb or "").strip()
    existing = session.scalars(
        select(Conversation).where(Conversation.awb == awb)
    ).first()
    if existing is not None:
        return existing

    ndr_item = None
    page = tms.list_ndr(awb=awb, page=1, per_page=1)
    if page.items:
        ndr_item = page.items[0]
    shipment = tms.get_shipment(awb)

    item = ndr_item or {}
    ship = shipment or {}
    customer = item.get("customer") or {}
    item_address = item.get("address") or {}
    ship_address = ship.get("address") or {}

    settings = get_settings()
    now_dt = datetime.now(timezone.utc)
    base_dt = _parse_ts(item.get("attempted_at")) or now_dt
    rto_deadline = _iso(base_dt + timedelta(hours=settings.RTO_WINDOW_HOURS))

    conv = Conversation(
        id=f"conv_{uuid4().hex}",
        awb=awb,
        ndr_id=item.get("ndr_id"),
        brand=str(item.get("brand") or ship.get("brand") or ""),
        reason_code=str(item.get("reason_code") or ""),
        attempted_at=item.get("attempted_at"),
        customer_name=str(customer.get("name") or ""),
        phone=str(customer.get("phone") or ""),
        city=str(item_address.get("city") or ship_address.get("city") or ""),
        language=_safe_lang(customer.get("preferred_language")),
        state="new",
        bot_paused=False,
        handoff=False,
        opted_out=False,
        reminder_sent=False,
        tms_api_key=str(tms_api_key or ""),
        rto_deadline_at=rto_deadline,
        opened_at=None,
        first_contact_at=None,
        last_in_at=None,
        last_out_at=None,
        resolved_at=None,
        reminder_due_at=None,
        handoff_due_at=None,
    )
    session.add(conv)
    session.flush()
    logger.info("conversation created conv=%s awb=%s reason=%s", conv.id, awb, conv.reason_code)
    return conv


def deliver_opening(session, tms, conversation) -> list[Message]:
    """Generate and store the opening bot message, set state 'contacted'."""
    existing = session.scalars(
        select(Message)
        .where(
            Message.conversation_id == conversation.id,
            Message.direction == "out",
            Message.sender == "bot",
        )
        .order_by(Message.id.asc())
    ).all()
    if existing:
        return list(existing)

    settings = get_settings()
    runner = TurnRunner(make_llm(settings))
    ctx = build_agent_context(session, conversation)
    reply = runner.opening(ctx)
    now_iso = utc_now_iso()

    stored: list[Message] = []
    for idx, text in enumerate(reply.messages):
        raw_meta = reply.message_meta[idx] if reply.message_meta and idx < len(reply.message_meta) else None
        msg = Message(
            conversation_id=conversation.id,
            direction="out",
            sender="bot",
            text=text,
            masked_text=_mask_message_text(text, raw_meta),
            created_at=now_iso,
            meta_json=_message_meta(reply, idx),
        )
        session.add(msg)
        stored.append(msg)

    if reply.new_state:
        conversation.state = reply.new_state
    if reply.language in AGENT_LANGS:
        conversation.language = reply.language
    conversation.opened_at = conversation.opened_at or now_iso
    if conversation.first_contact_at is None:
        conversation.first_contact_at = now_iso
    conversation.last_out_at = now_iso
    base_dt = _parse_ts(now_iso) or datetime.now(timezone.utc)
    conversation.reminder_due_at = _iso(base_dt + timedelta(seconds=settings.REMINDER_SECONDS))
    conversation.handoff_due_at = _iso(base_dt + timedelta(seconds=settings.NO_REPLY_HANDOFF_SECONDS))
    if reply.incident:
        _add_incident(session, conversation.id, reply.incident)
    _record_usage(session, conversation.id, runner.last_usage)
    session.flush()
    return stored


def post_customer_message(session, tms, conversation, text, sender="customer") -> list[Message]:
    """Store one incoming message and run one full turn with write-back.

    Returns only the new outbound bot messages. No reply after opt-out,
    handoff or while the desk has paused the bot.
    """
    now_iso = utc_now_iso()
    inbound = Message(
        conversation_id=conversation.id,
        direction="in",
        sender=sender,
        text=text,
        masked_text=redact_for_llm(text),
        created_at=now_iso,
    )
    session.add(inbound)
    session.flush()
    if sender == "customer":
        conversation.last_in_at = now_iso

    if conversation.opted_out or conversation.bot_paused or conversation.handoff:
        return []

    settings = get_settings()
    runner = TurnRunner(make_llm(settings))
    ctx = build_agent_context(session, conversation)

    def pin_check(pincode) -> bool:
        try:
            return bool(tms.check_pincode(str(pincode)).get("serviceable"))
        except Exception:
            return False

    def execute(action) -> dict:
        return execute_action(session, tms, conversation, action)

    reply = runner.handle(ctx, text, pin_check=pin_check, execute=execute)
    out_ts = utc_now_iso()

    stored: list[Message] = []
    for idx, out_text in enumerate(reply.messages):
        raw_meta = reply.message_meta[idx] if reply.message_meta and idx < len(reply.message_meta) else None
        msg = Message(
            conversation_id=conversation.id,
            direction="out",
            sender="bot",
            text=out_text,
            masked_text=_mask_message_text(out_text, raw_meta),
            created_at=out_ts,
            meta_json=_message_meta(reply, idx),
        )
        session.add(msg)
        stored.append(msg)

    if stored:
        conversation.last_out_at = out_ts
    if reply.new_state:
        conversation.state = reply.new_state
    if reply.outcome:
        conversation.outcome = reply.outcome
    if reply.handoff:
        conversation.handoff = True
    if reply.opted_out:
        conversation.opted_out = True
    if reply.language in AGENT_LANGS:
        conversation.language = reply.language
    if conversation.state in ("resolved", "opted_out"):
        conversation.resolved_at = conversation.resolved_at or out_ts
    if reply.incident:
        _add_incident(session, conversation.id, reply.incident)
    _record_usage(session, conversation.id, runner.last_usage)
    session.flush()
    return stored


def sweep(session, tms, now=None) -> SweepReport:
    """Send one reminder, hand off silent chats, and count SLA alerts.

    - Open chat with no customer reply and past reminder_due_at: one reminder.
    - Past handoff_due_at with still no customer reply: state/outcome
      no_reply, handoff True. No extra message.
    - Open conversation past rto_deadline_at: one sla_alert count (log only).
    Never sends to opted-out, handed-off, paused or final conversations.
    """
    report = SweepReport()
    now_dt = now or datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)
    now_dt = now_dt.astimezone(timezone.utc)
    now_iso = _iso(now_dt)

    conversations = session.scalars(select(Conversation)).all()
    for conv in conversations:
        state = conv.state or "new"

        deadline = _parse_ts(conv.rto_deadline_at)
        if (
            deadline is not None
            and state in OPEN_STATES
            and not conv.opted_out
            and now_dt >= deadline
        ):
            report.sla_alerts += 1
            logger.warning("sla alert: rto deadline passed conv=%s", conv.id)

        if conv.opted_out or conv.bot_paused or conv.handoff:
            continue
        if state not in OPEN_STATES:
            continue

        reminder_due = _parse_ts(conv.reminder_due_at)
        if not conv.reminder_sent and reminder_due and now_dt >= reminder_due:
            lang = conv.language if conv.language in AGENT_LANGS else "en"
            template = replies.t("reminder", lang)
            check = filter_outbound(template, language=lang, trusted=True)
            msg = Message(
                conversation_id=conv.id,
                direction="out",
                sender="bot",
                text=check.text,
                masked_text=_mask_message_text(check.text, None),
                created_at=now_iso,
                meta_json=json.dumps({"reminder": True}),
            )
            session.add(msg)
            conv.reminder_sent = True
            conv.last_out_at = now_iso
            report.reminders += 1

        handoff_due = _parse_ts(conv.handoff_due_at)
        if conv.last_in_at is None and handoff_due and now_dt >= handoff_due:
            conv.state = "no_reply"
            conv.outcome = "no_reply"
            conv.handoff = True
            report.handoffs += 1

    session.flush()
    return report


def run_worker_loop(stop_event: threading.Event) -> None:
    """Sweep timer. Runs in one background thread. Never dies on an error."""
    interval = get_settings().SWEEP_INTERVAL_SECONDS
    while not stop_event.wait(interval):
        session = SessionLocal()
        try:
            from app.tms.client import TmsClient

            tms = TmsClient(api_key=get_settings().TMS_API_KEY)
            try:
                sweep(session, tms)
                session.commit()
            finally:
                tms.close()
        except Exception:
            session.rollback()
            logger.exception("sweep worker cycle failed")
        finally:
            session.close()
