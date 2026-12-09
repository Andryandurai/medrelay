"""Engine / session management, including the "Reset demo" copy-from-seed."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.db.models import Base

_engine: Engine | None = None
_factory: sessionmaker[Session] | None = None


def make_engine(url: str) -> Engine:
    kwargs: dict = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    eng = create_engine(url, future=True, **kwargs)
    if url.startswith("sqlite"):

        @event.listens_for(eng, "connect")
        def _pragmas(dbapi_conn, _rec):  # type: ignore[no-untyped-def]
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")
            cur.close()

    return eng


def get_engine() -> Engine:
    global _engine, _factory
    if _engine is None:
        _engine = make_engine(get_settings().database_url)
        _factory = sessionmaker(bind=_engine, expire_on_commit=False, future=True)
    return _engine


def SessionLocal() -> Session:  # noqa: N802 - factory-style name
    get_engine()
    assert _factory is not None
    return _factory()


@contextmanager
def session_scope() -> Iterator[Session]:
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def get_db() -> Iterator[Session]:
    """FastAPI dependency."""
    s = SessionLocal()
    try:
        yield s
    finally:
        s.close()


def create_all(engine: Engine | None = None) -> None:
    Base.metadata.create_all(engine or get_engine())


def _remove_sqlite_files(p: Path) -> None:
    for suffix in ("", "-wal", "-shm"):
        f = Path(str(p) + suffix)
        if f.exists():
            f.unlink()


def ensure_database() -> None:
    """At startup: copy the seed DB to the working path if missing; always create_all."""
    st = get_settings()
    work = st.sqlite_path
    seed = Path(st.seed_db_path)
    if work is not None and not work.exists() and seed.exists():
        work.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(seed, work)
    elif work is not None:
        work.parent.mkdir(parents=True, exist_ok=True)
    create_all()


def reset_database() -> bool:
    """Re-copy the seed DB over the working DB. Returns False if no seed exists."""
    global _engine, _factory
    st = get_settings()
    work = st.sqlite_path
    seed = Path(st.seed_db_path)
    if work is None or not seed.exists():
        return False
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _factory = None
    _remove_sqlite_files(work)
    shutil.copyfile(seed, work)
    get_engine()
    create_all()
    return True
