from app.policy.pii import (
    redact_for_llm,
    redact_for_log,
    redact_obj,
    safe_json_snippet,
)


def test_phone_masked():
    assert redact_for_llm("Call 9876543210 now") == "Call [PHONE] now"
    assert redact_for_llm("Call +91 9876543210") == "Call [PHONE]"
    assert redact_for_llm("Call 919876543210") == "Call [PHONE]"


def test_pincode_masked_not_split():
    assert redact_for_llm("pincode 560038") == "pincode [PIN]"
    # 10-digit phone becomes one token, never split into pincode parts.
    out = redact_for_llm("number 9876543210 and pin 411021")
    assert out == "number [PHONE] and pin [PIN]"


def test_long_digit_run_not_split():
    out = redact_for_llm("id 12345678")
    assert out == "id [NUM]"


def test_address_replaced_with_address_token():
    text = (
        "The address is wrong. It is Flat 302, Shanti Apartments, "
        "Sector 21, near SBI ATM, pincode 560038"
    )
    out = redact_for_llm(text)
    assert "[ADDRESS]" in out
    assert "[PIN]" in out
    assert "Shanti" not in out
    assert "SBI ATM" not in out
    assert "560038" not in out
    assert "Flat 302" not in out


def test_plain_chat_with_comma_keeps_date_and_slot_words():
    # A comma alone does not make a message an address.
    assert redact_for_llm("Main ghar pe nahi tha, parso subah theek hai") == (
        "Main ghar pe nahi tha, parso subah theek hai"
    )
    assert redact_for_llm("Send me a UPI link, I will pay now") == (
        "Send me a UPI link, I will pay now"
    )
    # Phone and pincode are still masked inside chat.
    assert redact_for_llm("kal subah, call 9876543210") == "kal subah, call [PHONE]"
    # A pincode still masks an address message.
    out = redact_for_llm("Flat 302, Shanti Apartments, Sector 21, pincode 560038")
    assert "Shanti" not in out and "560038" not in out and "[ADDRESS]" in out


def test_redact_for_llm_never_throws():
    assert redact_for_llm(None) == ""
    assert redact_for_llm(12345) == ""
    assert isinstance(redact_for_llm("hello"), str)


def test_log_redaction_nested_dicts():
    data = {
        "shipment": {
            "awb": "AWB1",
            "customer": {"name": "Asha", "phone": "9876543210"},
            "address": {"line1": "Flat 302", "pincode": "560038", "city": "Pune"},
        },
        "note": "call 9876543210",
        "items": [{"token": "abc", "status": "open"}],
    }
    out = redact_for_log(data)
    assert out["shipment"]["customer"] == "[REDACTED]"
    assert out["shipment"]["address"] == "[REDACTED]"
    assert out["shipment"]["awb"] == "AWB1"
    assert out["note"] == "call [PHONE]"
    assert out["items"][0] == {"token": "[REDACTED]", "status": "open"}
    # Original is not changed.
    assert data["shipment"]["customer"]["phone"] == "9876543210"


def test_secret_keys_redacted():
    for key in ("tms_api_key", "api_key", "authorization", "token", "password", "secret"):
        out = redact_for_log({key: "abc-123", "page": 1})
        assert out[key] == "[REDACTED]", key
    assert redact_obj is redact_for_log


def test_safe_json_snippet_drops_pii():
    raw = {
        "awb": "AWB1",
        "brand": "DemoBrand",
        "status": "open",
        "payment_mode": "COD",
        "address": {
            "line1": "Flat 302",
            "landmark": "SBI ATM",
            "city": "Pune",
            "pincode": "560038",
        },
        "customer": {"name": "Asha", "phone": "9876543210"},
        "next_attempt": {"date": "2026-12-22", "slot": "morning"},
    }
    out = safe_json_snippet(raw)
    flat = str(out)
    for bad in ("Asha", "9876543210", "Flat 302", "SBI ATM", "560038"):
        assert bad not in flat
    assert out["brand"] == "DemoBrand"
    assert out["status"] == "open"
    assert out["address"] == {"city": "Pune"}
    assert out["next_attempt"] == {"date": "2026-12-22", "slot": "morning"}
    customer = out.get("customer", {})
    assert "name" not in customer and "phone" not in customer
