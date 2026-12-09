"""Fixtures for the simulation slice: one full seed per test session, copied per test that mutates it."""

from __future__ import annotations

import shutil
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import get_db, make_engine


@pytest.fixture(scope="session")
def seed_info(tmp_path_factory) -> dict:  # type: ignore[no-untyped-def]
    from app.db.seed_demo import build_seed

    out = tmp_path_factory.mktemp("seed") / "seed.db"
    t0 = time.perf_counter()
    info = build_seed(out, run_engines=True, log=lambda *a: None)
    info["elapsed_s"] = time.perf_counter() - t0
    info["path"] = out
    return info


@pytest.fixture
def seeded_factory(seed_info, tmp_path) -> Iterator[sessionmaker[Session]]:  # type: ignore[no-untyped-def]
    dst = tmp_path / "work.db"
    shutil.copyfile(Path(seed_info["path"]), dst)
    eng = make_engine("sqlite:///" + dst.as_posix())
    yield sessionmaker(bind=eng, expire_on_commit=False, future=True)
    eng.dispose()


@pytest.fixture
def seeded_session(seeded_factory) -> Iterator[Session]:  # type: ignore[no-untyped-def]
    s = seeded_factory()
    yield s
    s.close()


@pytest.fixture
def seeded_client(seeded_factory) -> Iterator[TestClient]:  # type: ignore[no-untyped-def]
    from app.main import app

    def _get_db() -> Iterator[Session]:
        s = seeded_factory()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def pytest_configure(config) -> None:  # type: ignore[no-untyped-def]
    config.addinivalue_line("markers", "slow: long-running test (full seed build)")
