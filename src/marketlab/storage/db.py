"""Engine, session factory and schema bootstrap helpers.

The storage layer targets SQLite for local use and PostgreSQL in deployment;
both share the same SQLAlchemy 2 models. ``database_url`` is supplied by the
caller (for example from ``Settings.database_url``) so no credentials are
hardcoded here.
"""

from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from marketlab.storage.models import Base


def make_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy 2 engine for ``database_url``.

    SQLite connections disable the same-thread check so the Streamlit app and
    test helpers can share an engine across threads, and enable
    ``PRAGMA foreign_keys=ON`` on every connection so declared foreign keys are
    actually enforced (SQLite disables them by default).
    """
    kwargs: dict[str, Any] = {}
    if database_url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    engine = create_engine(database_url, **kwargs)
    if engine.dialect.name == "sqlite":

        @event.listens_for(engine, "connect")
        def _enable_sqlite_foreign_keys(dbapi_connection: Any, connection_record: Any) -> None:
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute("PRAGMA foreign_keys=ON")
            finally:
                cursor.close()

    return engine


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Return a session factory with ``expire_on_commit=False``."""
    return sessionmaker(bind=engine, expire_on_commit=False)


def init_db(engine: Engine) -> None:
    """Create all known tables on ``engine`` (idempotent)."""
    Base.metadata.create_all(engine)
