# TMS rationale (WHY)

What it does: this code talks to the courier TMS safely. It reads the NDR
feed with a rate limit and retries, makes every write idempotent and
confirmed by read-back, runs the action executor, the poller and the webhook
hint route.

## Why this design

- Bank-transfer view of writes. A bad retry double-books a parcel. So the
  executor has four layers: per-AWB lock, DB check for a confirmed action,
  reuse of the pending/failed row and its Idempotency-Key, and the client
  retries with the SAME key plus read-back. Any one layer fails, the next
  one still stops a duplicate.
- Read-back before "confirmed". A 200 is not enough. The client reads
  `GET /v1/shipments/{awb}` and checks the actual field (next_attempt,
  address pincode+line1, payment_mode, RTO status, opted_out). If the write
  landed but the response was lost (timeout or 5xx), the read-back sees it
  and the result is `confirmed` without a second write. If the read-back is
  unclear, the result is `needs_check` and the action row becomes
  `needs_desk` with a `write_unconfirmed` incident. The bot never claims
  success that was not seen.
- Pincode gate in the executor too. The agent gate checks the pincode, but
  the executor calls `tms.check_pincode` again right before an address
  write. No serviceable pincode = failed row, zero write calls.
- One limiter per key, shared across threads and clients. A 429 sets a
  cooldown for the whole key, so other threads wait too. The limiter paces
  about 1 request per 2 seconds after a burst of 5, which matches the live
  TMS "flaky, 30 per minute" behavior.
- Callers can inject `sleep_fn`, `time_fn` and `transport` so tests are fast
  and deterministic. The fake is stateful and mirrors the live shapes, and
  one test runs it as a real local HTTP server (uvicorn thread) to prove the
  real HTTP path (headers, pagination, 422, read-back).
- The fake stores the first response per Idempotency-Key and does not apply
  the write again, like the live TMS. This is what makes the retry tests
  meaningful.
- Log lines are one line per attempt: method, path template (never the raw
  pincode), attempt, status, elapsed_ms, outcome. No key, no body, no PII.
  Stored action JSON uses `safe_json_snippet` so a raw shipment body cannot
  put name, phone, line1, landmark or pincode into the DB.
- Poller design: page 1 every cycle and a full scan every 10 minutes,
  because a 2,000-row feed is 40 pages = 40 requests = about 80 seconds at
  30/min. Webhooks are hints only: the handler tries to create the
  conversation now and falls back to the poller queue on any error. The TMS
  drops events, so the feed is the source of truth.
- Per-AWB try/except in the poller. One bad event never stops the loop.
  `ndr_seen` rows are stored before creating the conversation so a later
  poll retries a failed create.

## Trade-offs

- Extra read after every write: one more request per action. The cost is
  small and the safety gain is large.
- `needs_check` on unclear read-back hands the case to the desk instead of
  guessing. Correct for a bank-transfer style write; slightly slower.
- The poller holds its cursor in memory, not in the DB. A restart does a
  full scan on the first cycle; after that the 10-minute scan catches
  missed hints. Conversations are unique per AWB, so a scan cannot duplicate.
- The webhook route works synchronously inside the request (bounded to 20
  AWBs per call). If it is slow, it still returns 200 and the queue is the
  backup. The TMS is not blocked on our internal work for long.
- The fake's pincode map is a simple rule, not real serviceability data. It
  is clearly a test double.

## How it is tested

32 tests in `tests/tms`, `tests/actions`, `tests/poller`:
- `test_auth_header.py`: Bearer on every request; key never in logs.
- `test_pagination.py`: 3 pages collected, stops at `next_page=None`; cap 50;
  single-AWB lookup.
- `test_rate_limiter.py`: no more than 30 calls in any rolling 60s window
  (fake clock), 429 cooldown, short real-sleep pacing test, shared limiter.
- `test_retry_read.py`: 500,500,200 with backoff; success on 4th attempt;
  all retries fail raises `TmsServerError`.
- `test_retry_429.py`: waits `Retry-After`, retries, logs.
- `test_write_lost_response.py`: write lands then 504 -> read-back confirms;
  same key dedupes, one booking; timeout then retry uses same key.
- `test_write_validation_error.py`: 422 no retry, failed, safe detail; 404
  returns failed, never raises.
- `test_fake_server.py`: real HTTP client against fake uvicorn server.
- `test_idempotency_reuse.py`: same row/key on retry; one unique key; one
  re-attempt in fake state; failed row reused.
- `test_duplicate_guard.py`: second execute returns stored confirmed with no
  HTTP; one row; conversation resolved only after confirm.
- `test_pincode_gate.py`: unserviceable pincode -> zero write calls; good
  pincode -> address written and confirmed; stored JSON has no landmark.
- `test_needs_desk.py`: unclear read-back -> `needs_desk`, incident,
  not resolved; opt-out sets state/outcome/opted_out.
- `test_logs_no_pii.py`: full write flow logs contain no key, phone, name,
  address, pincode.
- `test_poller_no_duplicates.py`: poll twice -> one conversation per AWB;
  non-full scan reads page 1 only; AWB extraction from any shape.
- `test_webhook_hint.py`: webhook creates once, duplicate ignored, unknown
  AWB no-op; failure enqueues hint for the poller.

Exact live shapes and the redacted live check: `docs/tms-notes.md`.
