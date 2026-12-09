"""Fixtures for the impact simulator: one full seed per test session, copied per test."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import get_db, make_engine


@pytest.fixture(scope="session")
def impact_seed_path(tmp_path_factory) -> Path:  # type: ignore[no-untyped-def]
    from app.db.seed_demo import build_seed

    out = tmp_path_factory.mktemp("impact-seed") / "seed.db"
    build_seed(out, run_engines=True, log=lambda *a: None)
    return out


@pytest.fixture
def impact_factory(impact_seed_path, tmp_path) -> Iterator[sessionmaker[Session]]:  # type: ignore[no-untyped-def]
    dst = tmp_path / "work.db"
    shutil.copyfile(impact_seed_path, dst)
    eng = make_engine("sqlite:///" + dst.as_posix())
    yield sessionmaker(bind=eng, expire_on_commit=False, future=True)
    eng.dispose()


@pytest.fixture
def impact_session(impact_factory) -> Iterator[Session]:  # type: ignore[no-untyped-def]
    s = impact_factory()
    yield s
    s.close()


@pytest.fixture
def impact_client(impact_factory) -> Iterator[TestClient]:  # type: ignore[no-untyped-def]
    from app.main import app

    def _get_db() -> Iterator[Session]:
        s = impact_factory()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture(scope="session")
def impact_run(impact_seed_path, tmp_path_factory) -> dict:  # type: ignore[no-untyped-def]
    """One uncached 90-day replay on a copy of the seed (with its wall time)."""
    import time

    from app.sim import impact

    dst = tmp_path_factory.mktemp("impact-run") / "work.db"
    shutil.copyfile(impact_seed_path, dst)
    eng = make_engine("sqlite:///" + dst.as_posix())
    s = sessionmaker(bind=eng, expire_on_commit=False, future=True)()
    try:
        t0 = time.perf_counter()
        res = impact.simulate(s, 90)
        elapsed = time.perf_counter() - t0
        return {"result": res, "elapsed_s": elapsed}
    finally:
        s.close()
        eng.dispose()
