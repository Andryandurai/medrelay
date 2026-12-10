"""Engine / session management, including the "Reset demo" copy-from-seed."""

from __future__ import annotations

import logging
import shutil
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.schema import CreateIndex

from app.core.config import get_settings
from app.db.models import Base

_engine: Engine | None = None
_factory: sessionmaker[Session] | None = None


def make_engine(url: str) -> Engine:
    kwargs: dict[str, Any] = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    eng = create_engine(url, future=True, **kwargs)
    if url.startswith("sqlite"):

        @event.listens_for(eng, "connect")
        def _pragmas(dbapi_conn: Any, _rec: Any) -> None:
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


def SessionLocal() -> Session:  # factory-style (PascalCase) name, kept for callers
    get_engine()
    if _factory is None:  # set by get_engine(); explicit check instead of assert (stripped under -O)
        raise RuntimeError("session factory not initialised")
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
    """Create missing tables, then any declared index that an existing table lacks.

    `metadata.create_all` skips a table that already exists, together with its indexes, so a working DB copied
    from an older seed never got indexes added to the models later (ix_ledger_ref, ix_audit_entity).
    CREATE INDEX IF NOT EXISTS is a no-op when the index is there. Indexes only change speed: if one cannot be
    built now (e.g. the file is busy) the app still starts, and the next start or reset tries again."""
    eng = engine or get_engine()
    Base.metadata.create_all(eng)
    try:
        with eng.begin() as conn:
            for table in Base.metadata.sorted_tables:
                for ix in table.indexes:
                    conn.execute(CreateIndex(ix, if_not_exists=True))
    except OperationalError as exc:
        logging.getLogger("medrelay.db").warning("could not add missing indexes (%s); continuing without them", exc)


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
    if work.exists():
        try:
            _restore_in_place(seed, work)
        except sqlite3.Error as exc:
            # Fall back to replacing the file (works when nothing else holds it open).
            logging.getLogger("medrelay.db").warning("in-place reset failed (%s); replacing the file", exc)
            _remove_sqlite_files(work)
            shutil.copyfile(seed, work)
    else:
        work.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(seed, work)
    get_engine()
    create_all()
    return True


def _restore_in_place(seed: Path, work: Path) -> None:
    """Overwrite the working DB with the seed using SQLite's online backup API.

    Unlike deleting and re-copying the file, this works while other connections (e.g. concurrent
    polling requests) still have the file open, which Windows otherwise refuses (WinError 32).
    """
    src = sqlite3.connect(f"file:{seed.as_posix()}?mode=ro", uri=True)
    dst = sqlite3.connect(str(work), timeout=30)
    try:
        src.backup(dst)
        dst.commit()
    finally:
        src.close()
        dst.close()
