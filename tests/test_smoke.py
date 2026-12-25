"""S0 smoke tests: app starts, health works, all six tables exist."""

from fastapi.testclient import TestClient
from sqlalchemy import inspect

from app.db import engine, init_db
from app.main import app

TABLES = {
    "ndr_seen",
    "conversations",
    "messages",
    "actions",
    "llm_usage",
    "incidents",
}


def test_healthz_returns_ok():
    with TestClient(app) as client:
        resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}


def test_all_six_tables_exist():
    init_db()
    names = set(inspect(engine).get_table_names())
    assert TABLES <= names
