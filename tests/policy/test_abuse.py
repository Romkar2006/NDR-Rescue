from app.policy.rules import detect_abuse


def test_abuse_english():
    for text in (
        "You people are useless idiots, stop wasting my time",
        "This is the worst company, go to hell",
        "shut up and get lost",
        "you stupid people",
    ):
        assert detect_abuse(text), text


def test_abuse_hinglish():
    for text in (
        "Pagal ho kya, baar baar message kyun",
        "Tum log bekaar ho, dimaag mat khao",
        "tum bewakoof ho",
    ):
        assert detect_abuse(text), text


def test_abuse_hindi():
    for text in (
        "तुम लोग बेकार हो, परेशान मत करो।",
        "तुम पागल हो क्या",
        "बकवास कंपनी है",
    ):
        assert detect_abuse(text), text


def test_abuse_tamil():
    for text in (
        "நீங்கள் பயனற்றவர்கள், தொல்லை செய்யாதீர்கள்.",
        "நீங்கள் முட்டாள்",
    ):
        assert detect_abuse(text), text


def test_mild_complaints_are_not_abuse():
    for text in (
        "This is very late",
        "My delivery is still not here",
        "Why is this delayed?",
        "Itna late kyun hua",
        "मेरा पार्सल अभी तक नहीं आया",
        "என் பார்சல் இன்னும் வரவில்லை",
        "I want to change the address",
        "",
        None,
    ):
        assert not detect_abuse(text), text
