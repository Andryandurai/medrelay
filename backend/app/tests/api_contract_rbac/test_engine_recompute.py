"""POST /engine/recompute and GET /engine/runs with real assertions (adversarial review, docs/evaluation/testing.md
section 8). The RBAC matrix took app/api/v1/engine.py from 72.7 % to 100 % coverage, but it only checks the
access decision (status code); this pins what the endpoints return and record:

* the new run is OK, every pipeline step reports "ok", and it is returned first by GET /engine/runs;
* the recompute is audited (ENGINE_RECOMPUTE by the calling officer, entity_id = the run id);
* recomputing an unchanged world on the same simulated date reproduces the seed run's Scenario-0 risks exactly
  (plan Section 12 rule 7: seeded, deterministic simulation);
* ``limit`` is honoured and capped at 100.
"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import session as dbs
from app.db.models import AuditLog, StockoutRisk, User
from app.tests.api_contract_rbac.conftest import ACCOUNTS, API, SeedIds, headers, must

RISK_FIELDS = ("on_hand", "incoming_qty", "daily_p50", "p_stockout_7d", "p_stockout_14d", "p_stockout_30d",
               "days_p10", "days_p50", "days_p90")


def _risks(run_id: str, seed_ids: SeedIds) -> dict[tuple[int, int], tuple[object, ...]]:
    with dbs.SessionLocal() as s:
        rows = s.scalars(select(StockoutRisk).where(
            StockoutRisk.run_id == run_id, StockoutRisk.medicine_id.in_(seed_ids.med.values()),
            StockoutRisk.facility_id.in_([seed_ids.fac[k] for k in ("A", "B", "C")])))
        return {(r.facility_id, r.medicine_id): tuple(getattr(r, f) for f in RISK_FIELDS) for r in rows}


def test_recompute_returns_an_audited_ok_run_that_reproduces_the_seed(app_client: TestClient, tokens: dict[str, str],
                                                                      seed_ids: SeedIds, fresh_db: Path) -> None:
    officer = headers(tokens, "officer")
    before = app_client.get(f"{API}/engine/runs", headers=officer).json()
    assert before and before[0]["status"] == "OK"
    seed_run = before[0]

    r = app_client.post(f"{API}/engine/recompute", headers=officer)
    assert r.status_code == 200, r.text[:300]
    run = r.json()
    assert run["trigger"] == "recompute" and run["status"] == "OK"
    assert run["sim_date"] == seed_run["sim_date"] and run["id"] != seed_run["id"]
    assert run["steps"] and all(step["status"] == "ok" for step in run["steps"]), run["steps"]
    assert run["duration_ms"] is not None and run["duration_ms"] >= 0 and run["finished_at"]

    after = app_client.get(f"{API}/engine/runs", headers=officer).json()
    assert after[0]["id"] == run["id"] and len(after) == min(len(before) + 1, 20)

    with dbs.SessionLocal() as s:
        audit = s.scalars(select(AuditLog).where(AuditLog.action == "ENGINE_RECOMPUTE")).all()
        officer_id = must(s.scalars(select(User.id).where(User.email == ACCOUNTS["officer"])).first())
    assert [(a.entity, a.entity_id, a.user_id) for a in audit] == [("engine_run", run["id"], officer_id)]

    seed_risks, new_risks = _risks(seed_run["id"], seed_ids), _risks(run["id"], seed_ids)
    assert len(seed_risks) == 9  # Scenario 0: medicines X, Y, Z at facilities A, B, C
    assert new_risks == seed_risks  # same world, same date -> identical numbers (seeded Monte Carlo)


def test_engine_runs_limit_is_honoured_and_capped(app_client: TestClient, tokens: dict[str, str],
                                                  fresh_db: Path) -> None:
    h = headers(tokens, "auditor")
    assert len(app_client.get(f"{API}/engine/runs", params={"limit": 1}, headers=h).json()) == 1
    many = app_client.get(f"{API}/engine/runs", params={"limit": 10_000}, headers=h)
    assert many.status_code == 200 and 1 <= len(many.json()) <= 100
