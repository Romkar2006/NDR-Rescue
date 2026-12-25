"""Report tests: every action row, no NaN, cost math, clusters, spot checks."""

from __future__ import annotations

from app.eval.report import build_report, pct
from app.eval.matcher import TMS_ACTIONS


def sample_results():
    results = []
    for idx, action in enumerate(
        ("reattempt", "address_update", "prepaid", "rto", "opt_out", "no_reply", "no_promise", "redirect", "close_politely")
    ):
        results.append(
            {
                "case_id": f"CONV{idx:03d}",
                "action": action,
                "language": ("en", "hi", "hinglish", "ta")[idx % 4],
                "reason_code": "CUSTOMER_NOT_REACHABLE",
                "passed": action != "rto",
                "reason": None if action != "rto" else "wrong_action",
                "soft_flags": [],
            }
        )
    return results


def sample_metrics():
    return {
        "rescued": 4,
        "cost_total_paise": 1200,
        "cost_per_rescue_paise": 300,
        "rescue_rate_percent": 80.0,
    }


def test_report_contains_every_action_row_and_cost_math():
    results = sample_results()
    report = build_report(
        results,
        sample_metrics(),
        {
            "date": "2026-12-25",
            "tms_mode": "fake TMS",
            "llm_mode": "fake keyword model",
            "model": "fake",
            "commit": "abc1234",
            "count": len(results),
            "filters": "limit=9",
        },
        safety={"double_write": 0, "promise_leak": 0, "sent_after_opt_out": 0, "llm_pii_leaks": 0},
    )
    assert "# Gold eval report" in report
    assert "fake TMS" in report
    assert "abc1234" in report
    # By action table has every action name.
    for action in (
        "reattempt", "address_update", "prepaid", "rto", "opt_out",
        "no_reply", "no_promise", "redirect", "close_politely",
    ):
        assert f"| {action} |" in report
    # Headline numbers: 8 of 9 passed; TMS-action pass 4 of 5.
    assert "Overall pass: 8/9 (88.9%)" in report
    assert "TMS-action pass: 4/5 (80.0%)" in report
    assert "Behaviour pass: 4/4 (100.0%)" in report
    # Safety counters all zero.
    assert "Double writes: 0" in report
    assert "Promise leaks: 0" in report
    assert "Messages after opt-out: 0" in report
    assert "Raw PII in captured LLM inputs: 0" in report
    # Cost math: 300 paise -> INR 3.00; 1200 paise -> INR 12.00.
    assert "INR 3.00" in report
    assert "INR 12.00" in report
    assert "Cost per rescue under INR 10: yes" in report
    # Failure cluster with owner.
    assert "| rto | wrong_action | 1 | Conversation agent |" in report
    # No NaN anywhere.
    assert "nan" not in report.lower()
    # Spot checks table has rows (9 cases -> 9 rows max).
    assert "Spot checks" in report
    assert "| CONV000 |" in report


def test_report_handles_no_failures_and_empty_input():
    results = [r for r in sample_results() if r["passed"]]
    report = build_report(results, sample_metrics(), {"tms_mode": "live sandbox TMS", "llm_mode": "live openai", "model": "m"})
    assert "No failures in this run." in report
    assert "nan" not in report.lower()

    empty = build_report([], {}, {})
    assert "Overall pass: 0/0 (0.0%)" in empty
    assert "nan" not in empty.lower()


def test_report_not_measured_pii_prompts():
    report = build_report(
        sample_results(),
        sample_metrics(),
        {"tms_mode": "live sandbox TMS", "llm_mode": "live openai"},
        safety={"double_write": 0, "promise_leak": 0, "sent_after_opt_out": 0, "llm_pii_leaks": None},
    )
    assert "not measured" in report


def test_pct_safe_on_zero_total():
    assert pct(0, 0) == "0.0%"
    assert pct(1, 2) == "50.0%"


def test_tms_actions_constant_is_complete():
    assert set(TMS_ACTIONS) == {"reattempt", "address_update", "prepaid", "rto", "opt_out"}
