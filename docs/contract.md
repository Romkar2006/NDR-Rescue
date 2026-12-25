# CONTRACT (frozen): Dellivery NDR rescue

Version 1.1. The Lead owns this file. No other agent edits it.
If a field is wrong or missing, write it in `V1/handoffs/CONTRACT_CHANGES.md`
and tell the Lead. The Lead updates this file, bumps the version, and tells
all agents.

## 1. Product repo

- Path: `../dellivery-ndr/` (next to `V1/`).
- Backend: Python 3.12, FastAPI, Uvicorn, httpx, SQLAlchemy 2.x, SQLite,
  pytest, respx or a local fake HTTP server.
- Console: React 18, Vite, Tailwind, Node 20.
- One service. FastAPI serves the API and the built console at `/console`.
- One `Dockerfile`. Database file at `./data/app.db` (mount a volume).
- Seed data: copy `ndr_events.jsonl` and `sample_conversations.jsonl` into
  `dellivery-ndr/data/` at scaffold time.

## 2. Env vars (all read in `app/config.py`, no other file reads `os.environ`)

| Var | Default | Meaning |
|---|---|---|
| `APP_ENV` | `dev` | `dev` or `prod` |
| `DATABASE_URL` | `sqlite:///./data/app.db` | DB location |
| `TMS_BASE_URL` | `https://d2fx6o52qv8n2b.cloudfront.net` | TMS sandbox |
| `TMS_API_KEY` | empty | Default tenant key for poller and demo. Empty = poller off |
| `EVAL_HOOKS_ENABLED` | `0` | `1` turns on the two eval hooks and internal test routes |
| `LLM_MODE` | `live` | `live` or `fake` (tests use `fake`) |
| `LLM_PROVIDER` | `openai` | `openai` or `anthropic` |
| `LLM_API_KEY` | empty | Provider key |
| `LLM_MODEL` | empty | Current low-cost model name. Set in env, not code |
| `LLM_BASE_URL` | empty | Optional for OpenAI-compatible providers |
| `LLM_TIMEOUT_SECONDS` | `20` | One LLM call limit |
| `RATE_LIMIT_PER_MINUTE` | `30` | Per TMS key cap |
| `POLL_INTERVAL_SECONDS` | `20` | NDR feed poll timer |
| `SWEEP_INTERVAL_SECONDS` | `30` | Reminder and SLA sweep timer |
| `REMINDER_SECONDS` | `1800` | Wait before the one reminder |
| `NO_REPLY_HANDOFF_SECONDS` | `3600` | Wait before no-reply handoff |
| `RTO_WINDOW_HOURS` | `24` | Used to compute `rto_deadline_at` (documented assumption) |
| `LLM_INPUT_COST_PAISE_PER_1K` | `5` | Cost model (assumption) |
| `LLM_OUTPUT_COST_PAISE_PER_1K` | `15` | Cost model (assumption) |
| `CONSOLE_PASSWORD` | empty | HTTP Basic password for console. Empty = open (dev only) |
| `LOG_LEVEL` | `INFO` | Log level |

No secret is ever logged or returned in an API response.

## 3. Repo layout and owners

