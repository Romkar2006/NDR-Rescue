"""Six database tables for the NDR rescue app.

All timestamps are UTC ISO strings. Business code converts to IST.
"""

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, utc_now_iso


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    awb: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    ndr_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    brand: Mapped[str] = mapped_column(String(64), default="")
    reason_code: Mapped[str] = mapped_column(String(64), default="")
    attempted_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    customer_name: Mapped[str] = mapped_column(String(128), default="")
    phone: Mapped[str] = mapped_column(String(32), default="")
    city: Mapped[str] = mapped_column(String(64), default="")
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    state: Mapped[str] = mapped_column(String(32), default="new", index=True)
    bot_paused: Mapped[bool] = mapped_column(Boolean, default=False)
    handoff: Mapped[bool] = mapped_column(Boolean, default=False)
    outcome: Mapped[str | None] = mapped_column(String(32), nullable=True)
    opted_out: Mapped[bool] = mapped_column(Boolean, default=False)
    reminder_sent: Mapped[bool] = mapped_column(Boolean, default=False)
    # Stored server-side. Never logged and never returned in an API response.
    tms_api_key: Mapped[str] = mapped_column(String(128), default="")
    rto_deadline_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    opened_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    first_contact_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    last_in_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    last_out_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    resolved_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    reminder_due_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    handoff_due_at: Mapped[str | None] = mapped_column(String(40), nullable=True)


class NdrSeen(Base):
    __tablename__ = "ndr_seen"

    ndr_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    awb: Mapped[str] = mapped_column(String(64), unique=True)
    brand: Mapped[str] = mapped_column(String(64), default="")
    reason_code: Mapped[str] = mapped_column(String(64), default="")
    attempted_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    first_seen_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso)
    conversation_id: Mapped[str | None] = mapped_column(
        ForeignKey("conversations.id"), nullable=True
    )


class Message(Base):
    __tablename__ = "messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversations.id"), index=True
    )
    direction: Mapped[str] = mapped_column(String(8))  # "in" or "out"
    sender: Mapped[str] = mapped_column(String(16))  # bot, desk, customer, system
    text: Mapped[str] = mapped_column(Text, default="")  # raw, for the desk UI
    masked_text: Mapped[str] = mapped_column(Text, default="")  # safe, for logs and LLM
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso)
    meta_json: Mapped[str | None] = mapped_column(Text, nullable=True)


class Action(Base):
    __tablename__ = "actions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # act_<uuid4hex>
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversations.id"), index=True
    )
    awb: Mapped[str] = mapped_column(String(64), index=True)
    type: Mapped[str] = mapped_column(String(32))
    payload_json: Mapped[str] = mapped_column(Text, default="{}")
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    tms_response_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    readback_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso)
    updated_at: Mapped[str] = mapped_column(
        String(40), default=utc_now_iso, onupdate=utc_now_iso
    )


class LlmUsage(Base):
    __tablename__ = "llm_usage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("conversations.id"), index=True
    )
    provider: Mapped[str] = mapped_column(String(32), default="")
    model: Mapped[str] = mapped_column(String(64), default="")
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_paise: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso)


class Incident(Base):
    __tablename__ = "incidents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str | None] = mapped_column(
        ForeignKey("conversations.id"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(64))
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[str] = mapped_column(String(40), default=utc_now_iso)
