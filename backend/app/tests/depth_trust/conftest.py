"""Fixtures for the trust package: one full seed per test session, copied per test."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import get_db, make_engine


@pytest.fixture(scope="session")
def trust_seed_path(tmp_path_factory) -> Path:  # type: ignore[no-untyped-def]
    from app.db.seed_demo import build_seed

    out = tmp_path_factory.mktemp("trust-seed") / "seed.db"
    build_seed(out, run_engines=True, log=lambda *a: None)
    return out


@pytest.fixture
def trust_factory(trust_seed_path, tmp_path) -> Iterator[sessionmaker[Session]]:  # type: ignore[no-untyped-def]
    dst = tmp_path / "work.db"
    shutil.copyfile(trust_seed_path, dst)
    eng = make_engine("sqlite:///" + dst.as_posix())
    yield sessionmaker(bind=eng, expire_on_commit=False, future=True)
    eng.dispose()


@pytest.fixture
def tdb(trust_factory) -> Iterator[Session]:  # type: ignore[no-untyped-def]
    s = trust_factory()
    yield s
    s.close()


@pytest.fixture
def tclient(trust_factory) -> Iterator[TestClient]:  # type: ignore[no-untyped-def]
    from app.main import app

    def _get_db() -> Iterator[Session]:
        s = trust_factory()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