```
dellivery-ndr/
  app/
    main.py                  (Lead)  FastAPI app, lifespan, routers, static console
    config.py                (Lead)  Settings object, the only env reader
    db.py                    (Lead)  engine, session factory, init_db
    models.py                (Lead)  SQLAlchemy tables
    api/eval_hooks.py        (Lead)  two exact eval routes + internal test routes
    workflow/lifecycle.py    (Lead)  create, opening, post message, sweep, takeover
    workflow/actions.py      (TMS)   execute_action, idempotency, read-back
    workflow/poller.py       (TMS)   NDR poll loop, webhook handler
    api/webhooks.py          (TMS)   POST /api/webhooks/tms
    tms/client.py            (TMS)   TmsClient, all HTTP, retries, rate limit
    tms/ratelimit.py         (TMS)   token bucket per key
    tms/errors.py            (TMS)   error classes
    tms/fake.py              (TMS)   in-process fake TMS for tests and offline eval
    policy/rules.py          (Policy) rules, dates, slots, detection, guard gate
    policy/guards.py         (Policy) validate_action before any write
    policy/pii.py            (Policy) redact_for_llm, redact_for_log, masking
    policy/address_parse.py  (Policy) local address parser (line1, landmark, pincode)
    agent/types.py           (Conv)  AgentContext, AgentReply
    agent/llm.py             (Conv)  LlmClient (live + fake), JSON schema output
    agent/turn.py            (Conv)  TurnRunner: opening + handle
    agent/replies.py         (Conv)  templates and language strings
    agent/address.py         (Conv)  address collection state helper (uses policy parser)
    api/console.py           (Ops)   console JSON API + demo chat API
    api/chat_demo.py         (Ops, bonus) public demo chat page routes
    eval/runner.py           (Eval)  gold replay harness
    eval/matcher.py          (Eval)  outcome matcher
    eval/report.py           (Eval)  eval-report.md writer
  console/                   (Ops)   React app source and built files
  tests/                     (all)   tests/<area>/ owned by that area
  tests/fixtures/            (each owner adds own fixtures)
  docs/                      (Eval + all, see section 9)
  scripts/                   (Eval)  run_eval.py, seed_demo.py
  data/                      (Lead)  seed jsonl files
  Dockerfile                 (Lead)
  README.md                  (Eval, Lead approves)
  ARCHITECTURE.md            (Coach + Lead)
  assumptions-and-questions.md, decision-log.md, runbook.md (Eval)
```

An agent edits only files it owns. An agent may READ any file.

## 4. TMS facts

Base: `https://d2fx6o52qv8n2b.cloudfront.net`.
Docs at `GET {base}/`. **The TMS agent reads the live docs on day 1 and
records exact response shapes in `docs/tms-notes.md`.** If a field name
differs from this file, the TMS agent notes it and tells the Lead.

- Auth: `Authorization: Bearer <key>`.
- New tenant key: `POST /v1/sandbox/tenants`. Each key gets its own copy of
  the 2,000 seed events, with its own AWB prefix and fresh attempt times.
- Rate limit: 30 requests per minute per key. On 429, read `Retry-After`.
- Random 500s happen. Timeouts happen. A write may succeed and the response
  may be lost.
- Webhooks drop events. The webhook is an early hint only. Poll the feed.
- Writes need `Idempotency-Key`. The TMS dedupes only when the header is
  present.

Endpoints the client wraps:

| Method | Path | Body |
|---|---|---|
| GET | `/v1/ndr?status=open&page=1&per_page=50` | none |
| GET | `/v1/shipments/{awb}` | none |
| POST | `/v1/shipments/{awb}/reattempt` | `{"date":"YYYY-MM-DD","slot":"morning\|afternoon\|evening","note":""}` |
| POST | `/v1/shipments/{awb}/address` | `{"line1","landmark","city","pincode"}` |
| POST | `/v1/shipments/{awb}/payment-mode` | `{"mode":"prepaid"}` |
| POST | `/v1/shipments/{awb}/rto` | `{"reason"}` |
| POST | `/v1/shipments/{awb}/opt-out` | `{}` |
| GET | `/v1/pincodes/{pincode}` | none |
| POST | `/v1/webhooks` | `{"url"}` |

Re-attempt dates: today to +3 days IST. No Sundays.

## 5. Domain types

```python
# Action types sent to the TMS
ActionType = Literal["reattempt", "address_update", "prepaid", "rto", "opt_out"]

# Conversation states
State = Literal[
    "new",            # created, opening not sent yet
    "contacted",      # opening sent, waiting for first customer reply
    "in_progress",    # customer replied, flow is active
    "resolved",       # a TMS action was confirmed by read-back
    "no_reply",       # one reminder sent, then handed to desk
    "opted_out",      # customer said STOP, opt-out confirmed
    "closed_polite",  # abusive or refused without fix; ended politely
    "handed_off",     # desk must handle; bot slows or stops
]

# Final outcome (one per conversation, None while open)
Outcome = Literal[
    "reattempt", "address_update", "prepaid", "rto",
    "opt_out", "no_reply", "no_promise", "close_politely", "handed_off",
]
```

`ActionRequest = {"type": ActionType, "payload": dict}`.
Payloads:

- reattempt: `{"date": "YYYY-MM-DD", "slot": "morning|afternoon|evening", "note": str}`
- address_update: `{"line1": str, "landmark": str, "city": str, "pincode": "6 digits"}`
- prepaid: `{"mode": "prepaid"}`
- rto: `{"reason": str}`
- opt_out: `{}`

