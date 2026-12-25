# Runbook

## Start

```bash
# Dev mode (with eval hooks and fake LLM)
EVAL_HOOKS_ENABLED=1 LLM_MODE=fake ./.venv/Scripts/uvicorn app.main:app --reload --port 8000

# Prod mode (live LLM, real TMS)
APP_ENV=prod TMS_API_KEY=<key> LLM_MODE=live LLM_API_KEY=<key> ./.venv/Scripts/uvicorn app.main:app --port 8000

# Docker
docker run -p 8000:8000 -v dellivery-data:/app/data dellivery-ndr
```

## Health check

```bash
curl http://localhost:8000/healthz
# Expected: {"ok": true}
```

## Console

Open http://localhost:8000/console. If CONSOLE_PASSWORD is set, use HTTP Basic (user: desk).

## Sweep (reminders + handoffs)

```bash
# Manual sweep (when EVAL_HOOKS_ENABLED=1)
curl -X POST http://localhost:8000/api/internal/sweep
# Returns: {"reminders": N, "handoffs": N, "sla_alerts": N}
```

## Reset DB (dev only)

```bash
curl -X POST http://localhost:8000/api/internal/reset
# Drops and recreates all tables
```

## Run eval

```bash
./.venv/Scripts/python scripts/run_eval.py --tms fake --llm fake --out docs/eval-report.md
```

## Run tests

```bash
EVAL_HOOKS_ENABLED=1 LLM_MODE=fake ./.venv/Scripts/python -m pytest -q
```

## Common issues

### Port already in use
```bash
# Windows
netstat -ano | findstr :8000
taskkill /PID <pid> /F
```

### DB locked
SQLite allows one writer. Stop other processes using the same DB file.

### Poller not running
Check TMS_API_KEY is set. Empty key = poller off. Check logs for "app started".

### Console not loading
Build the console first: `cd console && npm run build`. The dist/ folder must exist.

### LLM errors
Set LLM_MODE=fake for testing. For live mode, ensure LLM_API_KEY and LLM_MODEL are set.

## Logs

All logs are JSON to stdout. PII is redacted by PiiFilter. No secrets are logged.

## Backup

SQLite DB is at `./data/app.db`. Copy the file for backup. Mount a volume in Docker.
