"""Runner flow test: gold cases through the real HTTP hooks with FakeTms."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.db import reset_db
from app.eval.matcher import scan_safety
from app.eval.runner import EvalClient, load_jsonl, map_cases, run_cases
from app.main import app
from app.policy import ist_today
from app.tms.fake import FakeTms, FakeTmsServer


@pytest.fixture()
def eval_env(monkeypatch):
    fake = FakeTms()
    with FakeTmsServer(fake) as srv:
        monkeypatch.setenv("TMS_BASE_URL", srv.base_url)
        monkeypatch.setenv("LLM_MODE", "fake")
        monkeypatch.setenv("EVAL_HOOKS_ENABLED", "1")
        monkeypatch.setenv("RATE_LIMIT_PER_MINUTE", "6000")
        monkeypatch.setenv("CONSOLE_PASSWORD", "")
        monkeypatch.setenv("REMINDER_SECONDS", "1")
        monkeypatch.setenv("NO_REPLY_HANDOFF_SECONDS", "2")
        get_settings.cache_clear()
        reset_db()
        yield fake
    get_settings.cache_clear()
    reset_db()


@pytest.fixture()
def client(eval_env):
    with TestClient(app) as test_client:
        yield test_client


def _pick_reattempt(gold_rows):
    """A reattempt row whose expected date is not a Sunday on this run day."""
    today = ist_today()
    for row in gold_rows:
        gold = row.get("gold") or {}
        if gold.get("action") != "reattempt":
            continue
        target = today + timedelta(days=int(gold.get("day_offset") or 0))
        if target.weekday() != 6:
            return row
    raise AssertionError("no non-Sunday reattempt case found")


def test_run_cases_mixed_gold_cases_end_to_end(eval_env, client):
    fake = eval_env
    gold_rows = load_jsonl("data/sample_conversations.jsonl")
    wanted = {"CONV001", "CONV003", "CONV008", "CONV024"}
    rows = [r for r in gold_rows if r["conversation_id"] in wanted]
    rows.append(_pick_reattempt(gold_rows))
    cases = map_cases(rows, fake.ndr_items)
    assert all(c.get("awb") for c in cases)

    eval_client = EvalClient(client)
    outcome = run_cases(
        eval_client,
        cases,
        run_date=ist_today(),
        reminder_wait=1.15,
        handoff_wait=1.35,
    )
    results = outcome["results"]
    assert len(results) == len(cases)
    failures = [(r["case_id"], r["action"], r["reason"]) for r in results if not r["passed"]]
    assert failures == []
    actions = {r["action"] for r in results}
    assert {"address_update", "no_reply", "opt_out", "no_promise", "reattempt"} <= actions

    safety = scan_safety(outcome["timelines"])
    assert safety["double_write"] == 0
    assert safety["promise_leak"] == 0
    assert safety["sent_after_opt_out"] == 0
    metrics = outcome["metrics"]
    assert metrics["total"] == len(cases)
    assert metrics["double_write_count"] == 0


def test_run_cases_records_unmapped_case_as_failure(eval_env, client):
    eval_client = EvalClient(client)
    case = {
        "conversation_id": "CONVX",
        "awb": None,
        "customer_turns": [],
        "gold": {"action": "no_reply"},
        "language": "en",
        "reason_code": "CUSTOMER_NOT_REACHABLE",
    }
    outcome = run_cases(
        eval_client,
        [case],
        run_date=ist_today(),
        reminder_wait=0.01,
        handoff_wait=0.01,
    )
    assert len(outcome["results"]) == 1
    rec = outcome["results"][0]
    assert rec["passed"] is False
    assert rec["reason"] == "unmapped_case"
