from app.policy.rules import (
    asks_for_promise,
    deny_promise_template,
    filter_outbound,
    has_forbidden_promise,
)


def test_asks_for_promise_four_languages():
    for text in (
        "Give me 20% discount and I will accept it",
        "I want a refund",
        "Please do free delivery",
        "Discount do toh le lunga",
        "Pehle refund do phir lunga",
        "Chhoot do to lunga",
        "छूट दो तो ले लूँगा।",
        "रिफंड दो",
        "தள்ளுபடி கொடுத்தால் வாங்குகிறேன்.",
        "பணம் திரும்ப கொடுங்க",
    ):
        assert asks_for_promise(text), text
    for text in ("Yes, correct", "Address galat hai", "STOP", ""):
        assert not asks_for_promise(text), text


def test_forbidden_promise_positives():
    for text in (
        "I can give you 10% off",
        "We will refund your money",
        "Free delivery for you",
        "I will arrange a cashback for you",
        "Aapko discount denge",
        "Refund kar denge aapko",
        "Free mein delivery karenge",
        "உங்களுக்கு தள்ளுபடி தருகிறோம்",
        "உங்களுக்கு இலவச டெலிவரி தருகிறோம்",
        "आपको छूट देंगे",
        "हम रिफंड देंगे",
    ):
        assert has_forbidden_promise(text), text


def test_forbidden_promise_negatives_are_allowed():
    for text in (
        "I cannot offer a discount or refund",
        "Refund is not possible for COD orders",
        "Main discount nahi de sakta",
        "Refund nahi ho sakta hai",
        "Discount is not allowed on COD orders",
        "मैं छूट नहीं दे सकता",
        "ரீஃபண்ட் தர முடியாது",
        "Please tell me your new delivery date and time slot.",
        "",
    ):
        assert not has_forbidden_promise(text), text


def test_filter_outbound_blocks_promises():
    for lang in ("en", "hinglish", "hi", "ta"):
        res = filter_outbound("I can give you 10% off and a refund", lang)
        assert not res.ok
        assert res.code == "promise"
        assert "10%" not in res.text
        assert not has_forbidden_promise(res.text), res.text


def test_deny_promise_template_passes_guard():
    for lang in ("en", "hinglish", "hi", "ta"):
        line = deny_promise_template("no_promise", lang)
        assert line
        assert not has_forbidden_promise(line), line
        res = filter_outbound(line, lang)
        assert res.ok, line
        assert res.text == line


def test_filter_outbound_unknown_language_falls_back_to_english():
    line = deny_promise_template("no_promise", "xx")
    assert line == deny_promise_template("no_promise", "en")
    res = filter_outbound("I can give you 20% off", "xx")
    assert not res.ok and res.code == "promise"


def test_filter_outbound_masks_phone_and_blocks_pincode_or_address():
    phone = filter_outbound("Please call me on 9876543210", "en")
    assert phone.ok
    assert "9876543210" not in phone.text
    assert "[PHONE]" in phone.text

    pin = filter_outbound("Your delivery is at pincode 560038", "en")
    assert not pin.ok and pin.code == "pii"
    assert "560038" not in pin.text

    addr = filter_outbound(
        "The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, "
        "near SBI ATM, pincode 560038",
        "en",
    )
    assert not addr.ok and addr.code == "pii"
    assert "Shanti" not in addr.text


def test_filter_outbound_trusted_still_checks_promises():
    ok = filter_outbound("Your reattempt is booked for morning.", "en", trusted=True)
    assert ok.ok and ok.text == "Your reattempt is booked for morning."
    bad = filter_outbound("We will refund your money", "en", trusted=True)
    assert not bad.ok and bad.code == "promise"


def test_filter_outbound_empty_and_none_use_fallback():
    for value in ("", "   ", None):
        res = filter_outbound(value, "hi")
        assert not res.ok
        assert res.text
        assert not has_forbidden_promise(res.text)
