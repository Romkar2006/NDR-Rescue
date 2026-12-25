from app.models import Action, Incident, Message
from console_helpers import make_conv


def _add_msg(db, conv, text, sender="customer", direction="in"):
    msg = Message(
        conversation_id=conv.id,
        direction=direction,
        sender=sender,
        text=text,
        masked_text=text,
    )
    db.add(msg)
    db.commit()
    return msg


def test_rows_sorted_by_rto_deadline_with_none_last(db, client):
    c_late = make_conv(db, awb="AWB-LATE", rto_deadline_at="2026-12-26T12:00:00+00:00")
    c_early = make_conv(db, awb="AWB-EARLY", rto_deadline_at="2026-12-25T12:00:00+00:00")
    c_none = make_conv(db, awb="AWB-NONE", rto_deadline_at=None)
    c_mid = make_conv(db, awb="AWB-MID", rto_deadline_at="2026-12-25T18:00:00+00:00")

    resp = client.get("/api/console/conversations")
    assert resp.status_code == 200
    rows = resp.json()["items"]
    assert [r["awb"] for r in rows] == ["AWB-EARLY", "AWB-MID", "AWB-LATE", "AWB-NONE"]
    assert c_early.id == rows[0]["id"]
    assert c_none.id == rows[3]["id"]
    assert c_late.id == rows[2]["id"]
    assert c_mid.id == rows[1]["id"]


def test_filters_state_brand_search(db, client):
    a = make_conv(db, awb="AWB111", brand="Wakefit", state="resolved", customer_name="Asha Rao")
    b = make_conv(db, awb="AWB222", brand="Plum", state="in_progress", customer_name="Ravi Kumar")
    make_conv(db, awb="AWB333", brand="Wakefit", state="in_progress", customer_name="Meera Das")

    by_state = client.get("/api/console/conversations?state=in_progress").json()["items"]
    assert {r["awb"] for r in by_state} == {"AWB222", "AWB333"}

    by_brand = client.get("/api/console/conversations?brand=Plum").json()["items"]
    assert [r["awb"] for r in by_brand] == ["AWB222"]

    by_q_awb = client.get("/api/console/conversations?q=awb333").json()["items"]
    assert [r["awb"] for r in by_q_awb] == ["AWB333"]

    by_q_name = client.get("/api/console/conversations?q=asha").json()["items"]
    assert [r["awb"] for r in by_q_name] == ["AWB111"]
    assert a.id and b.id


def test_last_message_preview_first_80_chars(db, client):
    conv = make_conv(db, awb="AWB-PREVIEW")
    long_text = "x" * 120
    _add_msg(db, conv, "first", sender="bot", direction="out")
    _add_msg(db, conv, long_text)
    row = client.get("/api/console/conversations").json()["items"][0]
    assert row["last_message_preview"] == "x" * 80


def test_needs_attention_rules(db, client):
    handoff = make_conv(db, awb="AWB-HANDOFF", handoff=True)
    no_reply = make_conv(db, awb="AWB-NOREPLY", state="no_reply")
    unconfirmed = make_conv(db, awb="AWB-UNCONF")
    db.add(
        Action(
            id="act_unconf",
            conversation_id=unconfirmed.id,
            awb=unconfirmed.awb,
            type="reattempt",
            payload_json="{}",
            idempotency_key="k1",
            status="needs_desk",
        )
    )
    db.commit()
    incident_conv = make_conv(db, awb="AWB-INCIDENT")
    db.add(
        Incident(
            conversation_id=incident_conv.id,
            kind="write_unconfirmed",
            detail="reattempt",
        )
    )
    resolved = make_conv(db, awb="AWB-RESOLVED", state="resolved", outcome="reattempt")
    paused_customer = make_conv(db, awb="AWB-PAUSED", bot_paused=True)
    _add_msg(db, paused_customer, "Are you there?")
    paused_desk_replied = make_conv(db, awb="AWB-PAUSED-REPLIED", bot_paused=True)
    _add_msg(db, paused_desk_replied, "Hello from desk", sender="desk", direction="out")
    normal = make_conv(db, awb="AWB-NORMAL")

    rows = {r["awb"]: r for r in client.get("/api/console/conversations").json()["items"]}
    assert rows["AWB-HANDOFF"]["needs_attention"] is True
    assert rows["AWB-NOREPLY"]["needs_attention"] is True
    assert rows["AWB-UNCONF"]["needs_attention"] is True
    assert rows["AWB-INCIDENT"]["needs_attention"] is True
    assert rows["AWB-RESOLVED"]["needs_attention"] is False
    assert rows["AWB-PAUSED"]["needs_attention"] is True
    assert rows["AWB-PAUSED-REPLIED"]["needs_attention"] is False
    assert rows["AWB-NORMAL"]["needs_attention"] is False

    only_attention = client.get("/api/console/conversations?needs_attention=true").json()["items"]
    assert {r["awb"] for r in only_attention} == {
        "AWB-HANDOFF", "AWB-NOREPLY", "AWB-UNCONF", "AWB-INCIDENT", "AWB-PAUSED",
    }
    not_attention = client.get("/api/console/conversations?needs_attention=false").json()["items"]
    assert "AWB-NORMAL" in {r["awb"] for r in not_attention}
    assert "AWB-HANDOFF" not in {r["awb"] for r in not_attention}
    assert handoff.id and no_reply.id and resolved.id
