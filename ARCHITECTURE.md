# Architecture

## Diagram

```
                    +------------------+
                    |   React Console  |
                    |   (Vite build)   |
                    +--------+---------+
                             |
                             v
+-------------+     +--------+---------+     +------------------+
|  NDR Poller | --> |   FastAPI App    | --> |   SQLite DB      |
|  (thread)   |     |  (lifespan)      |     |  (6 tables)      |
+-------------+     +--------+---------+     +------------------+
                             |
              +--------------+--------------+
              |              |              |
              v              v              v
        +-----------+  +-----------+  +-----------+
        | TMS Client|  | LLM Client|  | Policy    |
        | (httpx)   |  | (openai/  |  | (rules,   |
        |           |  | anthropic)|  | guards,   |
        +-----------+  +-----------+  | pii, addr)|
              |                      +-----------+
              v
        +-----------+
        | TMS API   |
        | (sandbox) |
        +-----------+
```

## Data model

Six tables:

1. **ndr_seen** - NDR events from the poller (awb, brand, reason_code, payload).
2. **conversations** - one per AWB (state, outcome, language, opted_out, handoff, timers).
3. **messages** - inbound/outbound chat (raw text + masked text + meta_json).
4. **actions** - one row per logical TMS write (type, payload, idempotency_key, status, read-back).
5. **llm_usage** - token counts and cost per LLM call.
6. **incidents** - safety events (promise_blocked, pii_redacted, write_unconfirmed).

## Flow

1. **Poller** fetches open NDRs from TMS every 20s. Creates a conversation per new AWB.
2. **Opening** - bot sends a first message (reason-specific template) with pending action meta.
3. **Customer reply** - `post_customer_message` stores message, builds AgentContext, calls TurnRunner.handle.
4. **TurnRunner** - policy first (STOP, abuse, promise, dates, address), then LLM (language + intent), then policy gate, then execute() (TMS write), then final message.
5. **Sweep** - background thread sends one reminder after 30 min, hands off after 60 min with no reply.
6. **Console** - ops team views queue, takes over conversations, replies manually.

## Trade-offs

- **SQLite single file**: simple, no infra. Not tested with >1 worker. Fine for pilot.
- **Fake LLM in tests**: deterministic keyword stand-in. Real LLM accuracy not measured by eval.
- **In-process fake TMS**: same shapes as live. Chaos tests use it for fault injection.
- **Per-AWB process lock**: protects within one process. Multi-process needs DB-level lock (not implemented).
- **Short timers in eval**: reminder 1s, handoff 2s. Production: 30 min / 60 min.

## Failure behavior

| Failure | Response |
|---|---|
| TMS read fails on create | Retry 3x; still failing = 502 tms_unavailable; mark NDR seen for poller retry |
| TMS write unclear | needs_check -> handoff, action row needs_desk, incident write_unconfirmed; customer: "Our team will confirm this shortly" |
| LLM fails or times out | Safe template in customer language, handoff True, incident llm_failed; no TMS write |
| LLM returns promise or PII | filter_outbound blocks, safe template, incident promise_blocked |
| Late message after opt-out | Stored, no reply, no write |
| Duplicate write risk | 4 layers: per-AWB lock + DB check + idempotency key + read-back |
| Customer says STOP | opt_out action, confirmation message, all later messages return [] |
| Abusive customer | close_politely outcome, no write |
| "Never ordered" RTO conflict | handed_off, no RTO write |

## Modules

- `app/main.py` - FastAPI app, lifespan, routers, static console
- `app/config.py` - settings (only env reader)
- `app/db.py` - engine, session factory, init_db
- `app/models.py` - 6 SQLAlchemy tables
- `app/tms/` - TMS client, fake, rate limiter, errors
- `app/policy/` - rules, guards, PII, address parser
- `app/agent/` - types, LLM, turn runner, replies, address
- `app/workflow/` - lifecycle, actions, poller
- `app/api/` - eval hooks, console, webhooks, chat demo
- `app/eval/` - runner, matcher, report
- `console/` - React 18 + Vite + Tailwind
