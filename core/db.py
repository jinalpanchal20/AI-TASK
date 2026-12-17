"""Engine and session handling. Change DATABASE_URL to move to PostgreSQL."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from core.config import BASE_DIR, settings
from core.models import Base

_engine: Engine | None = None
_factory: sessionmaker[Session] | None = None


def init_db(url: str | None = None) -> Engine:
    """Create the engine and any missing tables. Safe to call repeatedly."""
    global _engine, _factory
    if _engine is not None and url is None:
        return _engine
    url = url or settings.database_url
    prefix = "sqlite:///"
    is_sqlite = url.startswith("sqlite")
    if url.startswith(prefix + "data/"):  # relative paths are relative to the project, not the cwd
        url = prefix + (BASE_DIR / url[len(prefix):]).as_posix()
    if _engine is not None:
        _engine.dispose()
    engine = create_engine(url, pool_pre_ping=True,
                           connect_args={"timeout": 30, "check_same_thread": False} if is_sqlite else {})
    if is_sqlite:
        @event.listens_for(engine, "connect")
        def _pragmas(conn: Any, _: Any) -> None:
            conn.execute("PRAGMA journal_mode=WAL")  # UI, API and scheduler may run as separate processes
            conn.execute("PRAGMA foreign_keys=ON")
    Base.metadata.create_all(engine)
    _add_missing_columns(engine)
    _engine, _factory = engine, sessionmaker(engine, expire_on_commit=False)
    return engine


def _add_missing_columns(engine: Engine) -> None:
    """Bring a database from an older version up to date. Only new optional columns are added; nothing is changed."""
    inspector = inspect(engine)
    for table in Base.metadata.sorted_tables:
        existing = {c["name"] for c in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name not in existing and column.nullable:
                with engine.begin() as conn:
                    conn.execute(text(f'ALTER TABLE {table.name} ADD COLUMN {column.name} {column.type.compile(engine.dialect)}'))


@contextmanager
def session_scope() -> Iterator[Session]:
    """Transaction scope: commit on success, roll back on error."""
    init_db()
    assert _factory is not None
    session = _factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def reset_db() -> None:
    engine = init_db()
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
