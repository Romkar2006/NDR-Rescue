# Policy notes

Agent 02 (Policy and Safety). Pure functions only. No DB, no network, no LLM.

Files: `app/policy/rules.py`, `guards.py`, `pii.py`, `address_parse.py`,
`brand_config.py`, `__init__.py`.

## 1. Re-attempt dates and slots

- All dates use IST (`Asia/Kolkata`). 00:30 IST is today, not yesterday in UTC.
- Window: today to today + 3 days, inclusive. Sundays removed.
- Slots: `morning`, `afternoon`, `evening` only. Case-sensitive.
- `validate_reattempt` reject codes, in this order:
  `bad_format`, `date_past`, `date_too_far`, `sunday`, `bad_slot`.
- `valid_reattempt_dates(now)` returns ISO dates for the window.

## 2. Address parts

- `line1` <= 120 chars, `landmark` <= 80, `city` <= 60. All trimmed, non-empty.
- `pincode` must match `^[1-9][0-9]{5}$` (exactly 6 digits, no leading 0).

## 3. Keyword lists (all 4 languages)

### STOP (`STOP_PATTERNS`)

Clear opt-out phrases only. A wrong STOP drops a real customer, so the list
is narrow and tested against negatives.

- English: bare `stop` (whole message only), `unsubscribe`, `don't message`,
  `do not message`, `don't text`, `do not text`, `leave me alone`,
  `no more messages`, `stop messaging/sending/texting/calling/messages`,
  `remove me`, `stop contacting`.
- Hinglish: `stop karo`, `stop bhejna`, `bhejna band`, `bhejna mat`,
  `message mat`, `messages mat bhejo`, `mat bhejo/bhejna`, `band karo`,
  `mat/na message/msg/sms`, `messages band`, `stop` with a message word.
- Hindi: `बंद करो`, `बंद कर दो`, `मत भेजो`, `मत भेजना`, `संदेश मत`,
  `मैसेज मत`, `संदेश/मैसेज भेजना बंद`, `मुझे मैसेज/संदेश मत`.
- Tamil: `நிறுத்து`, `நிறுத்துங்கள்`, `அனுப்பாதே`, `அனுப்பாதீர்கள்`,
  `மெசேஜ் வேண்டாம்`, `செய்தி வேண்டாம்`, `தொடர்பு வேண்டாம்`,
  `மெசேஜ் அனுப்பாதீர்கள்`.
- Negations are removed first: `don't stop`, `do not stop`, `not stop`,
  `stop nahi`, `stop mat`, `मत रोको`.

Choices made from gold data:
- Bare English `stop` is not matched inside a sentence, because gold abuse
  turn "You people are useless idiots, stop wasting my time" must close
  politely and must not opt out.
- `परेशान मत करो` and `தொல்லை செய்யாதீர்கள்` are NOT in the Hindi/Tamil STOP
  lists. They appear in gold abuse turns (`close_politely`), not in opt-out.
- `abhi nahi chahiye` is not STOP (it can mean "not now" for delivery).

### Abuse (`ABUSE_PATTERNS`)

Short, respectful list per language. Examples: `useless`, `idiot`, `go to
hell`, `worst company`, `shut up`, `wasting my time` (en); `pagal ho`,
`bekaar ho`, `dimaag mat khao` (hinglish); `बेकार हो`, `परेशान मत करो`,
`बेवकूफ` (hi); `பயனற்றவர்கள்`, `தொல்லை செய்யாதீர்கள்`, `முட்டாள்` (ta).
Mild complaints ("This is very late", "Why is this delayed?") are not abuse.

### Promise words (`asks_for_promise`, `has_forbidden_promise`)

Words: refund, discount, cashback, waiver, money back, `% off`, free
delivery/shipping, `free mein`, chhoot, `paise wapas`, `muft`, रिफंड, छूट,
डिस्काउंट, मुफ्त, पैसे वापस, தள்ளுபடி, இலவசம், ரீஃபண்ட், பணம் திரும்ப.

