import logging

from app.workflow.actions import execute_action

from action_helpers import make_conv, valid_date


def test_logs_from_a_full_write_flow_have_no_pii(db, fake, tms, caplog):
    conv = make_conv(db)
    action = {"type": "reattempt", "payload": {"date": valid_date(), "slot": "morning", "note": ""}}
    with caplog.at_level(logging.INFO, logger="app.tms.client"):
        out = execute_action(db, tms, conv, action)
    assert out["ok"] and out["confirmed"]

    text = caplog.text
    assert "tms POST /v1/shipments/{awb}/reattempt attempt=" in text
    assert "tms GET /v1/shipments/{awb} attempt=" in text
    for secret in ("test-key", "9000000001", "Test User", "Civil Lines", "400013"):
        assert secret not in text
