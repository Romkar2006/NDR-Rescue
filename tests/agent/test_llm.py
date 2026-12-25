"""LLM client tests: fake interpreter, JSON repair, error paths, factory."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.agent import replies
from app.agent.llm import (
    FakeLlmClient,
    LlmClient,
    LlmError,
    _validate_turn,
    make_llm,
)
from agent_helpers import turn


def test_detect_language_script_wins():
    assert replies.detect_language("कल सुबह") == "hi"
    assert replies.detect_language("நாளை காலை") == "ta"
    assert replies.detect_language("kal subah theek hai") == "hinglish"
    assert replies.detect_language("Yes, correct") is None


@pytest.mark.parametrize(
    "message,lang,intent,day,slot",
    [
        ("Deliver tomorrow in the afternoon please", "en", "provide_slot", 1, "afternoon"),
        ("Yes I want it. day after tomorrow evening works", "en", "provide_slot", 2, "evening"),
        ("Main ghar pe nahi tha, parso subah theek hai", "hinglish", "provide_slot", 2, "morning"),
        ("कल दोपहर में आ जाइए", "hi", "provide_slot", 1, "afternoon"),
        ("நாளை மறுநாள் மாலை வாருங்கள்", "ta", "provide_slot", 2, "evening"),
        ("Yes, correct", "en", "confirm_yes", None, None),
        ("Haan sahi hai", "hinglish", "confirm_yes", None, None),
        ("Cash nahi tha. Online pay kar sakta hoon kya?", "hinglish", "wants_prepaid", None, None),
        ("Cash nahi tha. Online pay kar sakta hoon kya?", "hinglish", "wants_prepaid", None, None),
        ("I never ordered this. Cancel it.", "en", "never_ordered", None, None),
        ("What is the cricket score today?", "en", "off_topic", None, None),
        ("आज मैच कौन जीता?", "hi", "off_topic", None, None),
    ],
)
def test_fake_interpreter(message, lang, intent, day, slot):
    llm = FakeLlmClient()
    user = json.dumps({"message": message})
    res = llm.complete_json("system", user, {})
    assert res.data["language"] == lang
    assert res.data["intent"] == intent
    assert res.data["day_offset"] == day
    assert res.data["slot"] == slot
    assert res.input_tokens >= 50
    assert res.output_tokens > 0


def test_fake_interpret_masked_address_is_provide_address():
    llm = FakeLlmClient()
    user = json.dumps({"message": "[ADDRESS], near [ADDRESS], pincode [PIN]"})
    res = llm.complete_json("system", user, {})
    assert res.data["intent"] == "provide_address"


def test_validate_turn_rejects_bad_shape():
    with pytest.raises(ValueError):
        _validate_turn({"language": "fr", "intent": "other"})
    with pytest.raises(ValueError):
        _validate_turn({"language": "en", "intent": "nonsense"})
    with pytest.raises(ValueError):
        _validate_turn("not a dict")
    data = _validate_turn(turn("provide_slot", slot="night", weekday="funday"))
    assert data["slot"] is None
    assert data["weekday"] is None


class _StubCompletions:
    def __init__(self, replies_list):
        self.replies_list = list(replies_list)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        item = self.replies_list.pop(0)
        if isinstance(item, Exception):
            raise item
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=item))],
            usage=SimpleNamespace(prompt_tokens=11, completion_tokens=7),
            model="stub-model",
        )


def _stub_sdk(replies_list):
    completions = _StubCompletions(replies_list)
    sdk = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    return sdk, completions


def test_live_client_repairs_invalid_json_once():
    good = json.dumps(turn("provide_slot", day_offset=1, slot="morning"))
    sdk, completions = _stub_sdk(["not json at all", good])
    client = LlmClient(api_key="k", model="m", sdk_client=sdk)
    res = client.complete_json("sys", json.dumps({"message": "kal"}), {})
    assert res.data["day_offset"] == 1
    assert res.data["slot"] == "morning"
    assert res.model == "stub-model"
    assert res.input_tokens == 11
    assert res.output_tokens == 7
    # First call asked for json_schema, repair retry added the error hint.
    assert len(completions.calls) == 2
    assert "previous reply was not valid" in completions.calls[1]["messages"][1]["content"]


def test_live_client_raises_after_failed_repair():
    sdk, _ = _stub_sdk(["bad", "still bad"])
    client = LlmClient(api_key="k", model="m", sdk_client=sdk)
    with pytest.raises(LlmError):
        client.complete_json("sys", json.dumps({"message": "x"}), {})


def test_live_client_raises_on_call_error():
    sdk, _ = _stub_sdk([RuntimeError("network down")])
    client = LlmClient(api_key="k", model="m", sdk_client=sdk)
    with pytest.raises(LlmError):
        client.complete_json("sys", json.dumps({"message": "x"}), {})


def test_make_llm_switches_on_mode():
    fake_settings = SimpleNamespace(LLM_MODE="fake")
    assert isinstance(make_llm(fake_settings), FakeLlmClient)
    live_settings = SimpleNamespace(
        LLM_MODE="live",
        LLM_PROVIDER="openai",
        LLM_API_KEY="",
        LLM_MODEL="m",
        LLM_BASE_URL="",
        LLM_TIMEOUT_SECONDS=20,
    )
    assert isinstance(make_llm(live_settings), LlmClient)


def test_fake_scripted_exception_raises_llm_error():
    llm = FakeLlmClient(scripted=[LlmError("boom")])
    with pytest.raises(LlmError):
        llm.complete_json("sys", "{}", {})
