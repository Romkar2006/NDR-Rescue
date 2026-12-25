# Policy rationale (WHY)

What it does: this folder decides what may happen and keeps PII safe. It
checks re-attempt dates and slots, address fields, STOP and abuse phrases,
promise words, outbound text, the final write gate, PII masking and local
address parsing.

## Why this design

- Rules decide; the LLM only talks. Every decision is a pure function, so
  a test can prove it and the owner can read one small function per rule.
- No DB, no network, no LLM imports. The policy folder can run alone. If the
  LLM fails, rules still work. `test_no_deps.py` checks this with an AST
  import scan.
- The address parser is local and rule-based. Hard rule 10 says no saved
  address or pincode goes to the LLM. A local parser keeps addresses on our
  server, costs no tokens, and needs no third-party call. It is a bonus
  showpiece for the walkthrough.
- STOP is tuned to clear opt-out phrases only. A wrong STOP silently drops a
  real parcel rescue, so the list is narrow and negatives are tested. This
  is why bare English "stop" matches only a whole message and why
  "परेशान मत करो" stays out of the Hindi STOP list (it is a gold abuse turn,
  not an opt-out).
- The promise guard works clause by clause. A refusal such as "Refund is not
  possible" contains the word refund. A simple word ban would block our own
  safe replies. Splitting on sentence marks and checking for a denial word
  in the same clause lets refusals pass and blocks offers.
- Outbound PII in untrusted text is replaced, not masked, when it is an
  address or pincode. Sending "[ADDRESS]" to a customer is confusing, so the
  filter returns a short safe fallback line. A phone number is masked with
  `[PHONE]` and passes.
- `trusted=True` exists only for local templates (for example the address
  confirmation card). The promise check still runs on trusted text.
- The write gate runs fixed checks in a fixed order. Opt-out beats everything
  except an unknown type. Duplicate check uses the same type for the AWB.
  Address writes need a pincode check result from the TMS first.
- `ParsedAddress` carries both `pincode` (valid 6 digits) and
  `pincode_candidate` (any 4-7 digits). The conversation agent can then see
  "the customer typed 5 digits" and ask to re-check, instead of asking for
  the whole address again.
- `ok` is true only when line1, landmark and a valid pincode are all found.
  This gives the conversation agent a simple ready-to-confirm signal and a
  reason code that names the missing part.

## Trade-offs

- Rule-based address parsing is strict. It matches the 3 message templates
  in each language that the seed data uses (100% on the 55 gold cases).
  Free-form addresses without commas may fail and need a human or a follow-up
  question. That is safer than guessing a wrong address.
- STOP list is conservative. Some soft opt-out phrasings may not trigger.
  The cost is one extra message; the cost of an over-eager STOP is a lost
  customer. Gold abuse phrases that look similar stay safe.
- Promise guard uses a short denial list. A strange refusal that uses none of
  the denial words could be blocked and replaced by the safe template. The
  customer still gets a correct refusal, so the cost is small.
- Adding `tzdata` as a dependency. `zoneinfo` needs a timezone database.
  Windows and slim Docker images do not ship one. Without it, IST logic
  raises an error.

## How it is tested

59 tests in `tests/policy/`:
- `test_reattempt_dates.py`, `test_slots.py`: window, Sunday, IST midnight.
- `test_stop_languages.py`, `test_abuse.py`: 4 languages, positives and
  negatives from gold data.
- `test_promise_guard.py`: offers blocked, refusals allowed, templates pass
  the guard, filter behavior for phone, pincode and address.
- `test_pii_masking.py`: phone, pincode, long number, address, nested logs,
  secret keys, safe snippet.
- `test_address_parse.py`: unit cases per language, correction turns, short
  pincode, spans, and gold accuracy on 55 cases (line1 100%, landmark 100%,
  pincode 100%).
- `test_guard_gate.py`: each gate rule and the rule order.
- `test_no_deps.py`: policy modules import only stdlib or `app.policy`.

Details and measured numbers: `docs/policy-notes.md`.
