"""Fixtures for the signals depth package: one full seed per test session (copied per test)."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import get_db, make_engine


@pytest.fixture(scope="session")
def sig_seed(tmp_path_factory) -> Path:  # type: ignore[no-untyped-def]
    from app.db.seed_demo import build_seed

    out = tmp_path_factory.mktemp("sigseed") / "seed.db"
    build_seed(out, run_engines=True, log=lambda *a: None)
    return out


@pytest.fixture
def sig_factory(sig_seed: Path, tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    dst = tmp_path / "work.db"
    shutil.copyfile(sig_seed, dst)
    eng = make_engine("sqlite:///" + dst.as_posix())
    yield sessionmaker(bind=eng, expire_on_commit=False, future=True)
    eng.dispose()


@pytest.fixture
def sig_client(sig_factory: sessionmaker[Session]) -> Iterator[TestClient]:
    from app.main import app

    def _get_db() -> Iterator[Session]:
        s = sig_factory()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
