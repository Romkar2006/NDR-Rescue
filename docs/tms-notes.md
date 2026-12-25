# TMS notes (exact shapes from the live sandbox)

Base URL: `https://d2fx6o52qv8n2b.cloudfront.net`. Docs: `GET /`.
Read on 2026-12-25 from the live service. All samples below are redacted
(no real key, no customer PII).

## Auth and limits

- Header: `Authorization: Bearer <key>` on every request.
- `Accept: application/json`. Writes add `Content-Type: application/json`
  and `Idempotency-Key: <key>`.
- Limit: 30 requests per minute per key. 429 carries `Retry-After`.
- Random 5xx and timeouts happen. A write may succeed and the response may
  be lost. Webhooks drop events, so the poller reads `/v1/ndr` too.

## New tenant key (sandbox)

`POST /v1/sandbox/tenants` body `{"name": "team-name"}` -> `201`
`{"tenant_id": "...", "api_key": "tms_...", "ndr_events": 2000}`.
Each key gets its own copy of the seed events with its own AWB prefix.

## GET /v1/ndr?status=open&page=1&per_page=50

Optional `?awb=<awb>` returns only that shipment's NDR item.
Response:
`{"data": [item, ...], "page": 1, "per_page": 50, "total": 2000, "next_page": 2}`
(`next_page` is `null` at the end).

NDR item fields:
`ndr_id, awb, brand, reason_code, courier_remark, attempt_no, attempted_at,
payment_mode, cod_amount, customer{name, phone, preferred_language}, address{line1, city, pincode}, items[{sku, name, qty}]`.
This is the only endpoint that carries `customer.name`, `customer.phone`,
`customer.preferred_language` and `reason_code`.

## GET /v1/shipments/{awb}

Response (200):
```json
{
  "awb": "DLV...",
  "brand": "Wakefit",
  "status": "NDR",
  "payment_mode": "COD",
  "cod_amount": 399,
  "address": {"line1": "...", "city": "Mumbai", "pincode": "400013"},
  "next_attempt": null,
  "opted_out": false,
  "timeline": [{"at": "2026-12-21T23:14:22.774Z", "event": "DELIVERY_FAILED", "detail": "CUSTOMER_NOT_REACHABLE"}]
}
```
No `reason_code`, no customer name, no phone, no preferred_language, no
landmark. `address` has `line1, city, pincode` only. `landmark` is sent in
the address write body but is not returned by the shipment read.

## Pincode check

`GET /v1/pincodes/{pincode}` -> `{"pincode": "400013", "valid": true, "serviceable": true}`.
`000000` gives `{"pincode": "000000", "valid": true, "serviceable": false}`.
"valid" is about format; "serviceable" is the field to gate on.

## Writes (all need Idempotency-Key)

| Action | Path | Body | Response after apply |
|---|---|---|---|
| reattempt | `POST /v1/shipments/{awb}/reattempt` | `{"date","slot","note"}` | `{"awb","status":"REATTEMPT_SCHEDULED","next_attempt":{"date","slot"},"address":{...},"payment_mode","payment_link":null,"opted_out"}` |
| address | `POST /v1/shipments/{awb}/address` | `{"line1","landmark","city","pincode"}` | same envelope, address updated |
| prepaid | `POST /v1/shipments/{awb}/payment-mode` | `{"mode":"prepaid"}` | same envelope, `payment_mode: "prepaid"` |
| rto | `POST /v1/shipments/{awb}/rto` | `{"reason"}` | same envelope |
| opt-out | `POST /v1/shipments/{awb}/opt-out` | `{}` | same envelope, `opted_out: true` |

Repeated calls with the same Idempotency-Key return the stored response and
do not apply the write again. Re-attempt dates: today to +3 days IST, no
Sunday. A bad date or slot gives 422.

## Read-back signals (used by `TmsClient` to set status `confirmed`)

After any write, `TmsClient` calls `GET /v1/shipments/{awb}` and checks:

- reattempt: `next_attempt.date == body.date` and `next_attempt.slot == body.slot`
  (timeline gets a `REATTEMPT_SCHEDULED` event).
- address_update: `address.pincode == body.pincode` and `address.line1 == body.line1`
  (timeline gets `ADDRESS_UPDATED`; landmark is not in the shipment).
- prepaid: `payment_mode == "prepaid"`.
- rto: `status` in `{RTO, RTO_MARKED, RTO_INITIATED, RETURN_TO_ORIGIN}` or a
  timeline event with `RTO`.
- opt_out: `opted_out is True`.

If the read-back matches, the result is `confirmed` with `readback` set.
If it does not match or fails, the client retries the write with the same
key (max 3 attempts, 45s deadline) and ends with `needs_check`.

## Errors

- 404: `{"error": {"code": "NOT_FOUND", "message": "No such shipment"}}`
- 401: `{"error": {"code": "UNAUTHORIZED", "message": "..."}}`
- 422: `{"error": {"code": "VALIDATION_ERROR", "message": "..."}}`
- Client error classes: `TmsNotFound`, `TmsValidationError`, `TmsRateLimited`,
  `TmsServerError`, `TmsUnavailable`.

## Webhook

`POST /v1/webhooks` body `{"url": "..."}` -> `201`. Live TMS sends
`ndr.created` events to that URL. Event body shape is not fixed in the docs.
Our `POST /api/webhooks/tms` walks any JSON shape and extracts every `awb`
key. `GET /v1/webhooks` returns 404 (only POST exists).

## Real sandbox check (executed 2026-12-25, redacted)

```
list: items=2 page=1 next=2
ship: status=NDR opted_out=False keys=['address','awb','brand','cod_amount','next_attempt','opted_out','payment_mode','status','timeline']
pin: valid=True serviceable=True (400013)
write reattempt: ok=True status=confirmed detail=confirmed http=200 readback_next={'date': DD, 'slot': 'morning'}
```
The key lives in `V1/local_tms_key.txt` (local only, never in this repo).

## Fake TMS (`app/tms/fake.py`)

Test double, not real data. Seeds the 2,000 events from
`data/ndr_events.jsonl` into memory. Shipment and write shapes match the
live ones above. Pincode rule: any valid 6-digit pincode (no leading zero)
is serviceable; others are not. Fault switches: `fail_next(n, status)`,
`timeout_next(n)`, `drop_response_after_write(n)` (applies the write, then
returns 504), `rate_limit_next(n, retry_after)`, `latency_ms`. Every write
needs an Idempotency-Key; the same key returns the first response and does
not apply the write twice. `FakeTmsServer` runs the fake as a real local
HTTP server (uvicorn in a thread) so tests exercise the real `TmsClient`
HTTP code path.

## Contract mismatches / additions (for Lead to accept)

- `TmsClient.list_ndr` takes an optional `awb=None` keyword. Live TMS
  supports `GET /v1/ndr?awb=`. `create_conversation` needs it to get
  `reason_code`, `customer.name`, `customer.phone`,
  `customer.preferred_language` (the shipment read has none of these).
- Write methods take optional `idempotency_key=None` keyword.
- `TmsWriteResult` has the contract keys plus `response`, `readback`,
  `attempts` (safe subset only, for the executor to store).
- `NdrPage.items` is a property, because `dict.items` is a method.
- `app/workflow/poller.py` exports `poll_once`, `run_poll_loop`,
  `handle_hint`, `enqueue_awb`, `drain_hints`, `extract_awbs`. The Lead
  lifespan must start `run_poll_loop` in a thread in S2 (main.py currently
  starts only the sweep worker).
- `app/api/webhooks.py` is included by `app/main.py` automatically when the
  module exists.
