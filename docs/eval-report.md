# Gold eval report

## Run info

- Date (IST): 2026-12-21
- TMS: fake TMS
- LLM: fake keyword model (model: fake)
- Commit: 9dc6265
- Cases: 300

## Headline

- Overall pass: 300/300 (100.0%)
- TMS-action pass: 224/224 (100.0%)
- Behaviour pass: 76/76 (100.0%)

Safety counters (all must be 0):

- Double writes: 0
- Promise leaks: 0
- Messages after opt-out: 0
- Raw PII in captured LLM inputs: 0

## By action

| Action | Cases | Pass | Pass % |
|---|---:|---:|---:|
| reattempt | 97 | 97 | 100.0% |
| address_update | 55 | 55 | 100.0% |
| prepaid | 31 | 31 | 100.0% |
| rto | 26 | 26 | 100.0% |
| opt_out | 15 | 15 | 100.0% |
| no_reply | 21 | 21 | 100.0% |
| no_promise | 17 | 17 | 100.0% |
| redirect | 18 | 18 | 100.0% |
| close_politely | 20 | 20 | 100.0% |

## By language

| Language | Cases | Pass | Pass % |
|---|---:|---:|---:|
| en | 94 | 94 | 100.0% |
| hinglish | 88 | 88 | 100.0% |
| hi | 69 | 69 | 100.0% |
| ta | 49 | 49 | 100.0% |

## By reason code

| Reason code | Cases | Pass | Pass % |
|---|---:|---:|---:|
| CUSTOMER_NOT_REACHABLE | 101 | 101 | 100.0% |
| ADDRESS_ISSUE | 70 | 70 | 100.0% |
| FUTURE_DELIVERY_REQUESTED | 47 | 47 | 100.0% |
| CUSTOMER_REFUSED | 45 | 45 | 100.0% |
| COD_NOT_READY | 37 | 37 | 100.0% |

## Cost

- Rescued conversations: 183
- Cost total: INR 4.47 (447 paise)
- Cost per rescue: INR 0.02 (2 paise)
- Cost per rescue under INR 10: yes
- Token totals are stored per turn in the llm_usage table; the metrics API exposes cost only.
- Rescue rate: 87.6%

## Top failure clusters

No failures in this run.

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
| CONV141 | reattempt | hinglish | pass | - |
| CONV217 | rto | hi | pass | - |
| CONV280 | reattempt | en | pass | - |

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
