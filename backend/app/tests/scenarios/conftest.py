"""Fixtures for the scenario-fixes tests: one full Scenario-0 seed per test session, copied per test."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.db.session import make_engine


@pytest.fixture(scope="session")
def fix_seed_path(tmp_path_factory) -> Path:  # type: ignore[no-untyped-def]
    from app.db.seed_demo import build_seed

    out = tmp_path_factory.mktemp("fix-seed") / "seed.db"
    build_seed(out, run_engines=True, log=lambda *a: None)
    return out


@pytest.fixture
def seeded(fix_seed_path, tmp_path) -> Iterator[Session]:  # type: ignore[no-untyped-def]
    dst = tmp_path / "work.db"
    shutil.copyfile(fix_seed_path, dst)
    eng = make_engine("sqlite:///" + dst.as_posix())
    s = sessionmaker(bind=eng, expire_on_commit=False, future=True)()
    yield s
    s.close()
    eng.dispose()