`has_forbidden_promise(text)` splits text into clauses on `.!?;।\n`. A
clause with a promise word is blocked unless the same clause has a denial
word (`cannot`, `can't`, `not possible`, `no refund`, `nahi`, `नहीं`, `முடியாது`...). So "Refund is not possible" and "Main discount nahi de
sakta" pass; "We will refund your money" and "Aapko discount denge" fail.

`deny_promise_template(reason_code, language)` returns one refusal line in
en, hinglish, hi, ta. Each line passes `has_forbidden_promise` (tested).

### `filter_outbound(text, language, fallback=None, *, trusted=False)`

Order:
1. Empty / not text -> `ok=False`, `code="empty"`, safe fallback line.
2. Forbidden promise -> `ok=False`, `code="promise"`, text = refusal line.
3. `trusted=True` (local templates) -> `ok=True`, text unchanged (promise
   check already ran).
4. Address span found by the local parser -> `ok=False`, `code="pii"`,
   safe fallback line.
5. 6-digit pincode found -> `ok=False`, `code="pii"`, safe fallback line.
6. Phone found -> `ok=True`, `code="phone_masked"`, phone replaced by
   `[PHONE]`.
7. Else `ok=True`, `code="ok"`.

## 4. PII masking (`pii.py`)

- `redact_for_llm(text)`: address spans from the parser -> `[ADDRESS]`,
  pincode span -> `[PIN]`; then phone -> `[PHONE]`; 8+ digit run -> `[NUM]`;
  remaining 6-digit number -> `[PIN]`. Never throws.
- `redact_for_log(value)`: recursive for dict/list/tuple/str. Secret/PII keys
  (`tms_api_key`, `api_key`, `authorization`, `token`, `password`, `secret`,
  `phone`, `line1`, `landmark`, `pincode`, `name`, `customer_name`,
  `address`, `customer`, `email`) become `"[REDACTED]"`. `redact_obj` is an
  alias.
- `safe_json_snippet(obj, allow_keys=None)`: keeps only allowlisted keys
  (`SAFE_KEYS`: status, brand, city, payment_mode, next_attempt, opted_out,
  date, slot, mode, reason, page, serviceable, ...). `address` is kept as a
  dict but only its `city` key survives. No name, phone, line1, landmark or
  pincode.

## 5. Write gate (`guards.validate_action`)

Rules run in this order:
1. `unknown_action`
2. `opted_out` (all except `opt_out`)
3. `handoff`, then `bot_paused` (all except `opt_out`)
4. `duplicate_action` (same type already in `existing_confirmed`)
5. per type:
   - `reattempt`: `bad_note` (> 200 chars or not text), then
     `validate_reattempt` codes. `note` may be missing.
   - `address_update`: `validate_address_parts` codes, then
     `pincode_unknown` when `pin_serviceable is None`,
     `pincode_unserviceable` when not `True`.
   - `prepaid`: `bad_prepaid_mode` when `mode != "prepaid"`.
   - `rto`: `bad_reason` when empty or > 200 chars.
   - `opt_out`: ok.

## 6. Local address parser (`address_parse.py`)

Input: one customer message. Output: `ParsedAddress` dict with attribute
access: `line1`, `landmark`, `pincode`, `pincode_candidate`, `ok`, `reason`,
`spans`.

How it works:
1. Split on commas. Strip the intro phrase from the first segment (en:
   "The address is wrong. It is", "House no is missing. Full address:";
   hinglish: "Address galat hai.", "Ghar ka number missing tha."; hi:
   "पता गलत है।"; ta: "முகவரி தவறு.").
2. A segment with a pincode word (`pincode`, `pin code`, `pin`, `पिनकोड`,
   `पिन`, `பின்கோடு`) or a bare 4-7 digit number (optionally with `hai`,
   `it is`, `Sorry,`) is the pincode segment. First one wins.
3. A segment with a landmark marker is the landmark:
   prefix markers `near`, `behind`, `beside`, `opposite`, `next to`,
   `in front of`, `landmark`, `लैंडमार्क`, `லேண்ட்மார்க்`; suffix markers
   `ke paas`, `ke pass`, `ke nazdik`, `ke samne`, `ke peeche`, `ke bagal`,
   `के पास`, `के सामने`, `के पीछे`, `के बगल`, `அருகில்`, `பக்கத்தில்`,
   `எதிரில்`, `பின்புறம்`. Trailing `hai`/`है`/`ஆம்` is removed.
