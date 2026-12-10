"""Shared test fixtures. Every test gets an isolated SQLite DB in a temp folder.

The environment is pointed at a temp DB BEFORE app modules are imported, so tests never touch
backend/data/*.db (several processes may run tests concurrently).
"""

from __future__ import annotations

import atexit
import os
import shutil
import tempfile
from collections.abc import Iterator

_TMP = tempfile.mkdtemp(prefix="medrelay-test-")
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(_TMP, "work.db").replace("\\", "/")
os.environ["SEED_DB_PATH"] = os.path.join(_TMP, "no-seed.db")
os.environ["DEMO_MODE"] = "true"
os.environ.pop("GEMINI_API_KEY", None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import Engine  # noqa: E402
from sqlalchemy.orm import Session, sessionmaker  # noqa: E402

from app.db.demo_accounts import DEMO_PASSWORD  # noqa: E402
from app.db.models import Base  # noqa: E402
from app.db.session import get_db, make_engine  # noqa: E402


def _remove_tmp() -> None:
    """Delete the per-run temp folder at exit (close the app engine first: Windows keeps open files)."""
    from app.db import session

    if session._engine is not None:
        session._engine.dispose()
    shutil.rmtree(_TMP, ignore_errors=True)  # a file still held open must not fail the run


atexit.register(_remove_tmp)


@pytest.fixture
def db_engine(tmp_path) -> Iterator[Engine]:
    eng = make_engine("sqlite:///" + (tmp_path / "test.db").as_posix())
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def session_factory(db_engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=db_engine, expire_on_commit=False, future=True)


@pytest.fixture
def db_session(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    s = session_factory()
    yield s
    s.close()


@pytest.fixture
def client(session_factory: sessionmaker[Session]) -> Iterator[TestClient]:
    """TestClient whose get_db dependency uses the test DB (populate it via db_session first)."""
    from app.main import app

    def _get_db() -> Iterator[Session]:
        s = session_factory()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def login(client: TestClient, email: str, password: str = DEMO_PASSWORD) -> dict[str, str]:
    """Helper: log in and return the Authorization header."""
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}
