"""Fixtures for the "testing" parameter package (docs/evaluation/testing.md).

* One full Scenario-0 seed per test session, built with the real CLI
  (``python -m app.db.seed_demo --out <tmp>/seed.db``), never touching backend/data.
* ``use_database(work, seed)`` points the *global* settings (DATABASE_URL / SEED_DB_PATH) and the global
  SQLAlchemy engine at a copy, so every code path (the ``get_db`` dependency, ``session_scope``, and
  ``POST /sim/reset`` which re-copies the seed) hits the copy; everything is restored afterwards.
* Demo-account tokens are obtained once per session through ``POST /auth/login`` (the JWT carries only
  the user id and role, which are identical in every copy of the seed).
"""

from __future__ import annotations

import importlib
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TypeVar

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import BACKEND_DIR, get_settings
from app.db import session as dbs
from app.db.demo_accounts import DEMO_PASSWORD
from app.db.models import Alert, Facility, Medicine, StockoutRisk, TransferProposal, User
from app.engines.pipeline import latest_run_id

API = "/api/v1"

# The six demo accounts plus the anonymous caller.
ACCOUNTS: dict[str, str] = {
    "admin": "admin@medrelay.demo",
    "officer": "officer@medrelay.demo",
    "pharmacist_a": "pharmacist.a@medrelay.demo",
    "pharmacist_b": "pharmacist.b@medrelay.demo",
    "warehouse": "warehouse@medrelay.demo",
    "auditor": "auditor@medrelay.demo",
}
ROLE_OF: dict[str, str] = {
    "admin": "ADMIN",
    "officer": "OFFICER",
    "pharmacist_a": "PHARMACIST",
    "pharmacist_b": "PHARMACIST",
    "warehouse": "WAREHOUSE",
    "auditor": "AUDITOR",
}
PRINCIPALS: tuple[str, ...] = ("anon", *ACCOUNTS)

T = TypeVar("T")


def must(value: T | None) -> T:
    """Narrow an Optional (e.g. ``session.get``) for the type checker, failing loudly if it is None."""
    assert value is not None
    return value


def _drop_engine() -> None:
    if dbs._engine is not None:
        dbs._engine.dispose()
    dbs._engine = None
    dbs._factory = None


@contextmanager
def use_database(work: Path, seed: Path) -> Iterator[None]:
    """Point the app's global settings + engine at ``work`` (and the reset seed at ``seed``)."""
    keys = ("DATABASE_URL", "SEED_DB_PATH")
    old = {k: os.environ.get(k) for k in keys}
    os.environ["DATABASE_URL"] = "sqlite:///" + work.as_posix()
    os.environ["SEED_DB_PATH"] = str(seed)
    get_settings.cache_clear()
    _drop_engine()
    try:
        yield
    finally:
        _drop_engine()
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        get_settings.cache_clear()


def copy_seed(seed: Path, dst_dir: Path, name: str = "work.db") -> Path:
    dst = dst_dir / name
    shutil.copyfile(seed, dst)
    return dst


@pytest.fixture(autouse=True)
def _clean_login_limiter() -> Iterator[None]:
    """Failed sign-ins made earlier in the same process (other test folders) must not turn these tests'
    expected 401 / 403 login answers into 429 through the login rate limiter
    (``app.core.ratelimit``, process-wide, 10 failures per client IP in 5 min). No-op without it."""
    try:
        ratelimit = importlib.import_module("app.core.ratelimit")
    except ModuleNotFoundError:
        yield
        return
    ratelimit.login_limiter().clear()
    yield
    ratelimit.login_limiter().clear()


