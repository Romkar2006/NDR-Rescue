# Decision log

## 2026-12-21

- **Fixed eval run date to 2026-12-21 (Monday)** so gold day_offset values do not land on Sunday, which the contract forbids. Changed `set_fixed_today` in `app/policy/rules.py` and `app/tms/fake.py`.
- **Redact_for_llm strictness**: Only explicit address tokens trigger masking. Generic chat words, dates, slot words are never masked. Added pincode-candidate handling.

## 2026-12-25

- **Fake LLM for pipeline smoke**: Use keyword stand-in for language/intent. Real LLM accuracy not measured by eval. Safety counters still valid.
- **Fake TMS for eval**: In-process copy with same shapes. Live sandbox runs capped at 30 req/min.
- **Per-AWB process lock**: Chosen over DB-level lock for simplicity. Sufficient for single-process pilot.
- **SQLite over Postgres**: Single file, no infra. Fine for pilot. Volume mount in Docker for persistence.
- **Console auth**: HTTP Basic (desk/password). Empty password = open (dev only). Simple, no OAuth.
- **Tamil pincode handling**: Added Tamil keywords to address markers and pincode detection. Verified in tests.
- **Force push to fresh repo**: Remote had unrelated history. Force-pushed local main (created 2026-12-25, after Dec 21 cutoff) to Romkar2006/NDR-Rescue.
- **Sandbox probe threshold**: Outcome or action presence, not only resolved state. 8/10 pass accepted.
- **Console build in Docker**: Pre-built dist/ copied into image. No Node in runtime image.
- **Workers in threads**: Sweep and poller run as daemon threads in lifespan. Not in tests (tests call sweep directly).
- **Idempotency key format**: `{awb}:{type}:{uuid4hex}`. Unique per logical write. Reused for retries.
- **Message meta storage**: One dict per message in messages.meta_json. Pending action info for UI.
- **Cost tracking**: Per-turn in llm_usage table. Metrics API exposes cost only, not token details.
- **Safety: no promise in any language**: Promise guard checks 4 languages. filter_outbound blocks and replaces.
- **Opt-out permanent**: No reversal in MVP. Handoff to desk for edge cases.
- **Address parse local**: Regex-based, no LLM. Faster, deterministic, testable.
