"""Contract types for the conversation agent (CONTRACT 7.3, v1.1)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass
class AgentContext:
    """Everything the agent may see. No name, phone, address or pincode."""

    conversation_id: str
    awb: str
    brand: str
    reason_code: str
    city: str
    language: str | None
    state: str
    history: list[dict]  # [{"sender": "...", "text": "...", "meta": {...}|None}]
    confirmed_actions: list[dict]  # [{"type": "...", "payload": {...}}]
    opted_out: bool
    handoff: bool
    now_ist: datetime


@dataclass
class AgentReply:
    """Result of one agent turn. The lifecycle persists it."""

    messages: list[str]
    new_state: str | None
    outcome: str | None
    handoff: bool
    opted_out: bool
    incident: str | None
    language: str | None = None
    # One dict per message, e.g. {"pending": {"type": "reattempt", ...}}.
    # Stored in messages.meta_json (server-side only). Never sent to the LLM.
    message_meta: list[dict] | None = None
