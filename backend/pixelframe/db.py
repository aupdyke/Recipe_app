"""Database engine, session factory and schema initialisation.

PIXELFRAME uses SQLite. Schema changes are applied by a small ordered list
of migrations tracked through SQLite's ``PRAGMA user_version`` so a device in
the field can be upgraded in place without extra tooling.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

log = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None


def init_engine(database_url: str) -> Engine:
    global _engine, _session_factory
    connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
    engine = create_engine(database_url, connect_args=connect_args, future=True)

    if database_url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _record) -> None:  # pragma: no cover - trivial
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")
            cur.close()

    _engine = engine
    _session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    return engine


def get_engine() -> Engine:
    if _engine is None:
        raise RuntimeError("Database engine not initialised")
    return _engine


def session_factory() -> sessionmaker[Session]:
    if _session_factory is None:
        raise RuntimeError("Database engine not initialised")
    return _session_factory


@contextmanager
def session_scope() -> Iterator[Session]:
    session = session_factory()()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_db() -> Iterator[Session]:
    """FastAPI dependency yielding a session."""
    session = session_factory()()
    try:
        yield session
    finally:
        session.close()


# --------------------------------------------------------------------------
# Migrations
# --------------------------------------------------------------------------


def _migration_1_initial(engine: Engine) -> None:
    from . import models  # noqa: F401  (register tables)

    Base.metadata.create_all(engine)


MIGRATIONS: list[Callable[[Engine], None]] = [
    _migration_1_initial,
]


def run_migrations(engine: Engine) -> int:
    with engine.connect() as conn:
        current = conn.execute(text("PRAGMA user_version")).scalar() or 0
    target = len(MIGRATIONS)
    for version in range(current, target):
        log.info("Applying database migration %d", version + 1)
        MIGRATIONS[version](engine)
        with engine.begin() as conn:
            conn.execute(text(f"PRAGMA user_version = {version + 1}"))
    return target
