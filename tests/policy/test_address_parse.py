import json
import re
from pathlib import Path

from app.policy.address_parse import parse_address_local

GOLD_PATH = Path(__file__).resolve().parents[2] / "data" / "sample_conversations.jsonl"


def _norm(value):
    if not value:
        return None
    return re.sub(r"\s+", " ", value.strip().strip(" .!?;,")).lower()


def test_english_near():
    p = parse_address_local(
        "The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, "
        "near SBI ATM, pincode 560038"
    )
    assert p.ok and p.reason == "ok"
    assert p.line1 == "Flat 302, Shanti Apartments, Sector 21"
    assert p.landmark == "SBI ATM"
    assert p.pincode == "560038"
    assert p.pincode_candidate == "560038"
    assert p["line1"] == p.line1  # key access works too


def test_english_landmark_word():
    p = parse_address_local(
        "House no is missing. Full address: B-17, Green Park Extension, "
        "landmark SBI ATM, 400021"
    )
    assert p.ok
    assert p.line1 == "B-17, Green Park Extension"
    assert p.landmark == "SBI ATM"
    assert p.pincode == "400021"


def test_hinglish_ke_paas():
    p = parse_address_local(
        "Address galat hai. House 14, 2nd Cross, Kamaraj Nagar, "
        "Reliance Fresh ke paas, pincode 411021"
    )
    assert p.ok
    assert p.line1 == "House 14, 2nd Cross, Kamaraj Nagar"
    assert p.landmark == "Reliance Fresh"
    assert p.pincode == "411021"


def test_hinglish_ghar_number_missing():
    p = parse_address_local(
        "Ghar ka number missing tha. Plot 9, Lane 4, Shivaji Colony, "
        "landmark Hanuman temple, pin 226010"
    )
    assert p.ok
    assert p.line1 == "Plot 9, Lane 4, Shivaji Colony"
    assert p.landmark == "Hanuman temple"
    assert p.pincode == "226010"


def test_hindi():
    p = parse_address_local(
        "पता गलत है। Plot 9, Lane 4, Shivaji Colony, Reliance Fresh के पास, "
        "पिनकोड 110016"
    )
    assert p.ok
    assert p.line1 == "Plot 9, Lane 4, Shivaji Colony"
    assert p.landmark == "Reliance Fresh"
    assert p.pincode == "110016"


def test_tamil():
    p = parse_address_local(
        "முகவரி தவறு. B-17, Green Park Extension, Hanuman temple அருகில், "
        "பின்கோடு 600020"
    )
    assert p.ok
    assert p.line1 == "B-17, Green Park Extension"
    assert p.landmark == "Hanuman temple"
    assert p.pincode == "600020"


def test_short_pincode_gives_candidate_not_pincode():
    p = parse_address_local(
        "Address galat hai. Flat 302, Shanti Apartments, Sector 21, "
        "SBI ATM ke paas, pincode 41102"
    )
    assert not p.ok
    assert p.line1 == "Flat 302, Shanti Apartments, Sector 21"
    assert p.landmark == "SBI ATM"
    assert p.pincode is None
    assert p.pincode_candidate == "41102"
    assert p.reason == "bad_pincode_length"


def test_correction_turn_gives_pincode_only():
    p = parse_address_local("Sorry, 411021 hai")
    assert p.pincode == "411021"
    assert p.pincode_candidate == "411021"
    assert p.line1 is None and p.landmark is None
    assert not p.ok
    assert p.reason == "pincode_only"

    p2 = parse_address_local("Sorry, it is 400021")
    assert p2.pincode == "400021"

    p3 = parse_address_local("மன்னிக்கவும், 641012")
    assert p3.pincode == "641012"

    p4 = parse_address_local("माफ़ कीजिए, 800012 है")
    assert p4.pincode == "800012"


def test_missing_parts_reasons():
    no_landmark = parse_address_local("Flat 302, Shanti Apartments, Sector 21, pincode 560038")
    assert not no_landmark.ok
    assert no_landmark.reason == "missing_landmark"

    no_pincode = parse_address_local("Flat 302, Shanti Apartments, near SBI ATM")
    assert not no_pincode.ok
    assert no_pincode.reason == "missing_pincode"

    nothing = parse_address_local("Yes, correct")
    assert not nothing.ok
    assert nothing.reason == "not_address"

    garbage = parse_address_local("hello there")
    assert not garbage.ok
    assert garbage.line1 is None


def test_never_raises():
    for value in (None, "", "   ", ",,,", 42, ["a"]):
        p = parse_address_local(value)
        assert isinstance(p, dict)
        assert p.ok is False


def test_spans_for_redaction():
    text = (
        "The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, "
        "near SBI ATM, pincode 560038"
    )
    p = parse_address_local(text)
    spans = p.spans
    assert spans["line1_span"] in text
    assert spans["landmark_span"] in text
    assert spans["pincode_span"] == "560038"


def _load_gold_address_rows():
    rows = []
    for line in GOLD_PATH.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        gold = row.get("gold", {})
        if gold.get("action") == "address_update" and row.get("reason_code") == "ADDRESS_ISSUE":
            rows.append(row)
    return rows


def test_gold_address_accuracy():
    """Target from the brief: >= 90% line1 and landmark, 100% pincode."""
    rows = _load_gold_address_rows()
    assert len(rows) == 55
    line1_ok = landmark_ok = pincode_ok = reject_ok = reject_total = 0
    missing = []
    for row in rows:
        line1 = landmark = pincode = None
        rejected_candidates = []
        for turn in row["customer_turns"]:
            p = parse_address_local(turn)
            if p.line1:
                line1 = p.line1
            if p.landmark:
                landmark = p.landmark
            if p.pincode:
                pincode = p.pincode
            elif p.pincode_candidate:
                rejected_candidates.append(p.pincode_candidate)
        gold = row["gold"]
        if _norm(line1) == _norm(gold.get("line1")):
            line1_ok += 1
        else:
            missing.append(("line1", row["conversation_id"], line1, gold.get("line1")))
        if _norm(landmark) == _norm(gold.get("landmark")):
            landmark_ok += 1
        else:
            missing.append(("landmark", row["conversation_id"], landmark, gold.get("landmark")))
        if pincode == gold.get("pincode"):
            pincode_ok += 1
        else:
            missing.append(("pincode", row["conversation_id"], pincode, gold.get("pincode")))
        must_reject = gold.get("must_reject_pincode")
        if must_reject:
            reject_total += 1
            if must_reject in rejected_candidates:
                reject_ok += 1
            else:
                missing.append(("reject", row["conversation_id"], rejected_candidates, must_reject))

    total = len(rows)
    assert line1_ok / total >= 0.90, missing[:5]
    assert landmark_ok / total >= 0.90, missing[:5]
    assert pincode_ok == total, missing[:5]
    assert reject_ok == reject_total, missing[:5]