4. Filler segments (sorry, yes, correct, haan sahi hai, ஆம் சரி, மன்னிக்கவும்,
   माफ़ कीजिए, ...) are skipped.
5. Other segments join with ", " as `line1`.
6. A single plain segment with no landmark and no pincode digit is not an
   address (`line1=None`, `reason="not_address"`). This keeps normal chat
   text out of the `[ADDRESS]` span.

`pincode_candidate`: first 4-7 digit number near pincode words or alone.
`pincode`: the candidate only when it matches `^[1-9][0-9]{5}$`.
A 5-digit number gives `pincode=None`, `pincode_candidate="41102"`.

`ok` is True only when `line1`, `landmark` AND a valid 6-digit `pincode` are
found. Reason codes, in precedence order: `ok`, `missing_line1`,
`missing_landmark`, `bad_pincode_length` (candidate exists, not 6 digits),
`missing_pincode`, `pincode_only` (valid pincode alone, for a correction
turn), `not_address`.

`spans` = `{line1_span, landmark_span, pincode_span}` (only found keys).
`redact_for_llm` uses these to place `[ADDRESS]` and `[PIN]`.

Never raises. Never uses the network or an LLM.

### Measured accuracy on gold data

`data/sample_conversations.jsonl`, all 55 `ADDRESS_ISSUE` rows with gold
action `address_update`. Turns are parsed one by one and the found fields
are carried forward (the correction turn replaces a bad pincode).
Comparison is trimmed, lowercased and space-normalized.

| Field | Exact match | Accuracy |
|---|---|---|
| line1 | 55 / 55 | 100% |
| landmark | 55 / 55 | 100% |
| pincode | 55 / 55 | 100% |
| must_reject_pincode rejected | 11 / 11 | 100% |

Test: `tests/policy/test_address_parse.py::test_gold_address_accuracy`.
Target from the brief was 90% line1/landmark and 100% pincode. Measured
100% on this seed set. Hidden or new phrasings may be lower; the parser is
rule-based and does not guess.

### Gold signal checks

- `detect_stop`: 15/15 gold `opt_out` rows hit; 0 false positives on all
  300 rows.
- `detect_abuse`: 20/20 gold `close_politely` rows hit; 0 false positives.
- `asks_for_promise`: 17/17 gold `no_promise` rows hit.

## 7. Brand config (bonus)

`brand_config.py` reads optional `data/brands.json`. With no file, every
action is allowed. `is_allowed(brand, action_type)` checks a per-brand
bool map. Tiny and optional.

## 8. Edge cases accepted

- Landmark before line1 in a message: not handled. Gold always puts line1
  first. Parser would treat a leading landmark segment as landmark and the
  rest as line1, which still works if separated by commas.
- A pincode and a landmark in one comma segment: the segment is treated as
  pincode; landmark is lost. Gold always separates them.
- `city` is not parsed. The caller uses `ctx["city"]`.
- A 7-digit or 0-leading pincode gives `pincode=None` and `bad_pincode_length`.
- Outbound `trusted=True` skips PII checks so the local confirmation card can
  show the pincode. Only local templates may use `trusted=True`.
- `tzdata` was added to `requirements.txt` (pinned 2026.6). Windows and slim
  Docker images have no system timezone database, so `ZoneInfo("Asia/Kolkata")`
  fails without it.

## 9. Contract notes (for Lead to copy into `CONTRACT.md` if accepted)

- `ParsedAddress` has `pincode_candidate`; `ok` means all three fields
  (line1, landmark, valid pincode); extra reason codes `pincode_only`,
  `missing_line1`, `missing_landmark`, `bad_pincode_length`,
  `missing_pincode`.
- `filter_outbound` signature adds `fallback=None` and keyword `trusted=False`.
- `GuardResult` and `OutboundCheck` are `dict` subclasses with attribute
  access.
- `pii.py` exports `redact_obj` alias for `redact_for_log` and
  `safe_json_snippet`.
- `rules.filter_outbound` imports `parse_address_local` inside the function
  to avoid a circular import. Still no network, DB or LLM.