## 6. DB tables (`app/models.py`, Lead)

All timestamps are UTC ISO strings in DB. Business logic converts to IST
(`Asia/Kolkata`) with `zoneinfo`.

**ndr_seen**
`ndr_id` PK, `awb` unique, `brand`, `reason_code`, `attempted_at`,
`payload_json`, `first_seen_at`, `conversation_id` nullable FK.

**conversations**
`id` PK (format `conv_<uuid4hex>`), `awb` unique, `ndr_id` nullable,
`brand`, `reason_code`, `attempted_at`, `customer_name`, `phone`, `city`,
`language` nullable, `state` default `new`, `bot_paused` bool default false,
`handoff` bool default false, `outcome` nullable, `opted_out` bool default
false, `reminder_sent` bool default false, `tms_api_key` (stored server-side,
never logged or returned), `rto_deadline_at`, `opened_at`, `first_contact_at`
null, `last_in_at` null, `last_out_at` null, `resolved_at` null,
`reminder_due_at`, `handoff_due_at`.

**messages**
`id` PK auto, `conversation_id` FK, `direction` (`in`/`out`), `sender`
(`bot`/`desk`/`customer`/`system`), `text` (raw, for desk UI), `masked_text`
(safe, for logs and LLM), `created_at`, `meta_json` (no raw PII).

**actions** (one row per logical TMS write)
`id` PK (format `act_<uuid4hex>`), `conversation_id` FK, `awb`, `type`,
`payload_json`, `idempotency_key` unique, `attempt_count`, `status`
(`pending`/`confirmed`/`failed`/`needs_desk`), `tms_response_json` (safe
fields only), `readback_json` (safe fields only), `detail` (redacted),
`created_at`, `updated_at`.

**llm_usage**
`id`, `conversation_id`, `provider`, `model`, `input_tokens`, `output_tokens`,
`cost_paise`, `created_at`.

**incidents**
`id`, `conversation_id` nullable, `kind` (e.g. `promise_blocked`,
`pii_redacted`, `write_unconfirmed`), `detail` (redacted), `created_at`.

## 7. Module interfaces

### 7.1 TMS client (`app/tms/`)

```python
class TmsClient:
    def __init__(self, api_key: str, base_url: str | None = None,
                 rate_limiter=None): ...

    def list_ndr(self, status="open", page=1, per_page=50) -> NdrPage
    def get_shipment(self, awb: str) -> dict
    def check_pincode(self, pincode: str) -> dict      # includes "serviceable": bool
    def register_webhook(self, url: str) -> dict

    def schedule_reattempt(self, awb, date, slot, note="") -> TmsWriteResult
    def update_address(self, awb, line1, landmark, city, pincode) -> TmsWriteResult
    def change_payment_mode(self, awb, mode="prepaid") -> TmsWriteResult
    def mark_rto(self, awb, reason) -> TmsWriteResult
    def opt_out(self, awb) -> TmsWriteResult
```

- `NdrPage = {"items": list[dict], "page": int, "next_page": int | None}`
  (exact mapping done by the TMS agent after reading the docs).
- `TmsWriteResult = {"ok": bool, "status": "confirmed"|"needs_check"|"failed",
  "http_status": int | None, "detail": str, "idempotency_key": str}`.
- Errors: `TmsRateLimited(retry_after)`, `TmsServerError`, `TmsNotFound`,
  `TmsValidationError`, `TmsUnavailable`.
- Client behavior:
  - Timeouts: connect 5s, read 15s.
  - One shared limiter per key, `RATE_LIMIT_PER_MINUTE` (30). Wait, do not
    burst. No more than 30 requests in any rolling 60s window.
  - Reads: up to 3 retries on 5xx, timeout, 429. Backoff 0.5s, 1s, 2s plus
    jitter. On 429 honor `Retry-After` (cap 60s).
  - Writes: max 3 attempts with the SAME idempotency key (created once and
    passed in or generated and kept on the `TmsClient` call object). After a
    timeout or 5xx, the client does a read-back (`get_shipment`) to see if
    the write landed. Status `confirmed` only when the read-back shows the
    change. If the read-back is unclear, status `needs_check`.
  - Write deadline: 45s total. After that, stop and return `needs_check`.
  - Never log the API key, request body, or raw response body that has PII.
    Log method, path, status, attempt.

### 7.2 Policy (`app/policy/`)

