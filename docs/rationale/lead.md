# Lead rationale (S0 freeze)

## What this area does

The Lead owns the seams: config, DB, models, the FastAPI entry point,
the two exact eval hooks, the lifecycle module, and merges. S0 makes the
repo runnable so parallel agents can land their own modules without
collisions.

## Why this design

- **`app/config.py` is the only env reader.** One place to see every
  setting. Tests set env before import; `get_settings()` is cached and can
  be cleared. Env values can never drift into other modules.
- **`EVAL_HOOKS_ENABLED` is a string, not a bool.** The brief says hooks
  turn on when the value is exactly `"1"`. A string check is literal and
  cannot be tricked by `"true"` or `"yes"`.
- **The hooks router is always mounted; each route checks the flag.** No
  route table rebuild at runtime. With the flag off, all four routes
  answer 404.
- **TMS, policy, and agent imports inside functions.** Those modules are
  owned by other agents and land later. The app still starts today.
- **`main.py` includes optional routers when their modules exist.** No
  edit to `main.py` is needed when the console or webhook module lands.
- **Timestamps are UTC ISO strings.** Simple to debug in SQLite, and the
  contract asks for it. Business code converts to IST.
- **The PII log filter calls `policy.pii.redact_for_log` when it exists.**
  Every log record passes through one filter. The guard is removed in S1.
- **One lock per conversation id.** The eval hook, the demo chat, and the
  worker share the same lock map, so one chat is never handled twice at
  once.
- **`build_agent_context` uses `masked_text` for history.** Raw text stays
  in the DB for the desk UI. The LLM only sees masked text.

## Trade-offs

- `create_conversation`, `deliver_opening`, `post_customer_message`, and
  `sweep` raise `NotImplementedError` in S0. They depend on exact TMS
  shipment field names in `docs/tms-notes.md` (Agent 01, day 1). Guessing
  fields now would create silent bugs. They land in S2.
- `takeover` accepts `desk_name` but the schema has no desk column. The
  name goes to the audit log only. If the desk trail is needed, add a
  column with the Lead in S2.
- The worker thread starts in `dev`/`prod` and not in tests. In S0 it logs
  an error each cycle because `sweep` is not implemented yet. It does not
  crash the app.

## How it is tested

- `tests/test_smoke.py`: `/healthz` returns 200 and `{"ok": true}`; all
  six tables exist.
- `tests/test_hooks_contract.py`: all four routes return 404 with the flag
  off; with the flag on, bad bodies give 422 and the reset route works.
- Manual boot check: `uvicorn app.main:app` starts, `/healthz` is 200,
  hooks are 404 with the flag off.

## Open items for the owner

- Create the public GitHub repo when the brief unlocks, then
  `git remote add origin <url>`. No remote exists yet, so the fetch step
  of the pre-commit check is skipped until then.
- Python here is 3.14.3, not 3.12 as the contract says. All tests pass on
  3.14. Decide before deploy: pin the Docker image to `python:3.12-slim`
  (contract) or move the contract to 3.14.
