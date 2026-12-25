# Conversation agent rationale (Agent 03)

## What it does

`TurnRunner` takes one customer message and returns an `AgentReply`:
outbound texts, new state, outcome, handoff/opt-out flags, an incident, the
detected language and per-message meta. It talks to nothing directly. All I/O
goes through the `llm`, `pin_check` and `execute` callbacks that the lifecycle
passes in.

## Why rules first

For every customer turn, local policy checks run before the LLM:

1. `detect_stop` -> opt-out write, then a one-line confirmation.
2. `detect_abuse` -> polite close, hand off to the desk, no write.
3. `asks_for_promise` -> deny line from policy. No offer, no write.
4. `parse_address_local` -> line1, landmark, pincode and draft merging.
5. `validate_reattempt`, `validate_address_parts` -> dates and slots.

The LLM reads language and intent only. It never picks the action and never
writes the customer text. If the LLM is wrong about intent, the rules still
hold: a date is checked, an address is checked, a write needs `execute()` to
confirm. If the LLM is down, the agent sends a safe template, hands off to the
desk and records `llm_failed`. No TMS write happens in that turn.

## Why stateless turns

`TurnRunner` keeps no memory between turns. Pending values (a date and slot
waiting for YES, an address card waiting for YES, an address draft missing a
pincode) live in `messages.meta_json`, stored by the lifecycle. `AgentContext`
carries the last messages and their meta. Any turn can run in a new process
and reach the same result. No hidden state means no drift between workers.

`AgentReply.message_meta` is the one contract addition (already in CONTRACT
v1.1). The pending values are server-side only: they are never sent to the
LLM (the LLM history is masked text, sender and no meta) and never logged.

## Why local address parsing

Address data is the most sensitive PII in the parcel. Sending it to a
third-party LLM puts it in provider logs. The local parser (Agent 02) finds
line1, landmark and pincode with regex and language markers. The LLM sees
`[ADDRESS]` and `[PIN]` only. The confirmation card is built from the parsed
values, not from any LLM text. Tests check that no raw phone, pincode, name
or address text reaches the LLM prompt.

## Why fixed templates and a tiny JSON schema

All customer-facing text comes from `replies.py` in four languages. That
gives one place to review tone and promise words, exact confirmation text
with ISO date and slot, and zero chance that an LLM writes "we will refund
you". The LLM call returns one small JSON object:

```json
{"language": "en|hi|hinglish|ta",
 "intent": "provide_slot|provide_address|confirm_yes|confirm_no|wants_prepaid|refuses|never_ordered|asks_question|off_topic|other",
 "day_offset": 0, "weekday": null, "slot": null,
 "question_topic": "delivery|price|other|null", "reply_text": null}
```

A bad reply gets one repair retry with the validation error. Then `LlmError`.
`reply_text` is used only for unclear messages, and only after the outbound
guard; a promise or phone in it is blocked or masked.

## Language choice

Script wins: Devanagari -> `hi`, Tamil script -> `ta`, strong Hinglish
markers -> `hinglish`. Otherwise the LLM language is used, else the saved
conversation language, else English. Every opening, confirmation and done
message exists in all four languages. Slot words and weekdays are shown in
the customer's language or script; ISO dates stay numeric.

## Outbound guard last

Every message passes `policy.filter_outbound` before it is returned. Local
templates are marked trusted for the address/PIN check (the confirmation card
must show the pincode) but still get the promise check. LLM text is untrusted:
PII is replaced with a safe template and a phone is masked to `[PHONE]`.
Blocked promise -> safe deny line and `incident="promise_blocked"`.

## State machine map

| Situation | new_state | outcome | handoff | opted_out |
|---|---|---|---|---|
| Opening sent | contacted | None | false | false |
| Waiting for details | in_progress | None | false | false |
| Action confirmed | resolved | action type | false | false |
| Write unconfirmed | current (None) | None | true | false |
| STOP confirmed | opted_out | opt_out | false | true |
| STOP not confirmed | opted_out | opt_out | true (incident write_unconfirmed) | true |
| Abuse | closed_polite | close_politely | true | false |
| Never-ordered RTO | resolved | rto | false | false |
| Second stale date try / second off-topic | handed_off | handed_off | true | false |
| LLM failed | current | None | true (incident llm_failed) | false |

## Trade-offs

- **Templates over free LLM wording.** Less natural on unusual messages, but
  deterministic, promise-safe, cheap (one tiny call) and testable. An LLM
  draft is allowed only for unclear messages, behind the guard.
- **Fake LLM is keyword-based.** Good for pipeline tests and offline runs.
  It is not an accuracy benchmark. Live LLM runs are the real measure.
- **Weekday names stay English.** Clear and unambiguous in all four
  languages; native weekday words are a nice-to-have later.
- **Second failure hands off instead of looping.** A customer who gives two
  invalid dates or two off-topic messages goes to the desk. Safer than a
  chatbot fight.
- **Pending address values live in `meta_json`.** Needed to survive the
  masked history. They are DB-only, not logs, not LLM prompts. This matches
  raw message text already stored for the desk UI.

## Files

- `app/agent/types.py`: `AgentContext`, `AgentReply`
- `app/agent/replies.py`: 4-language templates, language detection, YES/NO
- `app/agent/llm.py`: `LlmClient` (openai / anthropic), `FakeLlmClient`, schema
- `app/agent/address.py`: parser helpers, draft merge
- `app/agent/turn.py`: `TurnRunner`
- `tests/agent/`: 79 tests
- `tests/fixtures/fake_llm.json`: keyword tables for the fake LLM
