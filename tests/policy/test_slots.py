from datetime import datetime
from zoneinfo import ZoneInfo

from app.policy.rules import REATTEMPT_SLOTS, validate_reattempt

IST = ZoneInfo("Asia/Kolkata")
NOW = datetime(2026, 12, 21, 10, 0, tzinfo=IST)


def test_three_slots_allowed():
    assert REATTEMPT_SLOTS == ("morning", "afternoon", "evening")
    for slot in REATTEMPT_SLOTS:
        res = validate_reattempt("2026-12-22", slot, NOW)
        assert res.ok and res.code == "ok"


def test_other_slots_rejected():
    for slot in ("night", "Morning", "", None, "noon", "evening "):
        res = validate_reattempt("2026-12-22", slot, NOW)
        assert not res.ok
        assert res.code == "bad_slot", slot
