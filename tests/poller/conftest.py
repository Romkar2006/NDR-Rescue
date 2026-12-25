import pytest

from app.db import SessionLocal, reset_db


@pytest.fixture()
def db():
    reset_db()
    session = SessionLocal()
    yield session
    session.close()
    reset_db()
