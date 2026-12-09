"""Fixtures for the impact depth package: one full seed per test session, replays computed once."""

from __future__ import annotations

import shutil
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import get_db, make_engine


@pytest.fixture(scope="session")
def depth_seed_path(tmp_path_factory) -> Path:  # type: ignore[no-untyped-def]
    from app.db.seed_demo import build_seed

    out = tmp_path_factory.mktemp("depth-impact-seed") / "seed.db"
    build_seed(out, run_engines=True, log=lambda *a: None)
    return out


def _session(path: Path, tmp: Path) -> tuple[Any, Session]:
    dst = tmp / "work.db"
    shutil.copyfile(path, dst)
    eng = make_engine("sqlite:///" + dst.as_posix())
    return eng, sessionmaker(bind=eng, expire_on_commit=False, future=True)()


@pytest.fixture(scope="session")
def rep_run(depth_seed_path, tmp_path_factory) -> dict:  # type: ignore[no-untyped-def]
    """The API default: 90 days x 20 replications (uncached), its wall time, and the plain single replay."""
    from app.sim import impact

    eng, s = _session(depth_seed_path, tmp_path_factory.mktemp("rep-run"))
    try:
        t0 = time.perf_counter()
        res = impact.simulate(s, 90, replications=20)
        elapsed = time.perf_counter() - t0
        single = impact.simulate(s, 90)
        return {"result": res, "elapsed_s": elapsed, "single": single}
    finally:
        s.close()
        eng.dispose()


@pytest.fixture(scope="session")
def sens_run(depth_seed_path, tmp_path_factory) -> dict:  # type: ignore[no-untyped-def]
    """90 days x 5 replications with the tornado (5 replications per variant), with its wall time."""
    from app.sim import impact

    eng, s = _session(depth_seed_path, tmp_path_factory.mktemp("sens-run"))
    try:
        timing: dict[str, Any] = {}
        t0 = time.perf_counter()
        res = impact.simulate(s, 90, replications=5, sensitivity=True, timing=timing)
        return {"result": res, "elapsed_s": time.perf_counter() - t0, "timing": timing}
    finally:
        s.close()
        eng.dispose()


@pytest.fixture
def depth_factory(depth_seed_path, tmp_path) -> Iterator[sessionmaker[Session]]:  # type: ignore[no-untyped-def]
    dst = tmp_path / "work.db"
    shutil.copyfile(depth_seed_path, dst)
    eng = make_engine("sqlite:///" + dst.as_posix())
    yield sessionmaker(bind=eng, expire_on_commit=False, future=True)
    eng.dispose()


@pytest.fixture
def depth_session(depth_factory) -> Iterator[Session]:  # type: ignore[no-untyped-def]
    s = depth_factory()
    yield s
    s.close()


@pytest.fixture
def depth_client(depth_factory) -> Iterator[TestClient]:  # type: ignore[no-untyped-def]
    from app.main import app

    def _get_db() -> Iterator[Session]:
        s = depth_factory()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
