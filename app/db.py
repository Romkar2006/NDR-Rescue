"""Database engine, sessions and table creation."""

from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


def utc_now_iso() -> str:
    """Current UTC time as an ISO string. All DB timestamps use this format."""
    return datetime.now(timezone.utc).isoformat()


class Base(DeclarativeBase):
    pass


def _build_engine():
    url = get_settings().DATABASE_URL
    connect_args = {}
    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
        if url.startswith("sqlite:///") and ":memory:" not in url:
            db_path = Path(url[len("sqlite:///"):])
            if db_path.parent != Path("."):
                db_path.parent.mkdir(parents=True, exist_ok=True)
    return create_engine(url, connect_args=connect_args)


engine = _build_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Create all tables. Safe to call more than once."""
    import app.models  # noqa: F401  (registers the tables on Base)

    Base.metadata.create_all(bind=engine)


def reset_db() -> None:
    """Drop and recreate all tables. Used by tests and the internal reset route."""
    import app.models  # noqa: F401

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
