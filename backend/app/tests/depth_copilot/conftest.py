"""Fixtures for the copilot tests: one full Scenario-0 seed per test session, copied per test."""

from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import Facility, Medicine, User
from app.db.session import get_db, make_engine


@pytest.fixture(scope="session")
def cp_seed_path(tmp_path_factory) -> Path:  # type: ignore[no-untyped-def]
    from app.db.seed_demo import build_seed

    out = tmp_path_factory.mktemp("copilot-seed") / "seed.db"
    build_seed(out, run_engines=True, log=lambda *a: None)
    return out


@pytest.fixture
def cp_factory(cp_seed_path, tmp_path) -> Iterator[sessionmaker[Session]]:  # type: ignore[no-untyped-def]
    dst = tmp_path / "work.db"
    shutil.copyfile(cp_seed_path, dst)
    eng = make_engine("sqlite:///" + dst.as_posix())
    yield sessionmaker(bind=eng, expire_on_commit=False, future=True)
    eng.dispose()


@pytest.fixture
def cp_session(cp_factory) -> Iterator[Session]:  # type: ignore[no-untyped-def]
    s = cp_factory()
    yield s
    s.close()


@pytest.fixture
def cp_client(cp_factory) -> Iterator[TestClient]:  # type: ignore[no-untyped-def]
    from app.main import app

    def _get_db() -> Iterator[Session]:
        s = cp_factory()
        try:
            yield s
        finally:
            s.close()

    app.dependency_overrides[get_db] = _get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


def user(session: Session, email_prefix: str) -> User:
    u = session.scalars(select(User).where(User.email == f"{email_prefix}@medrelay.demo")).first()
    assert u is not None
    return u


def fac(session: Session, label: str) -> Facility:
    f = session.scalars(select(Facility).where(Facility.scenario_label == label)).first()
    assert f is not None
    return f


def med(session: Session, label: str) -> Medicine:
    m = session.scalars(select(Medicine).where(Medicine.scenario_label == label)).first()
    assert m is not None
    return m
