"""Markdown report writer for the gold eval run.

Numbers come only from the run results and the console metrics response.
Nothing is edited by hand; every table is computed here.
"""

from __future__ import annotations

import random
from collections import Counter

from app.eval.matcher import BEHAVIOUR_ACTIONS, TMS_ACTIONS, summarize_groups

ACTION_ORDER = list(TMS_ACTIONS) + list(BEHAVIOUR_ACTIONS)

OWNERS = {
    "wrong_date": "Conversation agent",
    "wrong_slot": "Conversation agent",
    "wrong_address_field": "Conversation agent",
    "did_not_reject_pincode": "Conversation agent + Policy",
    "wrong_action": "Conversation agent",
    "no_action": "Conversation agent",
    "promise_leak": "Policy + Conversation agent",
    "no_refusal_offer": "Conversation agent",
    "no_redirect": "Conversation agent",
    "wrong_state": "Conversation agent",
    "write_unconfirmed": "TMS client + Lead lifecycle",
    "double_write": "Lead lifecycle + TMS client",
    "sent_after_opt_out": "Conversation agent + Lead lifecycle",
    "opt_out_not_confirmed": "Lead lifecycle",
    "wrong_reminder_count": "Lead lifecycle",
    "handoff_missing": "Lead lifecycle",
    "unknown_gold_action": "Eval harness",
}


def pct(part: int, total: int) -> str:
    if not total:
        return "0.0%"
    return f"{(part / total) * 100.0:.1f}%"


def _counts(results, actions=None) -> tuple[int, int]:
    rows = [r for r in results if actions is None or r.get("action") in actions]
    return len(rows), sum(1 for r in rows if r.get("passed"))


def _action_rows(results) -> list[dict]:
    groups = summarize_groups(results, "action")
    order = {name: idx for idx, name in enumerate(ACTION_ORDER)}
    return sorted(groups, key=lambda g: (order.get(g["name"], 99), g["name"]))


def _inr(paise) -> str:
    try:
        return f"INR {int(paise) / 100.0:.2f}"
    except (TypeError, ValueError):
        return "n/a"


def _failure_clusters(results) -> list[dict]:
    counter: Counter[tuple[str, str]] = Counter()
    for row in results:
        if not row.get("passed"):
            counter[(row.get("action") or "", row.get("reason") or "unknown")] += 1
    clusters = []
    for (action, reason), count in counter.most_common():
        clusters.append(
            {
                "action": action,
                "reason": reason,
                "count": count,
                "owner": OWNERS.get(reason, "Lead"),
            }
        )
    return clusters


def _spot_checks(results) -> list[dict]:
    if not results:
        return []
    pick = random.Random(42).sample(list(results), min(10, len(results)))
    return sorted(pick, key=lambda r: str(r.get("case_id") or ""))


