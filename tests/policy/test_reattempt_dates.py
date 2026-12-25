from datetime import datetime
from zoneinfo import ZoneInfo

from app.policy.rules import ist_today, valid_reattempt_dates, validate_reattempt

IST = ZoneInfo("Asia/Kolkata")


def _now(y, m, d, hh=10, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=IST)


def test_today_and_next_three_days_allowed():
    now = _now(2026, 12, 21)  # Monday
    assert valid_reattempt_dates(now) == [
        "2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24",
    ]
    for day in ("2026-12-21", "2026-12-22", "2026-12-23", "2026-12-24"):
        res = validate_reattempt(day, "morning", now)
        assert res.ok and res.code == "ok", day


def test_day_four_rejected():
    res = validate_reattempt("2026-12-25", "morning", _now(2026, 12, 21))
    assert not res.ok
    assert res.code == "date_too_far"


def test_past_date_rejected():
    res = validate_reattempt("2026-12-20", "morning", _now(2026, 12, 21))
    assert not res.ok
    assert res.code == "date_past"


def test_sunday_rejected_and_skipped():
    now = _now(2026, 12, 26)  # Saturday
    assert valid_reattempt_dates(now) == ["2026-12-26", "2026-12-28", "2026-12-29"]
    res = validate_reattempt("2026-12-27", "morning", now)  # Sunday
    assert not res.ok
    assert res.code == "sunday"


def test_malformed_date_rejected():
    now = _now(2026, 12, 21)
    for bad in ("2026/12/22", "22-12-2026", "2026-13-40", "", None, 20261222):
        res = validate_reattempt(bad, "morning", now)
        assert not res.ok
        assert res.code == "bad_format", bad


def test_ist_midnight_is_not_yesterday():
    # 00:30 IST is 19:00 UTC on the day before. The date must be IST today.
    now = _now(2026, 12, 21, 0, 30)
    assert str(ist_today(now)) == "2026-12-21"
    assert validate_reattempt("2026-12-21", "morning", now).ok
    past = validate_reattempt("2026-12-20", "morning", now)
    assert not past.ok and past.code == "date_past"
