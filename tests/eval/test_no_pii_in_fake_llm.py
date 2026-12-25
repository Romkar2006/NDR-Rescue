"""Fake LLM input capture must never contain raw phone, pincode or address."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from app.agent.llm import FakeLlmClient
from app.agent.turn import TurnRunner
from app.agent.types import AgentContext

IST = ZoneInfo("Asia/Kolkata")
NOW = datetime(2026, 12, 21, 10, 0, tzinfo=IST)


def make_ctx(history):
    return AgentContext(
        conversation_id="conv_pii_test",
        awb="DLVTEST100001",
        brand="Wakefit",
        reason_code="ADDRESS_ISSUE",
        city="Pune",
        language="en",
        state="in_progress",
        history=list(history),
        confirmed_actions=[],
        opted_out=False,
        handoff=False,
        now_ist=NOW,
    )


def execute_ok(action):
    return {"ok": True, "confirmed": True, "detail": "confirmed", "action_id": "act_x", "readback": None}


def test_captured_prompt_masks_address_and_phone():
    llm = FakeLlmClient()
    runner = TurnRunner(llm)
    FakeLlmClient.start_capture()
    try:
        ctx = make_ctx([{"sender": "bot", "text": "Please send the address.", "meta": None}])
        reply = runner.handle(
            ctx,
            "The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, "
            "near SBI ATM, pincode 560038. Call 9876543210",
            pin_check=lambda pin: True,
            execute=execute_ok,
        )
    finally:
        prompts = FakeLlmClient.stop_capture()

    assert reply.messages
    assert len(prompts) == 1
    prompt = prompts[0]
    for secret in ("560038", "Shanti Apartments", "SBI ATM", "Flat 302", "9876543210"):
        assert secret not in prompt
    assert "[PIN]" in prompt or "[ADDRESS]" in prompt


def test_captured_prompt_masks_address_on_confirm_card_in_history():
    llm = FakeLlmClient()
    runner = TurnRunner(llm)
    card = (
        "Please confirm the new address: Flat 302, Shanti Apartments, Sector 21, "
        "near SBI ATM, Pune - 560038. Reply YES if correct."
    )
    pending_meta = {
        "pending": {
            "type": "address",
            "line1": "Flat 302, Shanti Apartments, Sector 21",
            "landmark": "SBI ATM",
            "city": "Pune",
            "pincode": "560038",
        }
    }
    history = [
        {"sender": "bot", "text": "Please send the address.", "meta": None},
        {
            "sender": "customer",
            "text": "[ADDRESS], near [ADDRESS], pincode [PIN]",
            "meta": None,
        },
        {"sender": "bot", "text": card, "meta": pending_meta},
    ]
    ctx = make_ctx(history)
    captured_actions = []

    def execute(action):
        captured_actions.append(action)
        return execute_ok(action)

    FakeLlmClient.start_capture()
    try:
        reply = runner.handle(
            ctx, "Yes, correct", pin_check=lambda pin: True, execute=execute
        )
    finally:
        prompts = FakeLlmClient.stop_capture()

    assert len(prompts) == 1
    for secret in ("560038", "Shanti Apartments", "SBI ATM", "Flat 302"):
        assert secret not in prompts[0]
    # The action still carries the exact address from the pending meta.
    assert len(captured_actions) == 1
    assert captured_actions[0]["type"] == "address_update"
    assert captured_actions[0]["payload"]["pincode"] == "560038"
    assert reply.outcome == "address_update"
