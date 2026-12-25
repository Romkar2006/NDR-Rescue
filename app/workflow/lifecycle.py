"""Conversation lifecycle: the orchestrator seam between TMS, agent, and API.

S0 (freeze): build_agent_context, takeover, release, and the worker loop are
implemented. create_conversation, deliver_opening, post_customer_message and
sweep land in S2 after docs/tms-notes.md gives the exact shipment fields.
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal
from app.models import Action, Conversation, Message

logger = logging.getLogger(__name__)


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


def build_agent_context(session: Session, conversation: Conversation):
    """Build AgentContext for the LLM.

    History uses masked_text, not raw text: no name, phone, address, or
    pincode goes to the LLM. Imports are lazy because the agent types and
    policy helpers land in S1/S2.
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

    return AgentContext(
        conversation_id=conversation.id,
        awb=conversation.awb,
        brand=conversation.brand,
        reason_code=conversation.reason_code,
        city=conversation.city,
        language=conversation.language,
        state=conversation.state,
        history=[{"sender": m.sender, "text": m.masked_text} for m in history_rows],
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
    """Create one conversation per AWB from TMS shipment data.

    S2 (Lead): call tms.get_shipment(awb), copy the fields listed in
    docs/tms-notes.md, set the timers, and return the existing row if the
    AWB already has a conversation.
    """
    raise NotImplementedError("create_conversation: implemented in stage S2")


def deliver_opening(session, tms, conversation) -> list[Message]:
    """Generate and store the opening bot message, set state 'contacted'."""
    raise NotImplementedError("deliver_opening: implemented in stage S2")


def post_customer_message(session, tms, conversation, text, sender="customer") -> list[Message]:
    """Store one incoming message and run one full turn with write-back."""
    raise NotImplementedError("post_customer_message: implemented in stage S2")


def sweep(session, tms, now=None) -> SweepReport:
    """Send reminders, hand off silent chats, and raise SLA alerts."""
    raise NotImplementedError("sweep: implemented in stage S2")


def run_worker_loop(stop_event: threading.Event) -> None:
    """Sweep timer. Runs in one background thread. Never dies on an error."""
    interval = get_settings().SWEEP_INTERVAL_SECONDS
    while not stop_event.wait(interval):
        session = SessionLocal()
        try:
            from app.tms.client import TmsClient

            tms = TmsClient(api_key=get_settings().TMS_API_KEY)
            sweep(session, tms)
            session.commit()
        except Exception:
            session.rollback()
            logger.exception("sweep worker cycle failed")
        finally:
            session.close()
