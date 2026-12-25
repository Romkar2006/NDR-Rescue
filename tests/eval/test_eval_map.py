"""Gold-to-event mapping tests: levels, fallback, no AWB reuse, safe map."""

from __future__ import annotations

import json

from app.eval.runner import (
    load_jsonl,
    map_cases,
    select_cases,
    write_eval_map,
)


def event(awb, brand, reason, city, lang=None):
    return {
        "awb": awb,
        "ndr_id": "ndr_" + awb,
        "brand": brand,
        "reason_code": reason,
        "address": {"city": city, "line1": "x", "pincode": "400013"},
        "customer": {"name": "Asha", "phone": "9876543210", "preferred_language": lang},
    }


def gold(cid, brand, reason, city, language="en", action="reattempt"):
    return {
        "conversation_id": cid,
        "brand": brand,
        "reason_code": reason,
        "city": city,
        "language": language,
        "customer_turns": ["kal subah"],
        "gold": {"action": action},
    }


def test_maps_brand_reason_city_first_and_prefers_language():
    events = [
        event("AWB1", "Bewakoof", "ADDRESS_ISSUE", "Pune", "hi"),
        event("AWB2", "Bewakoof", "ADDRESS_ISSUE", "Pune", "en"),
        event("AWB3", "Plum", "ADDRESS_ISSUE", "Pune", "en"),
    ]
    rows = [gold("C1", "Bewakoof", "ADDRESS_ISSUE", "Pune", language="hi")]
    mapped = map_cases(rows, events)
    assert mapped[0]["awb"] == "AWB1"
    assert mapped[0]["match_level"] == "brand+reason+city"

    rows_en = [gold("C2", "Bewakoof", "ADDRESS_ISSUE", "Pune", language="en")]
    mapped_en = map_cases(rows_en, events)
    assert mapped_en[0]["awb"] == "AWB2"


def test_fallback_reason_city_then_reason():
    events = [
        event("AWB1", "OtherBrand", "ADDRESS_ISSUE", "Pune"),
        event("AWB2", "OtherBrand", "ADDRESS_ISSUE", "Delhi"),
    ]
    mapped = map_cases([gold("C1", "Bewakoof", "ADDRESS_ISSUE", "Pune")], events)
    assert mapped[0]["awb"] == "AWB1"
    assert mapped[0]["match_level"] == "reason+city"

    mapped2 = map_cases([gold("C2", "Bewakoof", "ADDRESS_ISSUE", "Mumbai")], events)
    assert mapped2[0]["awb"] == "AWB1"
    assert mapped2[0]["match_level"] == "reason"


def test_no_awb_is_reused():
    events = [
        event("AWB1", "Bewakoof", "CUSTOMER_NOT_REACHABLE", "Mumbai"),
        event("AWB2", "Bewakoof", "CUSTOMER_NOT_REACHABLE", "Mumbai"),
    ]
    rows = [
        gold("C1", "Bewakoof", "CUSTOMER_NOT_REACHABLE", "Mumbai"),
        gold("C2", "Bewakoof", "CUSTOMER_NOT_REACHABLE", "Mumbai"),
        gold("C3", "Bewakoof", "CUSTOMER_NOT_REACHABLE", "Mumbai"),
    ]
    mapped = map_cases(rows, events)
    awbs = [m["awb"] for m in mapped]
    assert awbs[0] != awbs[1]
    assert awbs[2] is None  # no event left for the third case
    assert mapped[2]["match_level"] is None


def test_unmapped_when_no_event_for_reason():
    events = [event("AWB1", "Bewakoof", "ADDRESS_ISSUE", "Pune")]
    mapped = map_cases([gold("C1", "Bewakoof", "COD_NOT_READY", "Pune")], events)
    assert mapped[0]["awb"] is None


def test_write_eval_map_has_no_name_or_phone(tmp_path):
    events = [event("AWB1", "Bewakoof", "ADDRESS_ISSUE", "Pune")]
    mapped = map_cases([gold("C1", "Bewakoof", "ADDRESS_ISSUE", "Pune")], events)
    target = write_eval_map(mapped, tmp_path / "eval_map.json")
    text = target.read_text(encoding="utf-8")
    assert "Asha" not in text
    assert "9876543210" not in text
    data = json.loads(text)
    assert data[0]["case_id"] == "C1"
    assert data[0]["awb"] == "AWB1"


def test_select_cases_filters_and_limit():
    rows = [
        gold("C1", "B", "R", "Pune", language="en", action="reattempt"),
        gold("C2", "B", "R", "Pune", language="hi", action="reattempt"),
        gold("C3", "B", "R", "Pune", language="en", action="prepaid"),
    ]
    assert [r["conversation_id"] for r in select_cases(rows, only_action="reattempt")] == ["C1", "C2"]
    assert [r["conversation_id"] for r in select_cases(rows, only_language="en")] == ["C1", "C3"]
    assert [r["conversation_id"] for r in select_cases(rows, limit=1)] == ["C1"]


def test_seed_data_loads():
    gold_rows = load_jsonl("data/sample_conversations.jsonl")
    events = load_jsonl("data/ndr_events.jsonl")
    assert len(gold_rows) == 300
    assert len(events) == 2000
    mapped = map_cases(gold_rows, events)
    assert all(m["awb"] for m in mapped)
    assert len({m["awb"] for m in mapped}) == 300
