import pytest
from fastapi.testclient import TestClient

from app.db import SessionLocal, reset_db
from app.main import app


@pytest.fixture()
def db():
    reset_db()
    session = SessionLocal()
    yield session
    session.close()
    reset_db()


@pytest.fixture()
def client():
    return TestClient(app)
