"""Database engine and session management."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.exc import IntegrityError, ProgrammingError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker


class Base(DeclarativeBase):
    """Base class for all ORM models."""


def build_engine(database_url: str) -> Engine:
    is_sqlite = database_url.startswith("sqlite")
    # Hosted Postgres poolers (Neon on Vercel) run in transaction mode, where server-side
    # prepared statements can break; psycopg skips them with prepare_threshold=None.
    connect_args: dict[str, object] = (
        {"check_same_thread": False} if is_sqlite else {"prepare_threshold": None}
    )
    engine = create_engine(
        database_url, connect_args=connect_args, pool_pre_ping=True, pool_recycle=300
    )
    if is_sqlite:
        # SQLite ignores foreign keys unless this pragma is set per connection.
        @event.listens_for(engine, "connect")
        def _enable_fk(dbapi_connection, _record):  # type: ignore[no-untyped-def]
            dbapi_connection.execute("PRAGMA foreign_keys=ON")

    return engine


def prepare_database(engine: Engine) -> None:
    """Create missing tables.

    On serverless hosts two instances can start at once; if both try to create the same
    table one of them fails, so retry once and let the second attempt find the tables.
    """
    try:
        Base.metadata.create_all(engine)
    except (IntegrityError, ProgrammingError):  # pragma: no cover - needs a real race
        logging.getLogger("medtrace").info("Tables created by another instance; retrying.")
        Base.metadata.create_all(engine)


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False)


@contextmanager
def transaction(session: Session) -> Iterator[Session]:
    """Commit on success, roll back on any error."""
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
