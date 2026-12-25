# Discovery note: Dellivery NDR rescue pilot

## Users and their needs

| User | Need | Fear |
|---|---|---|
| Customer (COD buyer) | Fast reply on chat, in their language. A simple fix: new slot, correct address, or pay online. | Being blamed, being spammed, losing the order. |
| NDR desk agent (40 people, Gurugram) | See every chat, jump in fast, not miss a case. | The bot makes a mess, adds work, or hides cases. |
| Ops head (Ritu) | Rescue rate, cost per rescue, control. | Brands leaving over RTO, no story for finance. |
| TMS team (Karan) | Safe reads and writes, no double-booking. | A retry books the same shipment twice. |
| Brand | Fewer returns, no false promises. | Discounts or refunds it never agreed to. |
| Legal | Private data stays out of third-party AI logs. | PII leaks, STOP ignored. |

## Today's process and the real problem

1. Courier fails first delivery (NDR) in about 18% of COD shipments.
2. NDR sits in the TMS feed. The desk loads it into a spreadsheet.
3. Agents call customers one by one. They reach about 35%.
4. The courier marks RTO before most fixes arrive (cost: INR 150–200 in freight).

Root cause: slow, manual outreach and late updates to the courier system. The customer cannot be reached in time, in their language, and the fix does not reach the courier app before return.

## What we will build

Chat (WhatsApp-style web chat) reaches the customer within 30 minutes of the NDR. One agent: NDR events from TMS (poll plus webhook) → orchestrator → chat → TMS write-back → ops console.

Per reason code:

| Reason code | First reply goal | Outcome |
|---|---|---|
| CUSTOMER_NOT_REACHABLE | Ask about the right slot | Re-attempt booked |
| ADDRESS_ISSUE | Collect line1, landmark, pincode | Pincode checked, address updated |
| FUTURE_DELIVERY_REQUESTED | Confirm preferred date and slot | Re-attempt booked |
| CUSTOMER_REFUSED | Ask why, offer fix if possible | Re-attempt or RTO confirmed |
| COD_NOT_READY | Explain prepaid option | Payment mode changed to prepaid or RTO |

Rules (fixed, not LLM): pincode check before address write. No re-attempt to +3 days, no Sundays. One reminder, then desk handoff. STOP → opt-out and never message again. No refunds, discounts, or free delivery. If the customer insists they never ordered, mark RTO. Idempotent writes only.

## Success metrics

- **RTO rate on pilot brands:** 31% → below 24% in 4 weeks.
- **Re-attempt success:** above 70%.
- **Contact within 30 min:** 100% of NDR events.
- **Median time to resolve:** under 2 hours.
- **Cost per rescued shipment:** under INR 10.
- **Safety:** zero double-bookings, zero PII in LLM logs, 100% STOP compliance.

How we measure in the pilot: replay 300 gold conversations for outcome accuracy; live desk dashboard for contacted, resolved, rescued %, time to resolve; cost log per conversation.

## Scope

**In scope:** TMS client (retry, backoff, rate limit, pagination, idempotency), chat agent in English, Hindi, Hinglish and Tamil, the five reason-code flows, TMS write-back and per-shipment timeline, ops console with takeover, safety rules, eval harness and cost tracking.

**Out of scope for 5 days:** voice calls (bonus), real WhatsApp Business API (web chat stands in), real payments (TMS payment-link call only), auto-RTO for unreachable customers, brand-level config beyond a simple JSON file (good-to-have), extra languages.

## Risks and guards

| Risk | Guard |
|---|---|
| Double re-attempt on retry | `Idempotency-Key` on every write; read state before and after write. |
| TMS 500s and lost responses | Backoff retry on reads; bounded retry on writes; read back to confirm. |
| Rate limit 429 | One queue per key, stay under 30/min, respect `Retry-After`. |
| Dropped webhook events | Poll the NDR feed on a timer; webhook is an early hint only. |
| PII in AI logs | Mask phone, address, pincode in prompts and logs; keep raw data in our store only. |
| False promise by LLM | Rules and reply templates block refund, discount, free-delivery words; eval checks. |
| Customer says STOP or is abusive | Immediate opt-out or polite close; desk handoff; no further messages. |
| Bad pincode | Serviceability check before any address write; re-ask once, then hand off. |
| Angry or off-topic customer | Handoff to desk with full context after one try. |

## Week 1 on a real rollout (what I would measure)

1. Contact rate within 30 minutes and reply rate by language and brand.
2. Outcome accuracy against the 300 gold cases (shadow-run first, no writes).
3. Re-attempt success rate and RTO rate against a control group of untouched NDRs.
4. Median time to resolve; share of chats the desk takes over.
5. Cost per rescued shipment; duplicate-write count (must be 0); STOP latency (must be same minute).