```python
# rules.py
ist_now() -> datetime
ist_today(now=None) -> date
valid_reattempt_dates(now=None) -> list[str]          # ISO dates: today..+3, no Sunday
validate_reattempt(date_iso, slot, now=None) -> GuardResult   # {ok, code, reason}
validate_address_parts(line1, landmark, city, pincode) -> GuardResult
detect_stop(text) -> bool
detect_abuse(text) -> bool
asks_for_promise(text) -> bool      # refund, discount, free delivery (4 languages)
has_forbidden_promise(text) -> bool
filter_outbound(text, language) -> OutboundCheck   # {ok, text, code}
deny_promise_template(reason_code, language) -> str
# guards.py
validate_action(action_type, payload, ctx, *, pin_serviceable=None,
                existing_confirmed=None, now=None) -> GuardResult
# ctx = {"state", "opted_out", "bot_paused", "handoff", "awb", "city"}
# pii.py
redact_for_llm(text) -> str        # [PHONE], [PIN], [ADDRESS]
redact_for_log(value) -> Any       # recursive for dict/list/str
# address_parse.py
parse_address_local(text) -> ParsedAddress
# ParsedAddress = {"line1": str|None, "landmark": str|None,
#                  "pincode": str|None, "pincode_candidate": str|None,
#                  "ok": bool, "reason": str, "spans": dict}
```

`GuardResult = {"ok": bool, "code": str, "reason": str}`.

`filter_outbound` rules: if the text has a forbidden promise, return
`ok=False`, and `text` = a safe template (never the blocked text). If the
LLM text contains the customer's address, phone or pincode, mask or replace
from the safe template. If it fails, replace with a safe short template.

`validate_action` gates:
- No action if `opted_out` or `handoff` or `bot_paused` (except `opt_out`).
- No duplicate: if an `existing_confirmed` action has the same type (any
  payload) for this AWB, reject. For `opt_out`, allow only once.
- `reattempt`: `validate_reattempt` must pass. `note` under 200 chars.
- `address_update`: `validate_address_parts` must pass AND
  `pin_serviceable is True` (caller must have called `tms.check_pincode`).
- `prepaid`: `payload["mode"] == "prepaid"`.
- `rto`: `reason` non-empty, under 200 chars.
- Any unknown type: reject.

### 7.3 Conversation agent (`app/agent/`)

```python
# types.py
@dataclass
class AgentContext:
    conversation_id: str
    awb: str
    brand: str
    reason_code: str
    city: str
    language: str | None          # "en" | "hi" | "hinglish" | "ta" | None
    state: str
    history: list[dict]           # [{"sender": "...", "text": "..."}] oldest first
    confirmed_actions: list[dict] # [{"type": "...", "payload": {...}}]
    opted_out: bool
    handoff: bool
    now_ist: datetime
    # NOTE: no name, no phone, no address fields. Do not ask for them.

@dataclass
class AgentReply:
    messages: list[str]           # final outbound texts, in order
    new_state: str | None         # None = keep current
    outcome: str | None
    handoff: bool
    opted_out: bool
    incident: str | None          # e.g. "promise_blocked"
    language: str | None = None   # detected language, persisted to conv
    message_meta: list[dict] | None = None
    # message_meta: one dict per message, e.g. {"pending": {"type":
    # "reattempt", "date": "2026-12-26", "slot": "morning"}}. Lifecycle
    # stores message_meta[i] in messages.meta_json for message i.

# turn.py
class TurnRunner:
    def __init__(self, llm: LlmClient): ...
    def opening(self, ctx: AgentContext) -> AgentReply
    def handle(self, ctx: AgentContext, customer_text: str, *,
               pin_check: Callable[[str], bool],
               execute: Callable[[ActionRequest], ActionOutcome]) -> AgentReply
```

Rules for `TurnRunner`:
- Call policy first (STOP, abuse, promise, dates, address parse), then LLM
  for language and intent, then policy gate, then `execute()` synchronously,
  then write the final message.
- Return `opted_out=True` with one confirmation message on STOP. Later
  messages return an empty list (lifecycle enforces this).
- Return `handoff=True` when a write is not confirmed, when the customer is
  abusive, when stuck after one retry question, or on "never ordered" RTO
  conflict.
- Never say "booked" or "updated" unless `execute()` returned
  `confirmed=True`.
