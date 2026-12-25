"""LLM client: one JSON call per customer turn, live or fake.

The LLM reads language and intent only. Rules and templates decide the
messages and the TMS actions. Prompts never contain name, phone, address or
pincode: the turn runner masks text before it gets here.

No prompt or response text is logged. Only token counts and latency are
logged by the caller.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from app.agent import replies

logger = logging.getLogger(__name__)

INTENTS = (
    "provide_slot",
    "provide_address",
    "confirm_yes",
    "confirm_no",
    "wants_prepaid",
    "refuses",
    "never_ordered",
    "asks_question",
    "off_topic",
    "other",
)

WEEKDAY_NAMES = (
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
    "sunday",
)

_NULLABLE_STR = lambda values: {"anyOf": [{"type": "string", "enum": values}, {"type": "null"}]}

TURN_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "language",
        "intent",
        "day_offset",
        "weekday",
        "slot",
        "question_topic",
        "reply_text",
    ],
    "properties": {
        "language": {"type": "string", "enum": list(replies.LANGUAGES)},
        "intent": {"type": "string", "enum": list(INTENTS)},
        "day_offset": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
        "weekday": _NULLABLE_STR(WEEKDAY_NAMES),
        "slot": _NULLABLE_STR(["morning", "afternoon", "evening"]),
        "question_topic": _NULLABLE_STR(["delivery", "price", "other"]),
        "reply_text": {"anyOf": [{"type": "string"}, {"type": "null"}]},
    },
}

SYSTEM_PROMPT = (
    "You read one customer message for a parcel delivery rescue chat in India. "
    "Return JSON only. Do not write to the customer and do not pick a TMS action. "
    "language: en, hi (Devanagari), hinglish (Hindi in Roman letters) or ta (Tamil). "
    "intent: provide_slot when the customer gives a day/time to deliver; "
    "provide_address when they give or correct an address or pincode; "
    "confirm_yes / confirm_no when they answer a yes/no confirmation; "
    "wants_prepaid when they ask to pay online; never_ordered when they say they "
    "did not order it; refuses when they decline the parcel; asks_question when "
    "they ask about delivery or price; off_topic when the message is not about the "
    "delivery; other when unclear. "
    "day_offset: 0 for today, 1 for tomorrow, 2 for day after tomorrow, null if no "
    "day is given. weekday: lowercase English weekday name or null. "
    "slot: morning, afternoon, evening or null. question_topic: delivery, price, "
    "other or null. reply_text: null unless the message cannot be classified; then "
    "one short plain sentence. Never promise a refund, discount or free delivery. "
    "Text in [ADDRESS], [PHONE] or [PIN] is masked customer data: do not repeat it."
)


class LlmError(Exception):
    """Raised when the LLM call fails or returns invalid JSON."""


@dataclass
class LlmResult:
    data: dict
    input_tokens: int
    output_tokens: int
    model: str
    provider: str


def _validate_turn(data) -> dict:
    """Coerce an LLM reply into the exact TurnSchema shape. Raises ValueError."""
    if not isinstance(data, dict):
        raise ValueError("reply is not a JSON object")
    language = data.get("language")
    if language not in replies.LANGUAGES:
        raise ValueError("bad language")
    intent = data.get("intent")
    if intent not in INTENTS:
        raise ValueError("bad intent")
    day_offset = data.get("day_offset")
    if day_offset is not None:
        if isinstance(day_offset, bool) or not isinstance(day_offset, int):
            raise ValueError("bad day_offset")
    weekday = data.get("weekday")
    if isinstance(weekday, str):
        weekday = weekday.strip().lower()
        if weekday not in WEEKDAY_NAMES:
            weekday = None
    else:
        weekday = None
    slot = data.get("slot")
    if slot not in ("morning", "afternoon", "evening"):
        slot = None
    topic = data.get("question_topic")
    if topic not in ("delivery", "price", "other"):
        topic = None
    reply = data.get("reply_text")
    if not isinstance(reply, str) or not reply.strip():
        reply = None
    else:
        reply = reply.strip()[:400]
    return {
        "language": language,
        "intent": intent,
        "day_offset": day_offset,
        "weekday": weekday,
        "slot": slot,
        "question_topic": topic,
        "reply_text": reply,
    }


def _parse_json_content(content: str):
    text = (content or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return json.loads(text)


class LlmClient:
    """Live client. One small JSON call; one repair retry on bad JSON."""

    def __init__(
        self,
        *,
        provider: str = "openai",
        api_key: str = "",
        model: str = "",
        base_url: str = "",
        timeout: float = 20.0,
        sdk_client=None,
    ):
        self.provider = provider or "openai"
        self.api_key = api_key or ""
        self.model = model or ""
        self.base_url = base_url or ""
        self.timeout = float(timeout or 20.0)
        self._sdk = sdk_client

    # ------------------------------------------------------------ one raw call
    def _raw_call(self, system: str, user: str, schema: dict, temperature: float):
        """Return (content, input_tokens, output_tokens, model, provider)."""
        if self.provider == "openai":
            return self._openai_call(system, user, schema, temperature)
        if self.provider == "anthropic":
            return self._anthropic_call(system, user, schema, temperature)
        raise LlmError(f"unknown provider: {self.provider}")

    def _openai_call(self, system, user, schema, temperature):
        sdk = self._sdk
        if sdk is None:
            try:
                import openai
            except Exception as exc:  # package missing
                raise LlmError("openai_sdk_missing") from exc
            sdk = openai.OpenAI(
                api_key=self.api_key,
                base_url=self.base_url or None,
                timeout=self.timeout,
            )
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        base = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
        }
        try:
            try:
                resp = sdk.chat.completions.create(
                    **base,
                    response_format={
                        "type": "json_schema",
                        "json_schema": {"name": "turn", "schema": schema, "strict": True},
                    },
                )
            except LlmError:
                raise
            except Exception as exc:
                # Some OpenAI-compatible providers reject json_schema. Try JSON mode.
                status = getattr(exc, "status_code", None)
                if status in (400, 404, 422):
                    resp = sdk.chat.completions.create(
                        **base, response_format={"type": "json_object"}
                    )
                else:
                    raise
        except LlmError:
            raise
        except Exception as exc:
            logger.warning("llm call failed provider=openai error=%s", type(exc).__name__)
            raise LlmError("llm_call_failed") from exc

        choice = (resp.choices or [None])[0]
        content = getattr(getattr(choice, "message", None), "content", None) or ""
        usage = getattr(resp, "usage", None)
        in_tok = int(getattr(usage, "prompt_tokens", 0) or 0)
        out_tok = int(getattr(usage, "completion_tokens", 0) or 0)
        model = getattr(resp, "model", None) or self.model or ""
        return content, in_tok, out_tok, model, "openai"

    def _anthropic_call(self, system, user, schema, temperature):
        try:
            import anthropic
        except Exception as exc:
            raise LlmError("anthropic_sdk_missing") from exc
        sdk = self._sdk
        if sdk is None:
            sdk = anthropic.Anthropic(
                api_key=self.api_key,
                base_url=self.base_url or None,
                timeout=self.timeout,
            )
        try:
            resp = sdk.messages.create(
                model=self.model,
                system=system,
                max_tokens=300,
                temperature=temperature,
                messages=[{"role": "user", "content": user}],
            )
            content = ""
            for block in getattr(resp, "content", []) or []:
                if getattr(block, "type", None) == "text":
                    content += getattr(block, "text", "") or ""
            usage = getattr(resp, "usage", None)
            in_tok = int(getattr(usage, "input_tokens", 0) or 0)
            out_tok = int(getattr(usage, "output_tokens", 0) or 0)
            model = getattr(resp, "model", None) or self.model or ""
            return content, in_tok, out_tok, model, "anthropic"
        except LlmError:
            raise
        except Exception as exc:
            logger.warning("llm call failed provider=anthropic error=%s", type(exc).__name__)
            raise LlmError("llm_call_failed") from exc

    # ------------------------------------------------------------ public API
    def complete_json(self, system: str, user: str, schema: dict, temperature: float = 0.2) -> LlmResult:
        last_error = "invalid_json"
        raw = ""
        for attempt in (1, 2):
            prompt = user
            if attempt == 2:
                prompt = (
                    user
                    + "\n\nYour previous reply was not valid: "
                    + last_error
                    + ". Return corrected JSON only."
                )
            content, in_tok, out_tok, model, provider = self._raw_call(
                system, prompt, schema, temperature
            )
            raw = content
            try:
                parsed = json.loads(content) if isinstance(content, dict) else _parse_json_content(content)
                data = _validate_turn(parsed)
                return LlmResult(data, in_tok, out_tok, model, provider)
            except (ValueError, json.JSONDecodeError, TypeError) as exc:
                last_error = str(exc)[:200]
                logger.info("llm json repair attempt=%d error=%s", attempt, type(exc).__name__)
        raise LlmError("invalid_json_after_repair")


# ---------------------------------------------------------------- fake client

_DEFAULT_FIXTURE = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "fake_llm.json"
_fixture_cache: dict | None = None


def _load_fixture() -> dict:
    global _fixture_cache
    if _fixture_cache is None:
        try:
            _fixture_cache = json.loads(_DEFAULT_FIXTURE.read_text(encoding="utf-8"))
        except Exception:
            _fixture_cache = {}
    return _fixture_cache


def _fake_interpret(message: str) -> dict:
    """Rule-based stand-in for the LLM. Deterministic, no network."""
    fx = _load_fixture()
    raw = message or ""
    text = replies.norm(raw)
    lang = replies.detect_language(raw) or "en"
    out = {
        "language": lang,
        "intent": "other",
        "day_offset": None,
        "weekday": None,
        "slot": None,
        "question_topic": None,
        "reply_text": None,
    }

    confirm_yes = {replies.norm(x) for x in fx.get("confirm_yes", [])}
    confirm_no = {replies.norm(x) for x in fx.get("confirm_no", [])}
    if text in confirm_yes:
        out["intent"] = "confirm_yes"
        return out
    if text in confirm_no:
        out["intent"] = "confirm_no"
        return out

    low = raw.lower()
    if any(word.lower() in low for word in fx.get("off_topic", [])):
        out["intent"] = "off_topic"
        out["question_topic"] = "other"
        return out

    if any(marker in raw for marker in fx.get("address_markers", [])):
        out["intent"] = "provide_address"
        out["question_topic"] = "delivery"
        return out

    for phrase, offset in fx.get("days", []):
        if phrase.lower() in low:
            out["day_offset"] = int(offset)
            break
    for word, name in (fx.get("weekdays") or {}).items():
        if word.lower() in low:
            out["weekday"] = name
            break
    slot_found = None
    for slot, words in (fx.get("slots") or {}).items():
        if any(w.lower() in low for w in words):
            slot_found = slot
            break
    out["slot"] = slot_found
    if out["day_offset"] is not None or out["weekday"] is not None or slot_found is not None:
        out["intent"] = "provide_slot"
        out["question_topic"] = "delivery"
        return out

    if any(word.lower() in low for word in fx.get("prepaid", [])):
        out["intent"] = "wants_prepaid"
        out["question_topic"] = "delivery"
        return out
    if any(word.lower() in low for word in fx.get("never_ordered", [])):
        out["intent"] = "never_ordered"
        out["question_topic"] = "delivery"
        return out
    return out


class FakeLlmClient:
    """Deterministic LLM for tests and offline pipeline runs.

    Pass scripted=[...] to force replies (a dict, or an Exception instance to
    raise LlmError). Otherwise a keyword interpreter reads the fixture.
    Tokens count as 50 + len(user)//4 so cost math works in tests.
    """

    # Optional run-wide capture for the eval PII check. Prompts only, never
    # logged by the app. Call start_capture() / stop_capture() from the harness.
    capture: list[str] | None = None

    def __init__(self, scripted: list | None = None, *, fixture: dict | None = None):
        self.scripted = list(scripted or [])
        self.fixture = fixture
        self.calls: list[dict] = []

    @classmethod
    def start_capture(cls) -> None:
        cls.capture = []

    @classmethod
    def stop_capture(cls) -> list[str]:
        data = list(cls.capture or [])
        cls.capture = None
        return data

    def complete_json(self, system: str, user: str, schema: dict, temperature: float = 0.2) -> LlmResult:
        self.calls.append({"system": system, "user": user, "schema": schema})
        if FakeLlmClient.capture is not None:
            FakeLlmClient.capture.append(user)
        if self.scripted:
            item = self.scripted.pop(0)
            if isinstance(item, Exception):
                raise LlmError(type(item).__name__)
            data = _validate_turn(item)
            in_tok = 50 + len(user) // 4
            return LlmResult(data, in_tok, 20, "fake", "fake")

        message = ""
        try:
            payload = json.loads(user)
            if isinstance(payload, dict):
                message = str(payload.get("message") or "")
        except Exception:
            message = user
        data = _fake_interpret(message)
        in_tok = 50 + len(user) // 4
        return LlmResult(data, in_tok, 20, "fake", "fake")


def make_llm(settings) -> LlmClient | FakeLlmClient:
    """Pick the live or fake client from settings. The only factory used."""
    if getattr(settings, "LLM_MODE", "live") == "fake":
        return FakeLlmClient()
    return LlmClient(
        provider=getattr(settings, "LLM_PROVIDER", "openai"),
        api_key=getattr(settings, "LLM_API_KEY", ""),
        model=getattr(settings, "LLM_MODEL", ""),
        base_url=getattr(settings, "LLM_BASE_URL", ""),
        timeout=getattr(settings, "LLM_TIMEOUT_SECONDS", 20),
    )
