"""Eval hooks and internal routes.

All routes return 404 unless EVAL_HOOKS_ENABLED is exactly "1".
The two eval hooks are graded: keep their paths and shapes exact.
"""

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, field_validator
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import Conversation, Message

router = APIRouter(prefix="/api", tags=["eval"])


def require_eval_hooks() -> None:
    if not get_settings().eval_hooks_on:
        raise HTTPException(status_code=404, detail="Not Found")


class CreateConversationBody(BaseModel):
    awb: str
    tms_api_key: str

    @field_validator("awb", "tms_api_key")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value


class MessageBody(BaseModel):
    text: str

    @field_validator("text")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("must not be blank")
        return value


@router.post("/eval/conversations")
def create_eval_conversation(
    body: CreateConversationBody,
    _: None = Depends(require_eval_hooks),
    db: Session = Depends(get_db),
):
    # Lazy imports: the TMS and agent modules land in stage S1/S2.
    from app.tms.client import TmsClient
    from app.tms.errors import TmsError, TmsNotFound
    from app.workflow import lifecycle

    tms = TmsClient(api_key=body.tms_api_key)

    existing = db.query(Conversation).filter(Conversation.awb == body.awb).first()
    if existing is not None:
        first_out = (
            db.query(Message)
            .filter(
                Message.conversation_id == existing.id,
                Message.direction == "out",
                Message.sender == "bot",
            )
            .order_by(Message.id.asc())
            .first()
        )
        if first_out is not None:
            return {
                "conversation_id": existing.id,
                "messages": [{"text": first_out.text}],
            }
        messages = lifecycle.deliver_opening(db, tms, existing)
        db.commit()
        return {
            "conversation_id": existing.id,
            "messages": [{"text": m.text} for m in messages],
        }

    try:
        conv = lifecycle.create_conversation(
            db, awb=body.awb, tms_api_key=body.tms_api_key, tms=tms
        )
        db.commit()
        messages = lifecycle.deliver_opening(db, tms, conv)
        db.commit()
    except TmsNotFound:
        db.rollback()
        raise HTTPException(status_code=404, detail="awb not found")
    except TmsError:
        db.rollback()
        return JSONResponse(status_code=502, content={"error": "tms_unavailable"})
    finally:
        tms.close()

    return {
        "conversation_id": conv.id,
        "messages": [{"text": m.text} for m in messages],
    }


@router.post("/eval/conversations/{conversation_id}/messages")
def post_eval_message(
    conversation_id: str,
    body: MessageBody,
    _: None = Depends(require_eval_hooks),
    db: Session = Depends(get_db),
):
    # Lazy imports: the TMS and agent modules land in stage S1/S2.
    from app.tms.client import TmsClient
    from app.workflow import lifecycle

    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=404, detail="conversation not found")

    tms = TmsClient(api_key=conv.tms_api_key)
    try:
        with lifecycle.conversation_lock(conversation_id):
            # Reload: another turn may have changed the row while we waited.
            db.expire(conv)
            try:
                messages = lifecycle.post_customer_message(db, tms, conv, body.text)
                db.commit()
            except Exception:
                db.rollback()
                raise
    finally:
        tms.close()
    return {"messages": [{"text": m.text} for m in messages]}


@router.post("/internal/sweep")
def internal_sweep(
    _: None = Depends(require_eval_hooks),
    db: Session = Depends(get_db),
):
    from app.tms.client import TmsClient
    from app.workflow import lifecycle

    tms = TmsClient(api_key=get_settings().TMS_API_KEY)
    report = lifecycle.sweep(db, tms)
    db.commit()
    return asdict(report)


@router.post("/internal/reset")
def internal_reset(_: None = Depends(require_eval_hooks)):
    from app.db import reset_db

    reset_db()
    return {"ok": True}
