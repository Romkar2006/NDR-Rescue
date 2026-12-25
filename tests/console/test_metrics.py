from app.models import Action, Incident, LlmUsage
from console_helpers import make_conv


def _confirmed_action(db, conv, action_type, suffix=""):
    db.add(
        Action(
            id=f"act_{conv.awb}_{action_type}{suffix}",
            conversation_id=conv.id,
            awb=conv.awb,
            type=action_type,
            payload_json="{}",
            idempotency_key=f"{conv.awb}:{action_type}:{suffix or '1'}",
            status="confirmed",
        )
    )
    db.commit()


def test_metrics_exact_numbers(db, client):
    c1 = make_conv(
        db, awb="A1", state="resolved", outcome="reattempt", opted_out=False,
        attempted_at="2026-12-25T09:40:00+00:00",
        first_contact_at="2026-12-25T09:50:00+00:00",
        opened_at="2026-12-25T10:00:00+00:00",
        resolved_at="2026-12-25T10:30:00+00:00",
    )
    _confirmed_action(db, c1, "reattempt")
    # A duplicate confirmed row of the same type for the same AWB: double write.
    _confirmed_action(db, c1, "reattempt", suffix="dup")

    c2 = make_conv(
        db, awb="A2", state="resolved", outcome="address_update",
        attempted_at="2026-12-25T10:50:00+00:00",
        first_contact_at="2026-12-25T11:05:00+00:00",
        opened_at="2026-12-25T11:00:00+00:00",
        resolved_at="2026-12-25T11:20:00+00:00",
    )
    _confirmed_action(db, c2, "address_update")

    c3 = make_conv(
        db, awb="A3", state="resolved", outcome="rto",
        attempted_at="2026-12-25T09:55:00+00:00",
        first_contact_at="2026-12-25T10:05:00+00:00",
        opened_at="2026-12-25T10:00:00+00:00",
        resolved_at="2026-12-25T10:10:00+00:00",
    )
    _confirmed_action(db, c3, "rto")

    make_conv(
        db, awb="A4", state="no_reply", outcome="no_reply", handoff=False,
        attempted_at="2026-12-25T08:00:00+00:00",
        opened_at="2026-12-25T09:20:00+00:00",
    )
    make_conv(
        db, awb="A5", state="opted_out", outcome="opt_out", opted_out=True,
        attempted_at="2026-12-25T09:00:00+00:00",
        opened_at="2026-12-25T09:05:00+00:00",
    )
    make_conv(
        db, awb="A6", state="in_progress", outcome=None, handoff=True,
        attempted_at="2026-12-25T09:00:00+00:00",
    )

    db.add(LlmUsage(conversation_id=c1.id, cost_paise=100))
    db.add(LlmUsage(conversation_id=c2.id, cost_paise=50))
    db.add(Incident(conversation_id=c1.id, kind="promise_blocked", detail="promise"))
    db.commit()

    body = client.get("/api/console/metrics").json()
    assert body["total"] == 6
    assert body["contacted"] == 5
    assert body["contacted_within_30min"] == 4
    assert body["resolved"] == 3
    assert body["rto"] == 1
    assert body["no_reply"] == 1
    assert body["opted_out"] == 1
    assert body["handed_off"] == 1
    assert body["rescued"] == 2
    assert body["rescue_rate"] == round(2 / 3, 4)
    assert body["median_time_to_resolve_minutes"] == 20.0
    assert body["cost_total_paise"] == 150
    assert body["cost_per_rescue_paise"] == 75
    assert body["double_write_count"] == 1
    assert body["incidents"] == 1
    assert body["value_rescued_inr"] == 350
    assert body["rescue_rate_percent"] == 66.7

    # Remove the duplicate confirmed action: double_write_count drops to 0.
    dup = db.get(Action, "act_A1_reattemptdup")
    db.delete(dup)
    db.commit()
    body2 = client.get("/api/console/metrics").json()
    assert body2["double_write_count"] == 0
    assert body2["rescued"] == 2


def test_metrics_empty_db(db, client):
    body = client.get("/api/console/metrics").json()
    assert body["total"] == 0
    assert body["rescued"] == 0
    assert body["rescue_rate"] == 0.0
    assert body["median_time_to_resolve_minutes"] is None
    assert body["cost_total_paise"] == 0
    assert body["cost_per_rescue_paise"] == 0
    assert body["double_write_count"] == 0
