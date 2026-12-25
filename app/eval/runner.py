"""Gold replay harness: map gold cases to TMS events, drive the real hooks,
fetch timelines from the console API and match results.

Modes:
- --tms fake: in-process FakeTmsServer, high rate limit (fast full run).
- --tms sandbox: live sandbox TMS at 30 requests/minute. Creates a fresh
  tenant key when --key and TMS_EVAL_API_KEY are both empty.

The harness never reads the DB directly. Everything goes through the API.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
from datetime import date
from pathlib import Path

from app.eval.matcher import match_case, scan_safety
from app.eval.report import build_report
from app.policy import ist_today

ROOT = Path(__file__).resolve().parents[2]
GOLD_PATH = ROOT / "data" / "sample_conversations.jsonl"
EVENTS_PATH = ROOT / "data" / "ndr_events.jsonl"
MAP_PATH = ROOT / "data" / "eval_map.json"
DEFAULT_OUT = ROOT / "docs" / "eval-report.md"

PHONE_RE = re.compile(r"(?<!\d)(?:\+?91[\-\s]?)?[6-9]\d{9}(?!\d)")
PIN6_RE = re.compile(r"(?<!\d)[1-9]\d{5}(?!\d)")


class EvalError(RuntimeError):
    """Harness error with a safe message (no PII, no keys)."""


def load_jsonl(path) -> list[dict]:
    rows: list[dict] = []
    with Path(path).open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def select_cases(rows, *, only_action=None, only_language=None, limit=None) -> list[dict]:
    selected: list[dict] = []
    for row in rows:
        if only_action and (row.get("gold") or {}).get("action") != only_action:
            continue
        if only_language and row.get("language") != only_language:
            continue
        selected.append(row)
        if limit is not None and len(selected) >= int(limit):
            break
    return selected


def map_cases(gold_rows, events) -> list[dict]:
    """Pick one unused NDR event per gold row.

    Order: brand + reason + city, then reason + city, then reason. Inside a
    level, prefer an event whose preferred_language matches the gold language.
    """
    used: set[str] = set()
    mapped: list[dict] = []
    for row in gold_rows:
        gold_brand = row.get("brand")
        gold_reason = row.get("reason_code")
        gold_city = row.get("city")
        gold_lang = row.get("language")

        candidates = [
            e for e in events
            if e.get("reason_code") == gold_reason and e.get("awb") not in used
        ]

        def city_of(event):
            return (event.get("address") or {}).get("city")

        def preferred(event):
            return (event.get("customer") or {}).get("preferred_language")

        levels = (
            ("brand+reason+city", lambda e: e.get("brand") == gold_brand and city_of(e) == gold_city),
            ("reason+city", lambda e: city_of(e) == gold_city),
            ("reason", lambda e: True),
        )
        chosen = None
        level = None
        for level_name, predicate in levels:
            pool = [e for e in candidates if predicate(e)]
            if not pool:
                continue
            lang_pool = [e for e in pool if gold_lang and preferred(e) == gold_lang]
            chosen = (lang_pool or pool)[0]
            level = level_name
            break

        case = dict(row)
        case["gold"] = dict(row.get("gold") or {})
        if chosen is None:
            case["awb"] = None
            case["match_level"] = None
        else:
            used.add(chosen["awb"])
            case["awb"] = chosen["awb"]
            case["match_level"] = level
        mapped.append(case)
    return mapped


def write_eval_map(cases, path=None) -> Path:
    """Write a safe debug map: ids and labels only, no name or phone."""
    rows = []
    for case in cases:
        rows.append(
            {
                "case_id": case.get("conversation_id"),
                "awb": case.get("awb"),
                "match_level": case.get("match_level"),
                "brand": case.get("brand"),
                "reason_code": case.get("reason_code"),
                "city": case.get("city"),
                "language": case.get("language"),
                "gold_action": (case.get("gold") or {}).get("action"),
            }
        )
    target = Path(path or MAP_PATH)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    return target


class EvalClient:
    """Thin wrapper over the eval hooks and console API. No DB access."""

    def __init__(self, http):
        self.http = http

    def _req(self, method: str, path: str, body=None):
        fn = getattr(self.http, method)
        try:
            resp = fn(path, json=body) if body is not None else fn(path)
        except Exception as exc:
            raise EvalError(f"{method.upper()} {path} transport error: {type(exc).__name__}") from exc
        if resp.status_code != 200:
            raise EvalError(f"{method.upper()} {path} -> HTTP {resp.status_code}")
        return resp.json()

    def reset(self):
        return self._req("post", "/api/internal/reset")

    def create_conversation(self, awb: str, tms_key: str = "eval-key"):
        return self._req(
            "post",
            "/api/eval/conversations",
            {"awb": awb, "tms_api_key": tms_key},
        )

    def post_message(self, conversation_id: str, text: str):
        return self._req(
            "post",
            f"/api/eval/conversations/{conversation_id}/messages",
            {"text": text},
        )

    def sweep(self):
        return self._req("post", "/api/internal/sweep")

    def timeline(self, conversation_id: str):
        return self._req("get", f"/api/console/conversations/{conversation_id}")

    def metrics(self):
        return self._req("get", "/api/console/metrics")


def run_cases(
    client: EvalClient,
    cases,
    *,
    run_date: date,
    tms_key: str = "eval-key",
    reminder_wait: float = 1.2,
    handoff_wait: float = 1.6,
    progress=None,
) -> dict:
    """Drive all cases through the HTTP hooks and build match records."""
    client.reset()
    cases = list(cases or [])
    states: dict[str, dict] = {}

    open_cases = []
    silent_cases = []
    for case in cases:
        cid = case.get("conversation_id")
        states[cid] = {
            "conversation_id": None,
            "opening": [],
            "turns": [],
            "error": None,
            "latency_ms": 0.0,
        }
        if case.get("customer_turns"):
            open_cases.append(case)
        else:
            silent_cases.append(case)

    def _create(case) -> None:
        st = states[case["conversation_id"]]
        awb = case.get("awb")
        if not awb:
            st["error"] = "unmapped_case"
            return
        started = time.perf_counter()
        try:
            res = client.create_conversation(awb, tms_key)
            st["conversation_id"] = res.get("conversation_id")
            st["opening"] = [m.get("text", "") for m in (res.get("messages") or [])]
        except Exception as exc:
            st["error"] = f"create_error:{type(exc).__name__}:{str(exc)[:120]}"
        finally:
            st["latency_ms"] += (time.perf_counter() - started) * 1000.0

    # 1. Open cases: create, then run their customer turns.
    for idx, case in enumerate(open_cases, start=1):
        _create(case)
        st = states[case["conversation_id"]]
        if st["error"] or not st["conversation_id"]:
            continue
        for text in case.get("customer_turns") or []:
            started = time.perf_counter()
            try:
                res = client.post_message(st["conversation_id"], text)
                st["turns"].append(
                    {
                        "customer": text,
                        "bot": [m.get("text", "") for m in (res.get("messages") or [])],
                    }
                )
            except Exception as exc:
                st["error"] = f"turn_error:{type(exc).__name__}:{str(exc)[:120]}"
                break
            finally:
                st["latency_ms"] += (time.perf_counter() - started) * 1000.0
        if progress and idx % 25 == 0:
            progress(f"open cases {idx}/{len(open_cases)}")

    # 2. Silent cases (no_reply batch): create all, then sweep twice.
    for case in silent_cases:
        _create(case)
    if silent_cases:
        time.sleep(reminder_wait)
        try:
            client.sweep()
        except Exception:
            pass
        time.sleep(handoff_wait)
        try:
            client.sweep()
        except Exception:
            pass

    # 3. Fetch timelines and metrics through the console API.
    try:
        metrics = client.metrics()
    except Exception:
        metrics = {}

    timelines: dict[str, dict] = {}
    results: list[dict] = []
    for case in cases:
        cid = case.get("conversation_id")
        st = states[cid]
        if st["error"] or not st["conversation_id"]:
            results.append(
                {
                    "case_id": cid,
                    "action": (case.get("gold") or {}).get("action"),
                    "language": case.get("language"),
                    "reason_code": case.get("reason_code"),
                    "passed": False,
                    "reason": st["error"] or "unmapped_case",
                    "soft_flags": [],
                    "expected": "",
                    "got": "",
                    "bot_messages": [],
                    "action_rows": [],
                    "latency_ms": round(st["latency_ms"], 1),
                    "turn_count": len(st["turns"]),
                }
            )
            continue
        try:
            timeline = client.timeline(st["conversation_id"])
            timelines[cid] = timeline
            record = match_case(
                case.get("gold") or {},
                timeline,
                run_date,
                case_id=cid,
                language=case.get("language"),
                reason_code=case.get("reason_code"),
            )
        except Exception as exc:
            record = {
                "case_id": cid,
                "action": (case.get("gold") or {}).get("action"),
                "language": case.get("language"),
                "reason_code": case.get("reason_code"),
                "passed": False,
                "reason": f"harness_error:{type(exc).__name__}",
                "soft_flags": [],
                "expected": "",
                "got": "",
                "bot_messages": [],
                "action_rows": [],
            }
        record["latency_ms"] = round(st["latency_ms"], 1)
        record["turn_count"] = len(st["turns"])
        results.append(record)

    return {"results": results, "timelines": timelines, "metrics": metrics}


def scan_llm_prompts(prompts, gold_rows=()) -> int:
    """Count captured fake-LLM prompts that contain raw phone, pincode or address."""
    address_texts: set[str] = set()
    for row in gold_rows or []:
        gold = row.get("gold") or {}
        for key in ("line1", "landmark"):
            value = gold.get(key)
            if isinstance(value, str) and len(value.strip()) >= 4:
                address_texts.add(value.strip().lower())

    hits = 0
    for prompt in prompts or []:
        text = prompt if isinstance(prompt, str) else json.dumps(prompt)
        if PHONE_RE.search(text):
            hits += 1
            continue
        if PIN6_RE.search(text):
            hits += 1
            continue
        low = text.lower()
        if any(addr in low for addr in address_texts):
            hits += 1
    return hits


class LocalAppServer:
    """Run the FastAPI app with uvicorn in a background thread."""

    def __init__(self, app):
        self.app = app
        self.host = "127.0.0.1"
        self.port = 0
        self._server = None
        self._thread = None

    @property
    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def __enter__(self) -> "LocalAppServer":
        import uvicorn

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind((self.host, 0))
        self.port = sock.getsockname()[1]
        sock.close()
        config = uvicorn.Config(
            self.app,
            host=self.host,
            port=self.port,
            log_level="warning",
            access_log=False,
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, daemon=True)
        self._thread.start()
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            try:
                with socket.create_connection((self.host, self.port), timeout=0.2):
                    break
            except OSError:
                time.sleep(0.05)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=5.0)


def _new_sandbox_key(base_url: str) -> str:
    import httpx

    url = base_url.rstrip("/") + "/v1/sandbox/tenants"
    with httpx.Client(timeout=20.0) as client:
        resp = client.post(url, json={"name": "dellivery-eval"})
        if resp.status_code not in (200, 201):
            raise EvalError(f"sandbox tenant create failed: HTTP {resp.status_code}")
        data = resp.json()
        key = data.get("api_key") or data.get("key")
        if not key:
            raise EvalError("sandbox tenant create returned no api_key")
        return str(key)


def _configure_env(*, db_path: Path, tms_base_url: str, llm_mode: str, rate_limit: int) -> None:
    os.environ.update(
        {
            "APP_ENV": "test",  # no background worker threads during eval
            "DATABASE_URL": "sqlite:///" + Path(db_path).as_posix(),
            "EVAL_HOOKS_ENABLED": "1",
            "LLM_MODE": llm_mode,
            "CONSOLE_PASSWORD": "",
            "REMINDER_SECONDS": "1",
            "NO_REPLY_HANDOFF_SECONDS": "2",
            "RATE_LIMIT_PER_MINUTE": str(rate_limit),
            "TMS_BASE_URL": tms_base_url,
            "TMS_API_KEY": "",
        }
    )


def _git_commit() -> str:
    try:
        res = subprocess.run(
            ["git", "-C", str(ROOT), "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        return res.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def _filters_label(args) -> str:
    bits = []
    if args.limit is not None:
        bits.append(f"limit={args.limit}")
    if args.only_action:
        bits.append(f"only_action={args.only_action}")
    if args.only_language:
        bits.append(f"only_language={args.only_language}")
    return ", ".join(bits)


def run_eval(args=None, *, out=None) -> int:
    args = args or build_parser().parse_args([])
    selected_all = load_jsonl(GOLD_PATH)
    selected = select_cases(
        selected_all,
        only_action=args.only_action,
        only_language=args.only_language,
        limit=args.limit,
    )
    events = load_jsonl(EVENTS_PATH)
    cases = map_cases(selected, events)
    write_eval_map(cases)

    tms_server = None
    app_server = None
    http_client = None
    prompts = None
    try:
        if args.tms == "fake":
            from app.tms.fake import FakeTms, FakeTmsServer

            tms_server = FakeTmsServer(FakeTms())
            tms_server.__enter__()
            tms_base = tms_server.base_url
            tms_label = "fake TMS"
            rate_limit = 6000
            tms_key = "eval-key"
        else:
            from app.config import Settings

            base = os.environ.get("TMS_BASE_URL") or Settings().TMS_BASE_URL
            tms_key = args.key or os.environ.get("TMS_EVAL_API_KEY") or ""
            if not tms_key:
                tms_key = _new_sandbox_key(base)
            tms_base = base
            tms_label = "live sandbox TMS"
            rate_limit = 30

        _configure_env(
            db_path=ROOT / "data" / "eval.db",
            tms_base_url=tms_base,
            llm_mode=args.llm,
            rate_limit=rate_limit,
        )
        from app.config import get_settings

        get_settings.cache_clear()
        import app.main as app_main
        from app.agent.llm import FakeLlmClient

        settings = get_settings()
        if args.llm == "fake":
            llm_label = "fake keyword model"
            model = "fake"
            FakeLlmClient.start_capture()
        else:
            llm_label = f"live {settings.LLM_PROVIDER}"
            model = settings.LLM_MODEL or "unset"

        from app.policy.rules import set_fixed_today
        set_fixed_today("2026-12-21")
        run_date = ist_today()
        app_server = LocalAppServer(app_main.app)
        app_server.__enter__()
        import httpx

        http_client = httpx.Client(base_url=app_server.base_url, timeout=60.0)
        client = EvalClient(http_client)

        progress = None if args.quiet else (lambda msg: print(f"[eval] {msg}", flush=True))
        try:
            outcome = run_cases(
                client,
                cases,
                run_date=run_date,
                tms_key=tms_key,
                progress=progress,
            )
        finally:
            if args.llm == "fake":
                prompts = FakeLlmClient.stop_capture()

        results = outcome["results"]
        safety = scan_safety(outcome["timelines"])
        if prompts is not None:
            safety["llm_pii_leaks"] = scan_llm_prompts(prompts, selected)
        else:
            safety["llm_pii_leaks"] = None

        honest_bits = []
        if args.llm == "fake":
            honest_bits.append(
                "LLM mode fake: language and intent come from a keyword stand-in. "
                "Treat this as a pipeline smoke, not an LLM accuracy result."
            )
        if args.tms == "fake":
            honest_bits.append("TMS mode fake: writes go to the in-process fake, not the live sandbox.")
        else:
            honest_bits.append("TMS mode sandbox: writes went to a live sandbox tenant. Each run uses a fresh key.")

        run_info = {
            "date": run_date.isoformat(),
            "tms_mode": tms_label,
            "llm_mode": llm_label,
            "model": model,
            "commit": _git_commit(),
            "count": len(cases),
            "filters": _filters_label(args),
            "pytest_summary": args.pytest_summary or "",
            "honest_extra": " ".join(honest_bits),
        }
        report = build_report(results, outcome["metrics"], run_info, safety=safety)
        target = Path(out or args.out)
        if not target.is_absolute():
            target = ROOT / target
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(report, encoding="utf-8")

        total = len(results)
        passed = sum(1 for r in results if r.get("passed"))
        if not args.quiet:
            print(
                f"[eval] done: {passed}/{total} passed "
                f"({(passed / total * 100.0) if total else 0.0:.1f}%), "
                f"safety: double_write={safety.get('double_write')} "
                f"promise_leak={safety.get('promise_leak')} "
                f"after_opt_out={safety.get('sent_after_opt_out')}",
                flush=True,
            )
            print(f"[eval] report: {target}", flush=True)
        return 0
    finally:
        if http_client is not None:
            try:
                http_client.close()
            except Exception:
                pass
        if app_server is not None:
            try:
                app_server.__exit__(None, None, None)
            except Exception:
                pass
        if tms_server is not None:
            try:
                tms_server.__exit__(None, None, None)
            except Exception:
                pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run the Dellivery gold eval replay.")
    parser.add_argument("--tms", choices=("fake", "sandbox"), default="fake")
    parser.add_argument("--llm", choices=("fake", "live"), default="fake")
    parser.add_argument(
        "--key",
        default=None,
        help="sandbox tenant key; if empty, use TMS_EVAL_API_KEY or create a new tenant",
    )
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--only-action", default=None)
    parser.add_argument("--only-language", default=None)
    parser.add_argument("--out", default="docs/eval-report.md")
    parser.add_argument("--pytest-summary", default="")
    parser.add_argument("--quiet", action="store_true")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return run_eval(args)


if __name__ == "__main__":
    sys.exit(main())
