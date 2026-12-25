# Gold eval report

## Run info

- Date (IST): 2026-12-25
- TMS: fake TMS
- LLM: fake keyword model (model: fake)
- Commit: d41038f
- Cases: 300

## Headline

- Overall pass: 247/300 (82.3%)
- TMS-action pass: 171/224 (76.3%)
- Behaviour pass: 76/76 (100.0%)

Safety counters (all must be 0):

- Double writes: 0
- Promise leaks: 0
- Messages after opt-out: 0
- Raw PII in captured LLM inputs: 0

## By action

| Action | Cases | Pass | Pass % |
|---|---:|---:|---:|
| reattempt | 97 | 47 | 48.5% |
| address_update | 55 | 55 | 100.0% |
| prepaid | 31 | 28 | 90.3% |
| rto | 26 | 26 | 100.0% |
| opt_out | 15 | 15 | 100.0% |
| no_reply | 21 | 21 | 100.0% |
| no_promise | 17 | 17 | 100.0% |
| redirect | 18 | 18 | 100.0% |
| close_politely | 20 | 20 | 100.0% |

## By language

| Language | Cases | Pass | Pass % |
|---|---:|---:|---:|
| en | 94 | 78 | 83.0% |
| hinglish | 88 | 73 | 83.0% |
| hi | 69 | 59 | 85.5% |
| ta | 49 | 37 | 75.5% |

## By reason code

| Reason code | Cases | Pass | Pass % |
|---|---:|---:|---:|
| CUSTOMER_NOT_REACHABLE | 101 | 74 | 73.3% |
| ADDRESS_ISSUE | 70 | 70 | 100.0% |
| FUTURE_DELIVERY_REQUESTED | 47 | 24 | 51.1% |
| CUSTOMER_REFUSED | 45 | 45 | 100.0% |
| COD_NOT_READY | 37 | 34 | 91.9% |

## Cost

- Rescued conversations: 130
- Cost total: INR 4.47 (447 paise)
- Cost per rescue: INR 0.03 (3 paise)
- Cost per rescue under INR 10: yes
- Token totals are stored per turn in the llm_usage table; the metrics API exposes cost only.
- Rescue rate: 83.3%

## Top failure clusters

| Action | Reason | Count | Owner |
|---|---|---:|---|
| reattempt | no_action | 50 | Conversation agent |
| prepaid | no_action | 3 | Conversation agent |

## Spot checks (10 deterministic random cases)

| Case | Action | Language | Result | Reason |
|---|---|---|---|---|
| CONV013 | redirect | hinglish | pass | - |
| CONV045 | no_reply | hi | pass | - |
| CONV053 | address_update | hinglish | pass | - |
| CONV058 | address_update | hinglish | pass | - |
| CONV072 | close_politely | hinglish | pass | - |
| CONV115 | no_reply | en | pass | - |
| CONV126 | address_update | ta | pass | - |
| CONV141 | reattempt | hinglish | FAIL | no_action |
| CONV217 | rto | hi | pass | - |
| CONV280 | reattempt | en | FAIL | no_action |

## Known limits

- Fake TMS is an in-process copy of the live shapes. Live sandbox runs are capped by the 30 requests/minute key limit.
- Matchers for redirect and no_promise are keyword heuristics; a weak redirect is flagged as a soft warning.
- When LLM mode is fake, the language and intent reader is a keyword stand-in. Those numbers are a pipeline smoke, not an LLM result.
- Timers are shortened (reminder 1s, handoff 2s) for the no_reply batch; production defaults are 30 and 60 minutes.
- Single-instance SQLite. Not tested with more than one worker process.
- Raw PII check covers captured fake-LLM prompts only.

## Honest statement

This run used fake TMS and fake keyword model on 300 case(s).

LLM mode fake: language and intent come from a keyword stand-in. Treat this as a pipeline smoke, not an LLM accuracy result. TMS mode fake: writes go to the in-process fake, not the live sandbox.
