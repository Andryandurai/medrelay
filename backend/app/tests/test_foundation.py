"""App foundation: health, demo sign-in, the pipeline on an empty database, DB reset and HEAD requests."""

from __future__ import annotations

from pathlib import Path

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
    db_session.add_all(
        [
            Facility(code="WH", name="Warehouse", type="WAREHOUSE", lat=0, lon=0),
            Facility(code="DHH", name="HQ", type="DISTRICT_HOSPITAL", scenario_label="A", lat=0, lon=0),
            Facility(code="CHC1", name="CHC", type="CHC", scenario_label="B", lat=0, lon=0),
        ]
    )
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


def test_pipeline_runs_on_an_empty_database(db_session: Session) -> None:
    from app.engines.pipeline import run_pipeline

    run = run_pipeline(db_session, trigger="test")
    assert run.status == "OK", run.steps  # PARTIAL would mean a step crashed
    assert all(s["status"] == "ok" for s in run.steps), run.steps
    assert {s["name"] for s in run.steps} >= {"forecast", "risk"}


def test_reset_works_while_another_connection_holds_the_file(tmp_path, monkeypatch) -> None:
    """Regression: on Windows, deleting the working DB failed (WinError 32) when a concurrent
    request still had it open. Reset now restores the seed in place with SQLite's backup API."""
    import shutil
    import sqlite3

    from sqlalchemy import text

    from app.core.config import get_settings
    from app.db import session as sess
    from app.db.models import Base

    seed, work = tmp_path / "seed.db", tmp_path / "work.db"
    eng = sess.make_engine("sqlite:///" + seed.as_posix())
    Base.metadata.create_all(eng)
    with eng.begin() as c:
        c.execute(text("INSERT INTO suppliers (id, name, reliability) VALUES (1, 'Seed supplier', 0.9)"))
    eng.dispose()
    shutil.copyfile(seed, work)

    st = get_settings()
    monkeypatch.setattr(st, "database_url", "sqlite:///" + work.as_posix())
    monkeypatch.setattr(st, "seed_db_path", str(seed))
    monkeypatch.setattr(sess, "_engine", None)
    monkeypatch.setattr(sess, "_factory", None)
    with sess.session_scope() as s:
        s.execute(text("INSERT INTO suppliers (id, name, reliability) VALUES (2, 'Demo change', 0.5)"))

    holder = sqlite3.connect(str(work))  # e.g. a concurrent polling request
    holder.execute("SELECT count(*) FROM suppliers").fetchone()
    try:
        assert sess.reset_database() is True
        with sess.session_scope() as s:
            names = [r[0] for r in s.execute(text("SELECT name FROM suppliers ORDER BY id"))]
        assert names == ["Seed supplier"]
    finally:
        holder.close()
        if sess._engine is not None:
            sess._engine.dispose()


def test_head_requests_are_served(client: TestClient, tmp_path: Path) -> None:
    """Link checkers often use HEAD: health and the SPA fallback must not answer 405."""
    from app.main import create_app

    assert client.head("/api/v1/health").status_code == 200
    (tmp_path / "index.html").write_text("<!doctype html><title>MedRelay</title>", encoding="utf-8")
    assert TestClient(create_app(static_dir=tmp_path)).head("/").status_code == 200  # a built SPA, as deployed
