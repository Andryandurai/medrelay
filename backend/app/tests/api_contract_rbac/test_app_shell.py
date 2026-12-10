"""The app shell around the API: SPA fallback (incl. path traversal), health degradation, the seed CLI, and the
"Reset demo" database copy with its Windows file-lock fallback (app/main.py, app/db/seed_demo.py,
app/db/session.py)."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main as app_main
from app.db import session as dbs
from app.tests.api_contract_rbac.conftest import API, use_database


@contextmanager
def spa_client(static: Path | None, monkeypatch: pytest.MonkeyPatch, app_client: TestClient) -> Iterator[TestClient]:
    """A client whose SPA fallback serves ``static`` (None = no frontend build), for both layouts of app/main.py:
    a module-level app reading ``_STATIC`` at request time, or an app factory ``create_app(static_dir)`` (the
    params/security refactor), which gets its own app instance around the folder."""
    factory = getattr(app_main, "create_app", None)
    if factory is None:
        monkeypatch.setattr(app_main, "_STATIC", static)
        yield app_client
        return
    if static is None:
        monkeypatch.setattr(app_main, "find_static_dir", lambda: None)
    with TestClient(factory(static_dir=static)) as client:
        yield client


@pytest.fixture
def built_spa(tmp_path: Path) -> Path:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>MedRelay SPA</title>", encoding="utf-8")
    (dist / "robots.txt").write_text("User-agent: *", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("outside the build", encoding="utf-8")
    return dist


def test_spa_fallback_serves_files_and_never_escapes_the_build(built_spa: Path, app_client: TestClient,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    with spa_client(built_spa, monkeypatch, app_client) as c:
        assert "MedRelay SPA" in c.get("/").text
        assert "MedRelay SPA" in c.get("/studio/proposals/4").text  # client-side route -> index.html
        assert c.get("/robots.txt").text == "User-agent: *"
        for probe in ("/../secret.txt", "/%2e%2e/secret.txt", "/..%2fsecret.txt", "/assets/../../secret.txt"):
            r = c.get(probe)
            assert "outside the build" not in r.text, probe
        r = c.get("/api/v1/no-such-endpoint")
        assert r.status_code == 404 and r.json()["detail"] == "Not found"  # unknown API paths never reach the SPA


def test_spa_without_build_explains_how_to_start(monkeypatch: pytest.MonkeyPatch, app_client: TestClient) -> None:
    with spa_client(None, monkeypatch, app_client) as c:
        r = c.get("/anything")
    assert r.status_code == 404 and "Frontend not built" in r.json()["detail"]


def test_health_degrades_instead_of_failing(monkeypatch: pytest.MonkeyPatch, app_client: TestClient,
                                            fresh_db: Path) -> None:
    ok = app_client.get(f"{API}/health").json()
    assert ok["status"] == "ok" and ok["sim_date"] == "2026-12-09" and not ok["routers_failed"]

    def broken(_session: object) -> None:
        raise RuntimeError("database unavailable")

    monkeypatch.setattr("app.engines.common.get_sim_date", broken)
    r = app_client.get(f"{API}/health")
    assert r.status_code == 200 and r.json()["sim_date"] is None and r.json()["status"] == "ok"


def test_seed_cli_without_engines(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    from app.db import seed_demo

    out = tmp_path / "cli-seed.db"
    out.write_bytes(b"stale file that must be replaced")
    assert seed_demo.main(["--out", str(out), "--no-engines"]) == 0
    text = capsys.readouterr().out
    assert "Seed written to" in text and "Row counts:" in text and "Pipeline run" not in text
    with sqlite3.connect(out) as con:
        assert con.execute("select count(*) from users").fetchone()[0] == 6
        assert con.execute("select count(*) from engine_runs").fetchone()[0] == 0


def test_reset_database_copies_seed_and_falls_back_when_in_place_restore_fails(
        params_seed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    work = tmp_path / "missing" / "work.db"
    with use_database(work, params_seed):
        assert dbs.reset_database() is True and work.exists()  # no working DB yet -> plain copy

        def locked(_seed: Path, _work: Path) -> None:
            raise sqlite3.OperationalError("database is locked")

        monkeypatch.setattr(dbs, "_restore_in_place", locked)
        work.write_bytes(b"corrupt")
        assert dbs.reset_database() is True  # falls back to replacing the file
        with sqlite3.connect(work) as con:
            assert con.execute("select count(*) from users").fetchone()[0] == 6
    with use_database(tmp_path / "w2.db", tmp_path / "no-seed.db"):
        assert dbs.reset_database() is False  # no seed: nothing to restore
