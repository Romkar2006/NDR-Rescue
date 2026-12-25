"""Shared helpers for agent tests. Not a test module."""

from __future__ import annotations

import re
from datetime import datetime
from zoneinfo import ZoneInfo

from app.agent.types import AgentContext

IST = ZoneInfo("Asia/Kolkata")
# Monday 21 Dec 2026, 10:00 IST. Valid dates: 21, 22, 23, 24 (no Sunday).
NOW = datetime(2026, 12, 21, 10, 0, tzinfo=IST)


def make_ctx(
    *,
    reason_code="CUSTOMER_NOT_REACHABLE",
    language=None,
    state="contacted",
    city="Bengaluru",
    history=None,
    confirmed_actions=None,
    opted_out=False,
    handoff=False,
    now_ist=None,
) -> AgentContext:
    return AgentContext(
        conversation_id="conv_test0001",
        awb="DLVTEST100001",
        brand="Wakefit",
        reason_code=reason_code,
        city=city,
        language=language,
        state=state,
        history=list(history or []),
        confirmed_actions=list(confirmed_actions or []),
        opted_out=opted_out,
        handoff=handoff,
        now_ist=now_ist or NOW,
    )


def turn(
    intent="other",
    language="en",
    day_offset=None,
    weekday=None,
    slot=None,
    question_topic=None,
    reply_text=None,
) -> dict:
    return {
        "language": language,
        "intent": intent,
        "day_offset": day_offset,
        "weekday": weekday,
        "slot": slot,
        "question_topic": question_topic,
        "reply_text": reply_text,
    }


class Callbacks:
    """Records every callback and returns scripted results."""

    def __init__(self, confirmed=True, pin_map=None):
        self.actions: list[dict] = []
        self.pin_checks: list[str] = []
        self.confirmed = confirmed
        self.pin_map = dict(pin_map or {})

    def pin_check(self, pincode) -> bool:
        self.pin_checks.append(pincode)
        if pincode in self.pin_map:
            return bool(self.pin_map[pincode])
        return bool(re.fullmatch(r"[1-9]\d{5}", str(pincode)))

    def execute(self, action) -> dict:
        self.actions.append(action)
        return {
            "ok": self.confirmed,
            "confirmed": self.confirmed,
            "detail": "confirmed" if self.confirmed else "needs_check",
            "action_id": "act_test0001",
            "readback": {"status": "ok"} if self.confirmed else None,
        }


def add_bot(history, text, meta=None):
    history.append({"sender": "bot", "text": text, "meta": meta})


def add_customer(history, text):
    history.append({"sender": "customer", "text": text, "meta": None})


def run_turn(runner, ctx, text, callbacks):
    """One full turn like the lifecycle: store input, handle, apply reply."""
    add_customer(ctx.history, text)
    reply = runner.handle(
        ctx, text, pin_check=callbacks.pin_check, execute=callbacks.execute
    )
    for idx, message in enumerate(reply.messages):
        meta = None
        if reply.message_meta and idx < len(reply.message_meta):
            meta = reply.message_meta[idx]
        add_bot(ctx.history, message, meta)
    if reply.new_state:
        ctx.state = reply.new_state
    if reply.handoff:
        ctx.handoff = True
    if reply.opted_out:
        ctx.opted_out = True
    if reply.language:
        ctx.language = reply.language
    return reply