- No database access. No direct TMS access. All I/O goes through `llm`,
  `pin_check`, `execute`.
- Fake LLM mode (`LLM_MODE=fake`) must work for tests: `LlmClient` returns
  deterministic JSON from `tests/fixtures/fake_llm.json`.

`ActionOutcome = {"ok": bool, "confirmed": bool, "detail": str, "action_id": str, "readback": dict | None}`.

### 7.4 Action executor (`app/workflow/actions.py`, TMS agent)

```python
def execute_action(session, tms: TmsClient, conversation,
                   action: ActionRequest) -> ActionOutcome
```

- Serialize all actions per AWB (process-level lock keyed by AWB).
- Check DB for an existing `confirmed` action of the same type for this AWB.
  If found, return it as `confirmed` with no HTTP call.
- Reuse a pending/failed row with the same conversation + type + payload to
  keep the same idempotency key; else create a new row with
  `idempotency_key = f"{awb}:{type}:{uuid4().hex}"`.
- For `address_update`: call `tms.check_pincode` first. Not serviceable =
  failed outcome, no write.
- Call the matching client method. Map result: `confirmed` -> DB
  `confirmed`, `needs_check` -> DB `needs_desk`, `failed` -> DB `failed`.
- Update conversation `state`/`outcome`/`resolved_at` only when confirmed.
  The lifecycle persists messages; the executor persists action + resolve
  fields.
- Failures are safe: never raise past `execute_action`; return an outcome.

### 7.5 Lifecycle (`app/workflow/lifecycle.py`, Lead)

```python
def create_conversation(session, *, awb, tms_api_key, tms: TmsClient) -> Conversation
def deliver_opening(session, tms, conversation) -> list[Message]
def post_customer_message(session, tms, conversation, text,
                          sender="customer") -> list[Message]
def sweep(session, tms, now=None) -> SweepReport   # {reminders, handoffs, sla_alerts}
def takeover(session, conversation_id, desk_name) -> Conversation
def release(session, conversation_id) -> Conversation
def build_agent_context(session, conversation) -> AgentContext
```

- `create_conversation` loads shipment data from TMS `get_shipment(awb)`
  (or the NDR feed if the shipment has no reason code; TMS agent to
  confirm). It must not create a duplicate for an existing AWB: return the
  existing conversation.
- `post_customer_message`: store the incoming message (raw + masked). If
  `opted_out`, return []. If `bot_paused` or `handoff`, return [] (the desk
  handles it). Else build context, call `TurnRunner.handle` with real
  callbacks, persist messages (with `message_meta`), state, outcome,
  handoff, opted_out, language, incidents, return stored outbound messages.
- `sweep`: for open conversations past `reminder_due_at`, send exactly one
  reminder unless opted_out/bot_paused/handoff/already reminded. After
  `handoff_due_at` with no customer reply, set state `no_reply`, outcome
  `no_reply`, handoff True. Never send to opted-out conversations.
- Timers run in one background thread started in lifespan (not in tests;
  tests call `sweep(now=...)` directly).

### 7.6 Eval hooks (exact, `app/api/eval_hooks.py`, Lead)

Both return 404 when `EVAL_HOOKS_ENABLED != "1"`.

**POST /api/eval/conversations**
Request: `{"awb": str, "tms_api_key": str}`
Response 200: `{"conversation_id": str, "messages": [{"text": str}]}`
- 422 if a field is missing or blank.
- 404 if the AWB does not exist in that tenant. 502 if TMS is unavailable
  after client retries.
- Idempotent: same `(awb, tms_api_key)` returns the same `conversation_id`
  and its stored opening message. No second opening.

**POST /api/eval/conversations/{conversation_id}/messages**
Request: `{"text": str}`
Response 200: `{"messages": [{"text": str}]}`
- 404 unknown id. 422 blank text.
- Stores the customer message. Runs one full turn. All TMS writes finish
  (confirmed or needs_desk) before the response.
