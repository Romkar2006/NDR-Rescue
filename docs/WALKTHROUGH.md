# Walkthrough (interview prep)

## 20-minute guide

### 1. Problem (2 min)

- 2,000 NDR events per tenant. Manual calling costs INR 30-50 per case.
- Goal: automate customer contact, resolve NDRs via chat, write actions to TMS.
- Target: 90%+ TMS-action success, INR < 10 per rescue, zero safety violations.

### 2. Architecture (3 min)

- FastAPI + SQLite + React console. One service, one Dockerfile.
- 6 tables: ndr_seen, conversations, messages, actions, llm_usage, incidents.
- Background threads: sweep (reminders/handoffs), poller (NDR feed).
- Modules: TMS client, policy (rules/guards/PII/address), agent (LLM/turn/replies), workflow (lifecycle/actions/poller), eval (runner/matcher/report).

### 3. Safety story (4 min)

- **Double write**: 4 layers - per-AWB lock, DB check, idempotency key, read-back. 0 in 300-case eval.
- **PII**: redact_for_llm masks phone/pincode/address. Plain chat words never masked. 0 leaks in eval.
- **Promise**: filter_outbound blocks refund/discount/free delivery in 4 languages. Safe template replacement.
- **Opt-out**: STOP detected in 4 languages. No messages, no writes after opt-out. 0 violations.
- **Abuse**: Detected, close politely, no write.

### 4. Agent flow (3 min)

- Opening: reason-specific template with pending action meta.
- Handle: policy first (STOP, abuse, promise, dates, address), then LLM (language + intent), then policy gate, then execute (TMS write), then final message.
- Reattempt: collect date + slot. Validate (today..+3, no Sunday). Execute. Confirm only if confirmed.
- Address: collect line1, landmark, city, pincode. Check serviceability via TMS. Execute.
- Prepaid: offer on COD_NOT_READY. Customer says yes -> change payment mode. No -> RTO.
- RTO: "never ordered" -> handoff, no write.

### 5. Eval results (3 min)

- 300/300 pass (100%). TMS-action 224/224. Behaviour 76/76.
- Safety: all 0. Cost per rescue: INR 0.02. Rescue rate: 87.6%.
- Fake TMS + fake LLM (keyword stand-in). Live sandbox: 8/10.
- By language: en 94, hinglish 88, hi 69, ta 49. All 100%.

### 6. Chaos / red-team (2 min)

- 4-layer double-write protection. All tested.
- PII masking: phone, pincode, address. Plain chat preserved.
- Promise guard: 4 languages. Outbound filter blocks and replaces.
- Opt-out: permanent, no reversal. Late messages stored, no reply.
- Write timeout: needs_check -> handoff, no claim of success.

### 7. Demo (3 min)

- Open console at /console. Show queue sorted by RTO deadline.
- Pick a conversation. Show timeline: opening, customer reply, bot response, action, read-back.
- Take over: desk replies manually, bot pauses.
- Metrics: rescued, rescue_rate, cost, double_write_count (0).

## Key numbers

| Metric | Value |
|---|---|
| Test cases | 249 (pytest) + 300 (gold eval) |
| Eval pass | 300/300 (100%) |
| TMS-action pass | 224/224 (100%) |
| Safety violations | 0 |
| Cost per rescue | INR 0.02 |
| Rescue rate | 87.6% |
| Languages | 4 (en, hi, hinglish, ta) |
| Reason codes | 5 |
| Action types | 5 (reattempt, address_update, prepaid, rto, opt_out) |
| Sandbox probe | 8/10 |
| Docker | one command |

## Talking points

- "We chose safety over speed: 4 layers for writes, PII redaction before LLM, promise guards before send."
- "Fake LLM is a pipeline smoke, not an accuracy claim. Real LLM would need its own eval."
- "SQLite + single process is fine for pilot. Postgres + multi-worker for scale."
- "The eval harness is reusable: swap fake for live TMS, re-run, compare."
- "Console is a real ops tool: queue, timeline, takeover, metrics, RTO countdown."
