"""Eval hook contract tests: 404 when the flag is off, routes exist when on."""

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app


@pytest.fixture(autouse=True)
def _clear_settings_cache():
    yield
    get_settings.cache_clear()


def test_hooks_return_404_when_flag_off(monkeypatch):
    monkeypatch.setenv("EVAL_HOOKS_ENABLED", "0")
    get_settings.cache_clear()
    client = TestClient(app)

    assert (
        client.post(
            "/api/eval/conversations", json={"awb": "AWB1", "tms_api_key": "key"}
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/eval/conversations/conv_x/messages", json={"text": "hi"}
        ).status_code
        == 404
    )
    assert client.post("/api/internal/sweep").status_code == 404
    assert client.post("/api/internal/reset").status_code == 404


def test_hooks_validate_body_when_flag_on(monkeypatch):
    monkeypatch.setenv("EVAL_HOOKS_ENABLED", "1")
    get_settings.cache_clear()
    client = TestClient(app)

    # Routes exist: a bad body gives 422, not 404.
    assert client.post("/api/eval/conversations", json={}).status_code == 422
    assert (
        client.post(
            "/api/eval/conversations", json={"awb": "AWB1", "tms_api_key": "  "}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/eval/conversations/conv_x/messages", json={"text": ""}
        ).status_code
        == 422
    )
    assert client.post("/api/internal/reset").status_code == 200
