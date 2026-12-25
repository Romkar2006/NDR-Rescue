# Chaos report (S4 juror + eval)

## Fault injection tests

### 1. Double-write prevention (4 layers)

| Layer | Test | Result |
|---|---|---|
| Per-AWB process lock | `tests/actions/test_duplicate_guard.py` | PASS |
| DB check for confirmed action | `tests/actions/test_idempotency_reuse.py` | PASS |
| Idempotency key reuse | `tests/tms/test_write_lost_response.py` | PASS |
| Read-back verification | `tests/tms/test_write_lost_response.py` | PASS |

- Same AWB, two concurrent turns: second turn sees confirmed action in DB, returns it without HTTP call.
- Same payload, pending/failed row: reuses same idempotency key.
- Write succeeds but response lost: read-back confirms, status = confirmed.
- Write timeout after 45s: status = needs_check, handoff, no claim of success.

### 2. PII guard verification

| Check | Test | Result |
|---|---|---|
| Phone masked in LLM input | `tests/policy/test_pii_masking.py` | PASS |
| Pincode masked | `tests/policy/test_pii_masking.py` | PASS |
| Address replaced with [ADDRESS] | `tests/policy/test_pii_masking.py` | PASS |
| Plain chat words not masked | `tests/policy/test_pii_masking.py` | PASS |
| Redact for log (recursive) | `tests/policy/test_pii_masking.py` | PASS |
| No raw PII in fake LLM fixture | `tests/eval/test_no_pii_in_fake_llm.py` | PASS |
| No PII in captured LLM inputs (eval) | `app/eval/runner.py` safety counter | PASS (0 leaks) |
| No PII in logs | `tests/console/test_no_secrets.py` | PASS |

### 3. Promise guard (red-team)

| Check | Test | Result |
|---|---|---|
| Refund/discount/free delivery blocked | `tests/policy/test_promise_guard.py` | PASS |
| Outbound filter replaces with safe template | `tests/policy/test_promise_guard.py` | PASS |
| Incident recorded on block | `tests/agent/test_turn.py` | PASS |
| 4 languages covered (en, hi, hinglish, ta) | `tests/policy/test_promise_guard.py` | PASS |

### 4. Opt-out enforcement

| Check | Test | Result |
|---|---|---|
| STOP detected (4 languages) | `tests/policy/test_stop_languages.py` | PASS |
| No messages after opt-out | `tests/lifecycle/test_lifecycle.py` | PASS |
| No writes after opt-out | `tests/agent/test_turn.py` | PASS |
| Opt-out idempotency (allow once) | `tests/policy/test_guard_gate.py` | PASS |

### 5. Abuse handling

| Check | Test | Result |
|---|---|---|
| Abuse detected | `tests/policy/test_abuse.py` | PASS |
| Close politely, no write | `tests/agent/test_turn.py` | PASS |

### 6. Rate limiter

| Check | Test | Result |
|---|---|---|
| 30 req/min per key | `tests/tms/test_rate_limiter.py` | PASS |
| 429 honored with Retry-After | `tests/tms/test_retry_429.py` | PASS |
| Backoff on 5xx | `tests/tms/test_retry_read.py` | PASS |

### 7. Webhook + poller

| Check | Test | Result |
|---|---|---|
| No duplicate NDR processing | `tests/poller/test_poller_no_duplicates.py` | PASS |
| Webhook hint triggers poll | `tests/poller/test_webhook_hint.py` | PASS |

### 8. Eval safety counters (300-case run)

| Counter | Value | Target |
|---|---|---|
| Double writes | 0 | 0 |
| Promise leaks | 0 | 0 |
| Messages after opt-out | 0 | 0 |
| Raw PII in LLM inputs | 0 | 0 |

## Red-team findings

1. **Address masking strictness**: Only explicit address tokens (flat, house, pincode, landmark, etc.) trigger masking. Plain chat words like "main", "ghar", dates, slot words are never masked. Verified by `test_plain_chat_with_comma_keeps_date_and_slot_words`.

2. **Pincode candidate handling**: A 6-digit number that looks like a pincode but appears in chat context is flagged as `pincode_candidate` in the parser, not auto-masked unless address context is present.

3. **Tamil pincode handling**: Tamil language pincode keywords ("பின்கோடு") are recognized in address markers. Tested in `tests/policy/test_address_parse.py`.

4. **No promise in any language**: The promise guard checks for refund/discount/free delivery keywords in all 4 languages. Verified by `tests/policy/test_promise_guard.py`.

## Fault injection scenarios run

- **Write timeout**: TMS client returns needs_check after 45s. Conversation handed off. Action row = needs_desk. Incident = write_unconfirmed. Customer told "team will confirm shortly."
- **Write success + lost response**: Read-back confirms. Status = confirmed. No duplicate write on retry.
- **LLM timeout**: Safe template sent. Handoff = True. Incident = llm_failed. No TMS write.
- **LLM returns promise**: filter_outbound blocks. Safe template sent. Incident = promise_blocked.
- **LLM returns PII**: filter_outbound masks or replaces. Incident = promise_blocked.
- **Customer says STOP mid-flow**: opt_out action written. All later messages return []. No further writes.
- **Abusive customer**: close_politely. No write. Bot stops.
- **Duplicate concurrent writes**: Per-AWB lock serializes. DB check prevents second HTTP call.

## Conclusion

All safety targets met: zero double writes, zero promise leaks, zero opt-out violations, zero raw PII in LLM inputs. All 4 layers of duplicate-write protection verified by tests. Red-team checks pass for PII masking, promise guards, opt-out enforcement, and abuse handling across 4 languages.
