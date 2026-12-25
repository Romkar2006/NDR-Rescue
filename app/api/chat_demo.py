"""Public demo chat API (bonus). Capability URL: /console/#/chat/<id>.

Returns only what the customer chat needs: messages, state, language,
brand. Never phone, address or TMS key. Simple in-memory rate limit per id.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Conversation, Message
from app.tms.client import TmsClient
from app.workflow import lifecycle

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/chat", tags=["chat"])

CHAT_RATE_LIMIT = 30  # messages per minute per conversation id
_rate_lock = threading.Lock()
_rate_windows: dict[str, deque[float]] = {}


def reset_chat_rate_limits() -> None:
    with _rate_lock:
        _rate_windows.clear()


def _check_rate_limit(conversation_id: str) -> bool:
    now = time.monotonic()
    with _rate_lock:
        window = _rate_windows.setdefault(conversation_id, deque())
        cutoff = now - 60.0
        while window and window[0] <= cutoff:
            window.popleft()
        if len(window) >= CHAT_RATE_LIMIT:
            return False
        window.append(now)
        return True


class ChatMessageBody(BaseModel):
    text: str

    @field_validator("text")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value


def _get_conv_or_404(db: Session, conversation_id: str) -> Conversation:
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="conversation not found")
    return conv


@router.get("/{conversation_id}")
def get_chat(conversation_id: str, db: Session = Depends(get_db)):
    conv = _get_conv_or_404(db, conversation_id)
    msgs = db.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.id.asc())
    ).all()
    return {
        "messages": [
            {"sender": m.sender, "text": m.text, "created_at": m.created_at}
            for m in msgs
        ],
        "state": conv.state,
        "language": conv.language,
        "brand": conv.brand,
    }


@router.post("/{conversation_id}/messages")
def post_chat_message(
    conversation_id: str, body: ChatMessageBody, db: Session = Depends(get_db)
):
    conv = _get_conv_or_404(db, conversation_id)
    if not _check_rate_limit(conversation_id):
        raise HTTPException(status_code=429, detail="rate_limited")
    tms = TmsClient(api_key=conv.tms_api_key)
    try:
        with lifecycle.conversation_lock(conversation_id):
            db.expire(conv)
            try:
                messages = lifecycle.post_customer_message(
                    db, tms, conv, body.text, sender="customer"
                )
                db.commit()
            except Exception:
                db.rollback()
                raise
    finally:
        tms.close()
    logger.info("chat message conv=%s out=%d", conversation_id, len(messages))
    return {
        "messages": [
            {"sender": m.sender, "text": m.text, "created_at": m.created_at}
            for m in messages
        ]
    }