- `messages` = only the new bot messages from this turn, in order.
- After opt-out or handoff: store the message and return
  `{"messages": []}`. (A handoff message is the desk's job.)
- If `bot_paused`: return `{"messages": []}` (desk handles).
- LLM failure: still 200 with a safe fallback message and `handoff=True`.
- Same conversation is never processed in parallel (per-conversation lock).

Internal routes (also only when `EVAL_HOOKS_ENABLED=1`):
- `POST /api/internal/sweep` -> runs `sweep()` once, returns
  `{"reminders": n, "handoffs": n, "sla_alerts": n}`.
- `POST /api/internal/reset` -> drops and recreates local DB tables.

### 7.7 Console API (`app/api/console.py`, Ops agent)

Auth: if `CONSOLE_PASSWORD` is set, HTTP Basic (`desk` / password) on
`/api/console/*`. Demo chat routes stay public but are rate-limited by
conversation id (capability URL).

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/console/conversations?state=&brand=&needs_attention=` | none | `{"items": [row]}` sorted by `rto_deadline_at` asc |
| GET | `/api/console/conversations/{id}` | none | full timeline: conv, messages, actions, read-back |
| POST | `/api/console/conversations/{id}/takeover` | `{"desk_name": str}` | conversation |
| POST | `/api/console/conversations/{id}/release` | `{}` | conversation |
| POST | `/api/console/conversations/{id}/reply` | `{"text": str}` | stored message (bot stays paused) |
| GET | `/api/console/metrics` | none | see below |
| GET | `/api/console/config` | none | brands, reason codes, 4 languages, pincode checker |

Row: `{"id", "awb", "brand", "reason_code", "customer_name", "phone",
"language", "state", "outcome", "handoff", "bot_paused", "opted_out",
"rto_deadline_at", "last_message_preview", "needs_attention"}`.

Metrics:
`{"total", "contacted", "contacted_within_30min", "resolved", "rto",
"no_reply", "opted_out", "handed_off", "rescued", "rescue_rate",
"median_time_to_resolve_minutes", "cost_total_paise",
"cost_per_rescue_paise", "double_write_count", "incidents"}`.
Definitions:
- rescued = resolved conversations with a confirmed TMS action.
- rescue_rate = rescued / (rescued + rto) (0 if no closed cases).
- cost_per_rescue_paise = cost_total_paise / max(1, rescued).
- double_write_count = count of AWBs with more than one confirmed action of
  the same type (must be 0).

### 7.8 Demo chat (`app/api/chat_demo.py`, Ops bonus)

- `GET /chat/{conversation_id}` -> small chat page (inside console build).
- `GET /api/chat/{id}` -> `{"messages": [{sender, text, created_at}], "state", "language"}`.
- `POST /api/chat/{id}/messages` -> same as eval messages but only when
  `EVAL_HOOKS_ENABLED != 1` or via the same lifecycle. Returns new bot
  messages. Uses the stored conversation key.

## 8. Failure behavior

- **TMS read fails on create:** retry via client. Still failing = 502
  `{"error": "tms_unavailable"}` for eval hooks; console shows an error
  toast. Mark NDR seen so the poller retries later.
- **TMS write unclear:** `needs_check` -> handoff, action row `needs_desk`,
  incident `write_unconfirmed`. Customer message: "Our team will confirm
  this shortly." Never claim success.
- **LLM fails or times out:** safe template in the customer's language,
  handoff True, incident `llm_failed`. No TMS write in that turn.
- **LLM returns a promise or PII:** `filter_outbound` blocks it, uses the
  safe template, incident `promise_blocked`. Test must prove this.
- **Late customer messages after opt-out:** stored, no reply, no write.
- **Duplicate write risk:** per-AWB lock + DB check + idempotency key +
  read-back. Four layers. Test all four.

## 9. Required docs in the product repo

- `README.md`: what it does, 3-line summary, run in 10 minutes, env table,
  architecture link, demo link, test commands.
- `ARCHITECTURE.md`: diagram, data model, flow, trade-offs, failure
  behavior. Required for the walkthrough.
- `docs/discovery.md`: copied from `V1` source at scaffold time (M1).
- `docs/tms-notes.md`: exact TMS response shapes (TMS agent).
- `docs/eval-report.md`: gold results, cost per rescue, failures, fixes.
- `docs/chaos-report.md`: fault injection results (Juror + Eval).
- `docs/rationale/<area>.md`: each agent writes its WHY notes.
- `assumptions-and-questions.md`, `decision-log.md`, `runbook.md` (Eval).
- `docs/WALKTHROUGH.md`: interview prep (Coach).

## 10. Done = tests + evidence

Every agent writes real tests for the cases in its Definition of Done. Every
claim in a handoff names the test or the number. No exceptions.