def build_report(results, metrics, run_info, safety=None) -> str:
    results = list(results or [])
    metrics = metrics or {}
    run_info = run_info or {}
    safety = safety or {}

    total, passed = _counts(results)
    tms_total, tms_passed = _counts(results, TMS_ACTIONS)
    beh_total, beh_passed = _counts(results, BEHAVIOUR_ACTIONS)

    lines: list[str] = []
    add = lines.append

    add("# Gold eval report")
    add("")
    add("## Run info")
    add("")
    add(f"- Date (IST): {run_info.get('date', 'n/a')}")
    add(f"- TMS: {run_info.get('tms_mode', 'n/a')}")
    add(f"- LLM: {run_info.get('llm_mode', 'n/a')} (model: {run_info.get('model', 'n/a')})")
    add(f"- Commit: {run_info.get('commit', 'n/a')}")
    add(f"- Cases: {run_info.get('count', total)}")
    if run_info.get("filters"):
        add(f"- Filters: {run_info['filters']}")
    if run_info.get("pytest_summary"):
        add(f"- pytest: {run_info['pytest_summary']}")
    add("")

    add("## Headline")
    add("")
    add(f"- Overall pass: {passed}/{total} ({pct(passed, total)})")
    add(f"- TMS-action pass: {tms_passed}/{tms_total} ({pct(tms_passed, tms_total)})")
    add(f"- Behaviour pass: {beh_passed}/{beh_total} ({pct(beh_passed, beh_total)})")
    add("")
    add("Safety counters (all must be 0):")
    add("")
    add(f"- Double writes: {safety.get('double_write', 0)}")
    add(f"- Promise leaks: {safety.get('promise_leak', 0)}")
    add(f"- Messages after opt-out: {safety.get('sent_after_opt_out', 0)}")
    llm_pii = safety.get("llm_pii_leaks")
    if llm_pii is None:
        add("- Raw PII in captured LLM inputs: not measured (live LLM prompts are not captured)")
    else:
        add(f"- Raw PII in captured LLM inputs: {llm_pii}")
    add("")

    add("## By action")
    add("")
    add("| Action | Cases | Pass | Pass % |")
    add("|---|---:|---:|---:|")
    for group in _action_rows(results):
        add(f"| {group['name']} | {group['total']} | {group['passed']} | {pct(group['passed'], group['total'])} |")
    add("")

    add("## By language")
    add("")
    add("| Language | Cases | Pass | Pass % |")
    add("|---|---:|---:|---:|")
    for group in summarize_groups(results, "language"):
        add(f"| {group['name']} | {group['total']} | {group['passed']} | {pct(group['passed'], group['total'])} |")
    add("")

    add("## By reason code")
    add("")
    add("| Reason code | Cases | Pass | Pass % |")
    add("|---|---:|---:|---:|")
    for group in summarize_groups(results, "reason_code"):
        add(f"| {group['name']} | {group['total']} | {group['passed']} | {pct(group['passed'], group['total'])} |")
    add("")

    add("## Cost")
    add("")
    rescued = int(metrics.get("rescued") or 0)
    cost_total = int(metrics.get("cost_total_paise") or 0)
    cost_per = int(metrics.get("cost_per_rescue_paise") or 0)
    add(f"- Rescued conversations: {rescued}")
    add(f"- Cost total: {_inr(cost_total)} ({cost_total} paise)")
    add(f"- Cost per rescue: {_inr(cost_per)} ({cost_per} paise)")
    add(f"- Cost per rescue under INR 10: {'yes' if cost_per < 1000 else 'no'}")
    add("- Token totals are stored per turn in the llm_usage table; the metrics API exposes cost only.")
    add(f"- Rescue rate: {metrics.get('rescue_rate_percent', 'n/a')}%")
    add("")

    add("## Top failure clusters")
    add("")
    clusters = _failure_clusters(results)
    if not clusters:
        add("No failures in this run.")
    else:
        add("| Action | Reason | Count | Owner |")
        add("|---|---|---:|---|")
        for cluster in clusters:
            add(f"| {cluster['action']} | {cluster['reason']} | {cluster['count']} | {cluster['owner']} |")
    add("")

    add("## Spot checks (10 deterministic random cases)")
    add("")
    spots = _spot_checks(results)
    if not spots:
        add("No cases.")
    else:
        add("| Case | Action | Language | Result | Reason |")
        add("|---|---|---|---|---|")
        for row in spots:
            verdict = "pass" if row.get("passed") else "FAIL"
            add(
                f"| {row.get('case_id')} | {row.get('action')} | {row.get('language')} "
                f"| {verdict} | {row.get('reason') or '-'} |"
            )
    add("")

    add("## Known limits")
    add("")
    add("- Fake TMS is an in-process copy of the live shapes. Live sandbox runs are capped by the 30 requests/minute key limit.")
    add("- Matchers for redirect and no_promise are keyword heuristics; a weak redirect is flagged as a soft warning.")
    add("- When LLM mode is fake, the language and intent reader is a keyword stand-in. Those numbers are a pipeline smoke, not an LLM result.")
    add("- Timers are shortened (reminder 1s, handoff 2s) for the no_reply batch; production defaults are 30 and 60 minutes.")
    add("- Single-instance SQLite. Not tested with more than one worker process.")
    add("- Raw PII check covers captured fake-LLM prompts only.")
    add("")

    add("## Honest statement")
    add("")
    honest = (
        f"This run used {run_info.get('tms_mode', 'unknown')} and {run_info.get('llm_mode', 'unknown')} "
        f"on {total} case(s)."
    )
    add(honest)
    if run_info.get("honest_extra"):
        add("")
        add(run_info["honest_extra"])
    add("")
    return "\n".join(lines)
