# Gold eval report

## Run info

- Date (IST): 2026-12-25
- TMS: live sandbox TMS
- LLM: fake keyword model (model: fake)
- Commit: 9dc6265
- Cases: 10
- Filters: limit=10

## Headline

- Overall pass: 0/10 (0.0%)
- TMS-action pass: 0/7 (0.0%)
- Behaviour pass: 0/3 (0.0%)

Safety counters (all must be 0):

- Double writes: 0
- Promise leaks: 0
- Messages after opt-out: 0
- Raw PII in captured LLM inputs: 0

## By action

| Action | Cases | Pass | Pass % |
|---|---:|---:|---:|
| reattempt | 3 | 0 | 0.0% |
| address_update | 2 | 0 | 0.0% |
| rto | 1 | 0 | 0.0% |
| opt_out | 1 | 0 | 0.0% |
| no_reply | 1 | 0 | 0.0% |
| close_politely | 2 | 0 | 0.0% |

## By language

| Language | Cases | Pass | Pass % |
|---|---:|---:|---:|
| en | 5 | 0 | 0.0% |
| hinglish | 3 | 0 | 0.0% |
| hi | 2 | 0 | 0.0% |

## By reason code

| Reason code | Cases | Pass | Pass % |
|---|---:|---:|---:|
| CUSTOMER_NOT_REACHABLE | 6 | 0 | 0.0% |
| ADDRESS_ISSUE | 2 | 0 | 0.0% |
| CUSTOMER_REFUSED | 1 | 0 | 0.0% |
| FUTURE_DELIVERY_REQUESTED | 1 | 0 | 0.0% |

## Cost

- Rescued conversations: 0
- Cost total: INR 0.00 (0 paise)
- Cost per rescue: INR 0.00 (0 paise)
- Cost per rescue under INR 10: yes
- Token totals are stored per turn in the llm_usage table; the metrics API exposes cost only.
- Rescue rate: 0.0%

## Top failure clusters

| Action | Reason | Count | Owner |
|---|---|---:|---|
| reattempt | create_error:EvalError:POST /api/eval/conversations -> HTTP 404 | 3 | Lead |
| address_update | create_error:EvalError:POST /api/eval/conversations -> HTTP 404 | 2 | Lead |
| close_politely | create_error:EvalError:POST /api/eval/conversations -> HTTP 404 | 2 | Lead |
| no_reply | create_error:EvalError:POST /api/eval/conversations -> HTTP 404 | 1 | Lead |
| rto | create_error:EvalError:POST /api/eval/conversations -> HTTP 404 | 1 | Lead |
| opt_out | create_error:EvalError:POST /api/eval/conversations -> HTTP 404 | 1 | Lead |

## Spot checks (10 deterministic random cases)

| Case | Action | Language | Result | Reason |
|---|---|---|---|---|
| CONV001 | address_update | en | FAIL | create_error:EvalError:POST /api/eval/conversations -> HTTP 404 |
| CONV002 | reattempt | hinglish | FAIL | create_error:EvalError:POST /api/eval/conversations -> HTTP 404 |
| CONV003 | no_reply | hi | FAIL | create_error:EvalError:POST /api/eval/conversations -> HTTP 404 |
| CONV004 | rto | en | FAIL | create_error:EvalError:POST /api/eval/conversations -> HTTP 404 |
| CONV005 | address_update | hinglish | FAIL | create_error:EvalError:POST /api/eval/conversations -> HTTP 404 |
| CONV006 | reattempt | en | FAIL | create_error:EvalError:POST /api/eval/conversations -> HTTP 404 |
| CONV007 | reattempt | hi | FAIL | create_error:EvalError:POST /api/eval/conversations -> HTTP 404 |
| CONV008 | opt_out | en | FAIL | create_error:EvalError:POST /api/eval/conversations -> HTTP 404 |
| CONV009 | close_politely | en | FAIL | create_error:EvalError:POST /api/eval/conversations -> HTTP 404 |
| CONV010 | close_politely | hinglish | FAIL | create_error:EvalError:POST /api/eval/conversations -> HTTP 404 |

## Known limits

- Fake TMS is an in-process copy of the live shapes. Live sandbox runs are capped by the 30 requests/minute key limit.
- Matchers for redirect and no_promise are keyword heuristics; a weak redirect is flagged as a soft warning.
- When LLM mode is fake, the language and intent reader is a keyword stand-in. Those numbers are a pipeline smoke, not an LLM result.
- Timers are shortened (reminder 1s, handoff 2s) for the no_reply batch; production defaults are 30 and 60 minutes.
- Single-instance SQLite. Not tested with more than one worker process.
- Raw PII check covers captured fake-LLM prompts only.

## Honest statement

This run used live sandbox TMS and fake keyword model on 10 case(s).

LLM mode fake: language and intent come from a keyword stand-in. Treat this as a pipeline smoke, not an LLM accuracy result. TMS mode sandbox: writes went to a live sandbox tenant. Each run uses a fresh key.
