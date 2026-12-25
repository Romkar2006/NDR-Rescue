# Console rationale (WHY)

What it does: the desk console (React app served at `/console`) and its JSON
API. The desk sees every conversation sorted by the RTO deadline, opens the
full chat and TMS action trail, takes over, replies, releases, and watches
metrics like rescued parcels and cost per rescue. A small public chat page
(`/console/#/chat/<id>`) shows the customer view for demos.

## Why this design

- One screen, sorted by urgency. RTO deadlines come first; a missing deadline
  sorts last. `needs_attention` is one flag that covers handoff,
  `no_reply`, an unconfirmed write (`needs_desk` action or `write_unconfirmed`
  / `sla_breach` incident), and a paused chat where the customer wrote last.
  The desk does not need to hunt for stuck cases.
- The console reads the DB only. It never calls the TMS. All actions are
  written by the executor; the console shows the action rows (`status`,
  `payload`, `readback`, `idempotency_key`, attempts) so the desk can see
  exactly what was written and what the TMS confirmed. No hidden cases.
- `tms_api_key` is never serialized. A helper builds the safe conversation
  dict; the key field is not in it. A test checks the raw JSON text has no
  key string.
- Desk replies go through `policy.filter_outbound`. A human can still not
  promise a refund, discount or free delivery (hard rule 2). Blocked replies
  return 422 with the safe refusal line and are not stored. A phone number in
  a desk message is kept raw for the desk UI and masked in `masked_text` for
  logs and the LLM. Sending a reply auto-pauses the bot so the desk and bot
  never talk over each other.
- Opt-out is final. Takeover, release and reply return 409 for an opted-out
  conversation; the UI disables the controls and shows the banner.
- Auth is HTTP Basic with user `desk` and `CONSOLE_PASSWORD` when set. Empty
  password means open (dev only). Every console route depends on the same
  check; `/healthz` and the chat capability routes stay public.
- Demo chat uses a hash route `/console/#/chat/<id>` so FastAPI needs no SPA
  fallback route: the static mount serves `index.html` for `/console/` and
  the hash stays in the browser. The chat id `conv_<uuid4hex>` is a random
  capability link. The public chat API returns only messages, state,
  language and brand - no name, phone, address or key. A small in-memory
  limit (30 messages per minute per id) stops abuse.
- Metrics use the contract definitions and plain DB queries:
  rescued = resolved with outcome reattempt/address_update/prepaid and a
  confirmed action; rescue_rate = rescued / (rescued + rto); cost per rescue
  = total cost // max(1, rescued); double_write_count = AWBs with more than
  one confirmed action of the same type. Contacted within 30 min uses
  `first_contact_at` (or `opened_at` when first_contact_at is empty) minus
  `attempted_at` <= 30 minutes. Value saved is rescued x INR 175, shown as a
  documented assumption from the brief.
- React + Vite with plain CSS, no extra UI library. Small, readable files the
  owner can explain. One timer per page, cleared on unmount. Mock mode
  (`VITE_USE_MOCK=1`) returns contract-shaped data from `src/mock.js` for UI
  work without a backend.

## Trade-offs

- Metrics compute in Python over all conversations. Fine for a pilot of a few
  hundred rows; a larger scale would use SQL aggregates.
- Console screens refresh with a timer (10 s queue, 5 s conversation, 3 s
  chat), not WebSockets. Simpler and enough for a desk workflow.
- Browser HTTP Basic for the console is simple; the browser prompts once and
  reuses credentials. No user accounts or roles yet (one shared desk login).
- Auth state lives in memory for chat rate limits; a restart clears counters.
- `console/dist` is built by Node and ignored in git; the Dockerfile (Lead)
  must run `npm ci && npm run build` or copy a prebuilt dist.

## How it is tested

Backend: 25 tests in `tests/console/`:
- `test_queue_sort.py`: deadline sort with missing last; state/brand/q
  filters; preview 80 chars; needs_attention rules (handoff, no_reply,
  needs_desk action, incident, paused + customer last; not resolved, not
  paused + desk last).
- `test_detail.py`: timeline, actions with payload and read-back, incidents;
  `tms_api_key` never in response JSON; 404 unknown.
- `test_takeover.py`: takeover sets pause + takeover incident, release
  clears; 409 on opted_out; desk reply stored as out/desk and bot stays
  paused; reply auto-pauses bot.
- `test_reply_guard.py`: promise replies blocked 422 and not stored; safe
  reply stored; phone masked in masked_text, raw kept; opted_out reply 409.
- `test_metrics.py`: 6 crafted conversations, exact numbers for every metric;
  double_write_count 1 then 0; empty DB defaults.
- `test_auth.py`: 401 without/wrong credentials, 200 with correct, every
  console route protected, empty password open, config shape.
- `test_chat_demo.py`: hides phone/name/city/key; unknown id 404; POST stores
  customer message and returns bot message; opted-out returns []; blank 422.
- `test_no_secrets.py`: responses and log stream have no key or phone.

Frontend: `cd console && npm ci && npm run build` passes (Vite 6.4.6, 32
modules, bundle 159.71 kB / 50.87 kB gzip). The built app was not clicked
through in a browser by the agent; the UI is checked by the build and by
contract-shaped mock data only.
