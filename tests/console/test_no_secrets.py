import json
import logging

from console_helpers import make_conv


def test_responses_and_logs_contain_no_key_or_phone(db, client, caplog):
    conv = make_conv(
        db,
        awb="AWB-SECRETS",
        tms_api_key="never-leak-key-987",
        phone="9876543210",
        customer_name="Asha Rao",
    )
    with caplog.at_level(logging.INFO):
        responses = [
            client.get("/api/console/conversations"),
            client.get(f"/api/console/conversations/{conv.id}"),
            client.post(
                f"/api/console/conversations/{conv.id}/takeover", json={"desk_name": "Ritu"}
            ),
            client.post(
                f"/api/console/conversations/{conv.id}/reply",
                json={"text": "Our team will call you shortly."},
            ),
            client.post(f"/api/console/conversations/{conv.id}/release", json={}),
            client.get("/api/console/metrics"),
            client.get("/api/console/config"),
            client.get(f"/api/chat/{conv.id}"),
        ]
    for resp in responses:
        assert resp.status_code == 200
        body = json.dumps(resp.json())
        assert "never-leak-key-987" not in body
        assert "tms_api_key" not in body

    # Logs: no API key and no phone number. The detail route returns phone
    # by design (authenticated desk UI), but the log stream must not have it.
    log_text = caplog.text
    assert "never-leak-key-987" not in log_text
    assert "9876543210" not in log_text
