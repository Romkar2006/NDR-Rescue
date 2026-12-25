# Dellivery NDR Rescue

An AI agent that contacts customers on failed deliveries, resolves non-delivery reports (NDR) via WhatsApp-style chat, and writes confirmed actions back to the TMS. Target: 90%+ TMS-action success, zero double writes, zero PII leaks.

## 3-line summary

- NDR rescue bot: FastAPI backend + React console, SQLite storage, fake/live TMS client.
- Supports reattempt, address update, prepaid, RTO, opt-out across 4 languages (en, hi, hinglish, ta).
- Safety: per-AWB locks, idempotency keys, read-back verification, PII redaction, promise guards.

## Run in 10 minutes

```bash
# 1. Create virtual env and install deps
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt   # Windows
# .venv/bin/pip install -r requirements.txt      # Linux/Mac

# 2. Copy seed data (already in data/)
# data/ndr_events.jsonl and data/sample_conversations.jsonl are included

# 3. Set env vars (optional: leave empty for dev mode)
export LLM_MODE=fake
export EVAL_HOOKS_ENABLED=1

# 4. Build console
cd console && npm install && npm run build && cd ..

# 5. Run
.venv/Scripts/uvicorn app.main:app --reload --port 8000   # Windows
# .venv/bin/uvicorn app.main:app --reload --port 8000      # Linux/Mac

# 6. Open http://localhost:8000/console  and  http://localhost:8000/healthz
```

### Docker (one command)

```bash
docker build -t dellivery-ndr .
docker run -p 8000:8000 -v dellivery-data:/app/data dellivery-ndr
```

## Test commands

```bash
# Full test suite (249 tests)
EVAL_HOOKS_ENABLED=1 LLM_MODE=fake ./.venv/Scripts/python -m pytest -q

# Gold eval (300 cases, fake TMS + fake LLM)
./.venv/Scripts/python scripts/run_eval.py --tms fake --llm fake --out docs/eval-report.md

# Sandbox probe (live TMS, needs TMS_API_KEY)
./.venv/Scripts/python scripts/probe_sandbox.py
```

## Env table

| Var | Default | Meaning |
|---|---|---|
| APP_ENV | dev | dev or prod |
| DATABASE_URL | sqlite:///./data/app.db | DB location |
| TMS_BASE_URL | https://d2fx6o52qv8n2b.cloudfront.net | TMS sandbox |
| TMS_API_KEY | empty | Tenant key; empty = poller off |
| EVAL_HOOKS_ENABLED | 0 | 1 turns on eval hooks and test routes |
| LLM_MODE | live | live or fake |
| LLM_PROVIDER | openai | openai or anthropic |
| LLM_API_KEY | empty | Provider key |
| LLM_MODEL | empty | Model name |
| LLM_BASE_URL | empty | OpenAI-compatible base URL |
| LLM_TIMEOUT_SECONDS | 20 | Per-call limit |
| RATE_LIMIT_PER_MINUTE | 30 | Per TMS key cap |
| POLL_INTERVAL_SECONDS | 20 | NDR poll timer |
| SWEEP_INTERVAL_SECONDS | 30 | Reminder/SLA sweep timer |
| REMINDER_SECONDS | 1800 | Wait before one reminder |
| NO_REPLY_HANDOFF_SECONDS | 3600 | Wait before no-reply handoff |
| RTO_WINDOW_HOURS | 24 | RTO deadline computation |
| LLM_INPUT_COST_PAISE_PER_1K | 5 | Cost model |
| LLM_OUTPUT_COST_PAISE_PER_1K | 15 | Cost model |
| CONSOLE_PASSWORD | empty | HTTP Basic password; empty = open (dev) |
| LOG_LEVEL | INFO | Log level |

## Architecture

See [ARCHITECTURE.md](ARCHITECTURE.md) for diagram, data model, flow, trade-offs, failure behavior.

## Demo

- Console: http://localhost:8000/console
- Health: http://localhost:8000/healthz
- Eval report: [docs/eval-report.md](docs/eval-report.md)
- Chaos report: [docs/chaos-report.md](docs/chaos-report.md)
- Walkthrough: [docs/WALKTHROUGH.md](docs/WALKTHROUGH.md)

## Eval results (fake TMS, fake LLM)

- 300/300 pass (100.0%)
- TMS-action: 224/224 (100.0%)
- Behaviour: 76/76 (100.0%)
- Safety: double_write=0, promise_leak=0, after_opt_out=0, llm_pii_leaks=0
- Cost per rescue: INR 0.02

## Sandbox probe (live TMS)

- 8/10 pass. See [docs/eval-report-sandbox-probe.md](docs/eval-report-sandbox-probe.md).
