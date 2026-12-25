from console_helpers import console_password, make_conv


def test_no_auth_401_wrong_401_right_200(db, client):
    make_conv(db, awb="AWB-AUTH")
    with console_password("desk-secret"):
        no_auth = client.get("/api/console/conversations")
        assert no_auth.status_code == 401
        assert "WWW-Authenticate" in no_auth.headers

        wrong_user = client.get("/api/console/conversations", auth=("admin", "desk-secret"))
        assert wrong_user.status_code == 401

        wrong_pw = client.get("/api/console/conversations", auth=("desk", "wrong"))
        assert wrong_pw.status_code == 401

        ok = client.get("/api/console/conversations", auth=("desk", "desk-secret"))
        assert ok.status_code == 200
        assert len(ok.json()["items"]) == 1

        # Every console route is protected.
        conv_id = ok.json()["items"][0]["id"]
        for method, path, payload in (
            ("get", f"/api/console/conversations/{conv_id}", None),
            ("get", "/api/console/metrics", None),
            ("get", "/api/console/config", None),
            ("post", f"/api/console/conversations/{conv_id}/takeover", {"desk_name": "Ritu"}),
        ):
            fn = getattr(client, method)
            resp = fn(path, json=payload) if payload is not None else fn(path)
            assert resp.status_code == 401, path


def test_empty_password_is_open(db, client):
    with console_password(""):
        resp = client.get("/api/console/conversations")
        assert resp.status_code == 200
        assert client.get("/api/console/metrics").status_code == 200
        assert client.get("/api/console/config").status_code == 200


def test_config_shape(db, client):
    make_conv(db, awb="AWB-CFG", brand="Wakefit")
    body = client.get("/api/console/config").json()
    assert body["brands"] == ["Wakefit"]
    assert len(body["reason_codes"]) == 5
    assert body["languages"] == ["en", "hinglish", "hi", "ta"]
    assert body["slots"] == ["morning", "afternoon", "evening"]
    assert isinstance(body["valid_dates"], list) and len(body["valid_dates"]) >= 3
    assert body["rto_cost_inr"] == 175