@pytest.fixture(scope="session")
def params_seed(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Scenario-0 seed built once per session by the real seed CLI (deterministic: settings.sim_seed)."""
    out = tmp_path_factory.mktemp("params-seed") / "seed.db"
    proc = subprocess.run(  # fixed argv, no shell
        [sys.executable, "-m", "app.db.seed_demo", "--out", str(out)],
        cwd=BACKEND_DIR,
        capture_output=True,
        text=True,
        timeout=1200,
        env=dict(os.environ),
        check=False,
    )
    assert proc.returncode == 0, proc.stdout[-3000:] + proc.stderr[-3000:]
    assert out.exists() and "Seed written to" in proc.stdout
    return out


@pytest.fixture(scope="session")
def app_client() -> Iterator[TestClient]:
    """One TestClient for the package; the database behind it is whatever ``use_database`` selects."""
    from app.db.session import get_db
    from app.main import app

    app.dependency_overrides.pop(get_db, None)
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def tokens(params_seed: Path, tmp_path_factory: pytest.TempPathFactory, app_client: TestClient) -> dict[str, str]:
    work = copy_seed(params_seed, tmp_path_factory.mktemp("params-login"))
    out: dict[str, str] = {}
    with use_database(work, params_seed):
        for key, email in ACCOUNTS.items():
            r = app_client.post(f"{API}/auth/login", json={"email": email, "password": DEMO_PASSWORD})
            assert r.status_code == 200, (email, r.text)
            assert r.json()["user"]["role"] == ROLE_OF[key]
            out[key] = r.json()["access_token"]
    return out


def headers(tokens: dict[str, str], principal: str) -> dict[str, str]:
    return {} if principal == "anon" else {"Authorization": f"Bearer {tokens[principal]}"}


@dataclass(frozen=True)
class SeedIds:
    """Ids of the Scenario-0 objects the tests address (looked up, never hard-coded)."""

    fac: dict[str, int]  # "A", "B", "C", "WH"
    med: dict[str, int]  # "X", "Y", "Z"
    p_x_ba: int  # Scenario-0 proposal: Medicine X, B -> A (PROPOSED)
    p_other: int  # a PROPOSED proposal where neither A nor B is a party
    risk_x: dict[str, int]  # latest-run StockoutRisk id for Medicine X at "A" / "B"
    alert_at: dict[str, int]  # an alert id at facility "A" / "B"
    principal_facility: dict[str, int | None] = field(default_factory=dict)

    def own(self, principal: str) -> int:
        """The facility a principal may see in full (pharmacists: their own; others: Facility A)."""
        fid = self.principal_facility.get(principal)
        return fid if principal.startswith("pharmacist") and fid is not None else self.fac["A"]


@pytest.fixture(scope="session")
def seed_ids(params_seed: Path) -> SeedIds:
    eng = dbs.make_engine("sqlite:///" + params_seed.as_posix())
    try:
        with sessionmaker(bind=eng, future=True)() as s:
            return _lookup_ids(s)
    finally:
        eng.dispose()


def _lookup_ids(s: Session) -> SeedIds:
    fac = {f.scenario_label: f.id for f in s.scalars(select(Facility)) if f.scenario_label}
    fac["WH"] = s.scalars(select(Facility.id).where(Facility.type == "WAREHOUSE")).one()
    med = {m.scenario_label: m.id for m in s.scalars(select(Medicine)) if m.scenario_label}
    p_x_ba = s.scalars(
        select(TransferProposal.id).where(
            TransferProposal.status == "PROPOSED",
            TransferProposal.medicine_id == med["X"],
            TransferProposal.from_facility_id == fac["B"],
            TransferProposal.to_facility_id == fac["A"],
        )
    ).first()
    assert p_x_ba is not None, "Scenario 0 must propose Medicine X from B to A"
    ab = (fac["A"], fac["B"])
    p_other = s.scalars(
        select(TransferProposal.id)
        .where(
            TransferProposal.status == "PROPOSED",
            TransferProposal.from_facility_id.not_in(ab),
            TransferProposal.to_facility_id.not_in(ab),
        )
        .order_by(TransferProposal.id)
    ).first()
    assert p_other is not None
    run = latest_run_id(s)
    risk_x = {
        k: s.scalars(
            select(StockoutRisk.id).where(
                StockoutRisk.run_id == run, StockoutRisk.medicine_id == med["X"], StockoutRisk.facility_id == fac[k]
            )
        ).one()
        for k in ("A", "B")
    }
    alert_at = {
        k: s.scalars(select(Alert.id).where(Alert.facility_id == fac[k]).order_by(Alert.id)).first() for k in ("A", "B")
    }
    assert all(alert_at.values()), alert_at
    users = {u.email: u.facility_id for u in s.scalars(select(User))}
    pf = {key: users[email] for key, email in ACCOUNTS.items()}
    assert pf["pharmacist_a"] == fac["A"] and pf["pharmacist_b"] == fac["B"] and pf["warehouse"] == fac["WH"]
    return SeedIds(
        fac=fac,
        med=med,
        p_x_ba=int(p_x_ba),
        p_other=int(p_other),
        risk_x=risk_x,
        alert_at={k: int(must(v)) for k, v in alert_at.items()},
        principal_facility=pf,
    )


@pytest.fixture
def fresh_db(params_seed: Path, tmp_path: Path) -> Iterator[Path]:
    """A private copy of the seed for one test, selected as the app's database."""
    work = copy_seed(params_seed, tmp_path)
    with use_database(work, params_seed):
        yield work


@pytest.fixture
def fresh_session(fresh_db: Path) -> Iterator[Session]:
    s = dbs.SessionLocal()
    try:
        yield s
    finally:
        s.close()
