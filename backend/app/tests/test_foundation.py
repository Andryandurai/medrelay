from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.demo_accounts import seed_demo_users
from app.db.models import Facility
from app.tests.conftest import login


def test_health(client: TestClient) -> None:
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"


def test_demo_login_and_me(client: TestClient, db_session: Session) -> None:
    db_session.add_all([
        Facility(code="WH", name="Warehouse", type="WAREHOUSE", lat=0, lon=0),
        Facility(code="DHH", name="HQ", type="DISTRICT_HOSPITAL", scenario_label="A", lat=0, lon=0),
        Facility(code="CHC1", name="CHC", type="CHC", scenario_label="B", lat=0, lon=0),
    ])
    db_session.flush()
    seed_demo_users(db_session)
    db_session.commit()
    h = login(client, "pharmacist.a@medrelay.demo")
    me = client.get("/api/v1/auth/me", headers=h).json()
    assert me["role"] == "PHARMACIST" and me["facility_label"] == "A" and me["scope"] == "FACILITY"
    assert client.get("/api/v1/auth/me").status_code == 401
    bad = client.post("/api/v1/auth/login", json={"email": "admin@medrelay.demo", "password": "nope"})
    assert bad.status_code == 401
    cards = client.get("/api/v1/auth/demo-accounts").json()
    assert len(cards) == 6


def test_pipeline_runs_with_missing_steps(db_session: Session) -> None:
    from app.engines.pipeline import run_pipeline

    run = run_pipeline(db_session, trigger="test")
    assert run.status in {"OK", "PARTIAL"}
    assert {s["name"] for s in run.steps} >= {"forecast", "risk"}
