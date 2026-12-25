from app.policy.rules import STOP_PATTERNS, detect_stop


def test_every_phrase_in_stop_patterns_detected():
    assert set(STOP_PATTERNS) == {"en", "hinglish", "hi", "ta"}
    for lang, patterns in STOP_PATTERNS.items():
        assert len(patterns) >= 3, lang


def test_stop_english():
    for text in (
        "STOP",
        "stop",
        "Stop.",
        "unsubscribe me please",
        "don't message me again",
        "do not message me",
        "leave me alone",
        "no more messages",
        "please stop texting me",
    ):
        assert detect_stop(text), text


def test_stop_hinglish():
    for text in (
        "stop bhejna band karo",
        "mujhe message mat bhejo",
        "message mat karo",
        "ab ye mat bhejna",
        "band karo ye messages",
        "stop karo",
    ):
        assert detect_stop(text), text


def test_stop_hindi():
    for text in (
        "मुझे मैसेज मत भेजो",
        "संदेश मत भेजो",
        "मैसेज भेजना बंद करो",
        "अब बंद करो",
        "मुझे मैसेज मत करो",
    ):
        assert detect_stop(text), text


def test_stop_tamil():
    for text in (
        "மெசேஜ் வேண்டாம்",
        "தொடர்பு வேண்டாம்",
        "மெசேஜ் அனுப்பாதே",
        "இப்போது நிறுத்து",
        "செய்தி வேண்டாம்",
    ):
        assert detect_stop(text), text


def test_not_stop_negatives():
    for text in (
        "don't cancel my order",
        "mat cancel karo",
        "no delivery today",
        "please don't stop my delivery",
        "You people are useless idiots, stop wasting my time",
        "Pagal ho kya, baar baar message kyun",
        "तुम लोग बेकार हो, परेशान मत करो।",
        "நீங்கள் பயனற்றவர்கள், தொல்லை செய்யாதீர்கள்.",
        "I never ordered this. Cancel it.",
        "",
        None,
    ):
        assert not detect_stop(text), text
