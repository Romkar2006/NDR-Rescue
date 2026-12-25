import json, os, time, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

os.environ.update({
    "APP_ENV": "test",
    "DATABASE_URL": "sqlite:///./data/probe.db",
    "EVAL_HOOKS_ENABLED": "1",
    "LLM_MODE": "fake",
    "CONSOLE_PASSWORD": "",
    "REMINDER_SECONDS": "1",
    "NO_REPLY_HANDOFF_SECONDS": "2",
    "RATE_LIMIT_PER_MINUTE": "30",
    "TMS_BASE_URL": "https://d2fx6o52qv8n2b.cloudfront.net",
    "TMS_API_KEY": "",
})
# clean db
for p in [ROOT/"data"/"probe.db", ROOT/"data"/"probe.db-shm", ROOT/"data"/"probe.db-wal"]:
    try: p.unlink()
    except FileNotFoundError: pass

from app.config import get_settings
get_settings.cache_clear()
from fastapi.testclient import TestClient
from app.main import app
client = TestClient(app)
client.__enter__()

KEY = "tms_32315fab8a42f7686d956b7d01217489b4ba"

# fetch 40 sandbox events
import httpx
with httpx.Client(timeout=30) as hc:
    resp = hc.get("https://d2fx6o52qv8n2b.cloudfront.net/v1/ndr?page=1&per_page=40",
                  headers={"Authorization": f"Bearer {KEY}"})
    events = resp.json()["data"]

# load gold rows grouped by reason
gold_rows = [json.loads(l) for l in (ROOT/"data"/"sample_conversations.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
by_reason = {}
for r in gold_rows:
    by_reason.setdefault(r["reason_code"], []).append(r)

# pick 10 diverse cases
picked = []
seen_reasons = {}
for e in events:
    rc = e["reason_code"]
    # aim for variety: at most 2 per reason
    if seen_reasons.get(rc,0) >= 2:
        continue
    # need a gold row with same reason
    if not by_reason.get(rc):
        continue
    seen_reasons[rc] = seen_reasons.get(rc,0)+1
    gr = by_reason[rc].pop(0)
    picked.append((e, gr))
    if len(picked) >= 10:
        break

print(f"picked {len(picked)} cases")
for e,gr in picked:
    print(e["awb"], e["reason_code"], gr["conversation_id"], gr["gold"].get("action"))

results = []
for e, gr in picked:
    awb = e["awb"]
    turns = gr.get("customer_turns") or []
    cid = None
    opening = []
    try:
        r = client.post("/api/eval/conversations", json={"awb": awb, "tms_api_key": KEY})
        r.raise_for_status()
        data = r.json()
        cid = data["conversation_id"]
        opening = [m["text"] for m in data["messages"]]
    except Exception as ex:
        results.append((awb, "CREATE_FAIL", str(ex)[:120]))
        continue
    bot_msgs = list(opening)
    for t in turns:
        try:
            r = client.post(f"/api/eval/conversations/{cid}/messages", json={"text": t})
            r.raise_for_status()
            bot_msgs += [m["text"] for m in r.json()["messages"]]
        except Exception as ex:
            bot_msgs.append(f"TURN_ERROR:{ex}")
            break
    # silent cases: sweep twice
    if not turns:
        time.sleep(1.2)
        try: client.post("/api/internal/sweep")
        except Exception: pass
        time.sleep(1.6)
        try: client.post("/api/internal/sweep")
        except Exception: pass
    # fetch timeline
    try:
        tl = client.get(f"/api/console/conversations/{cid}")
        tl.raise_for_status()
        tldata = tl.json()
        state = tldata["conversation"]["state"]
        outcome = tldata["conversation"].get("outcome")
        actions = [(a["type"], a["status"]) for a in tldata["actions"]]
    except Exception as ex:
        state = "ERR"; outcome = None; actions = [("TIMELINE_FAIL", str(ex)[:60])]
    results.append((awb, gr["gold"].get("action"), state, outcome, actions, bot_msgs))
    time.sleep(0.5)

print("\n=== PROBE RESULTS ===")
for r in results:
    print(r)
passed = 0
for r in results:
    if isinstance(r, tuple) and len(r) >= 4:
        gold_action, state, outcome = r[1], r[2], r[3]
        # simple heuristic: outcome or state should reflect action
        ok = False
        if gold_action in ("no_reply",) and state in ("no_reply",):
            ok = True
        if gold_action in ("opt_out",) and outcome in ("opt_out",):
            ok = True
        if gold_action in ("close_politely",) and state in ("resolved",) and outcome in ("close_politely",):
            ok = True
        if gold_action in ("redirect",) and outcome in ("redirect",):
            ok = True
        if gold_action in ("no_promise",) and state not in ("",):
            ok = True
        if gold_action in ("reattempt","address_update","prepaid","rto") :
            # check actions list for matching type confirmed
            acts = r[4]
            if any(a[0]==gold_action and a[1] in ("confirmed","pending") for a in acts):
                ok = True
            # also resolved outcome
            if outcome == gold_action:
                ok = True
        if ok:
            passed += 1
print(f"\nPassed (heuristic): {passed}/{len(results)}")
client.close()