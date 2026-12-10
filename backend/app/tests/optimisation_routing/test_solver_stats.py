"""Solver transparency: per-medicine model size / time / status / objective terms / greedy baseline, totals,
and GET /proposals/solver-stats (RBAC)."""

from __future__ import annotations

from sqlalchemy import select

from app.db.models import EngineRun
from app.engines import redistribute as rd
from app.tests.conftest import login
from app.tests.redistribution_procurement import scenario


def _run(db_session):  # type: ignore[no-untyped-def]
    sc = scenario.build(db_session, with_users=True)
    summary = rd.run_step(sc.ctx(db_session))
    run = db_session.get(EngineRun, scenario.RUN)
    run.steps = [{"name": "optimise", "status": "ok", "ms": 12, "summary": summary, "error": None}]
    db_session.commit()
    return sc, summary


def test_summary_records_per_medicine_stats(db_session) -> None:  # type: ignore[no-untyped-def]
    _sc, summary = _run(db_session)
    stats = summary["solver_stats"]
    meds = stats["medicines"]
    assert len(meds) >= 3
    for m in meds:
        assert m["solver"] == "CP-SAT" and m["status"] == "OPTIMAL"
        assert m["variables"] > 0 and m["constraints"] > 0 and m["solve_ms"] >= 0 and m["gap_pct"] == 0.0
        assert m["feasible_pairs"] >= 1 and m["donors"] >= 1 and m["receivers"] >= 1
        o, g = m["objective"], m["greedy"]
        for side in (o, g):
            parts = side["shortfall"] + side["waste"] + side["trip_cost"] + side["trips"]
            assert abs(parts - side["total"]) < 0.5
        assert o["total"] <= g["total"] + 1e-6  # optimal on the same instance and objective
        assert m["improvement_pct"] == round(100.0 * (g["total"] - o["total"]) / g["total"], 2)
    t = stats["totals"]
    assert t["medicines"] == len(meds) and t["cpsat_medicines"] == len(meds) and t["optimal"] == len(meds)
    assert t["variables"] == sum(m["variables"] for m in meds)
    assert t["objective_cpsat"] <= t["objective_greedy"] and t["medicines_worse"] == 0
    assert abs(t["objective_cpsat"] - summary["greedy_baseline"]["cpsat_objective"]) < 0.5
    assert abs(t["objective_greedy"] - summary["greedy_baseline"]["greedy_objective"]) < 0.5


def test_greedy_only_run_is_reported_honestly(db_session, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    sc = scenario.build(db_session, with_users=False)

    def boom(*_a, **_k):  # type: ignore[no-untyped-def]
        raise RuntimeError("solver unavailable")

    monkeypatch.setattr(rd, "_solve_cpsat", boom)
    summary = rd.run_step(sc.ctx(db_session))
    meds = summary["solver_stats"]["medicines"]
    assert meds and all(m["solver"] == "GREEDY" and m["greedy"] is None and m["variables"] is None for m in meds)
    t = summary["solver_stats"]["totals"]
    assert t["greedy_medicines"] == len(meds) and t["cpsat_medicines"] == 0 and t["improvement_pct"] == 0.0


def test_solver_stats_endpoint_and_rbac(db_session, client) -> None:  # type: ignore[no-untyped-def]
    sc, summary = _run(db_session)
    admin = login(client, "admin@medrelay.demo")
    r = client.get("/api/v1/proposals/solver-stats", headers=admin)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["run_id"] == scenario.RUN and body["step_status"] == "ok"
    assert len(body["medicines"]) == len(summary["solver_stats"]["medicines"])
    labels = {m["medicine"]["label"] for m in body["medicines"]}
    assert {"X", "Y", "Z"} <= labels
    assert body["totals"]["improvement_pct"] == summary["solver_stats"]["totals"]["improvement_pct"]
    assert body["objective"]["alpha_shortfall_x_ved"] == 100.0 and body["objective"]["ved_weight"]["V"] == 3.0
    for email in ("officer@medrelay.demo", "auditor@medrelay.demo", "warehouse@medrelay.demo"):
        assert client.get("/api/v1/proposals/solver-stats", headers=login(client, email)).status_code == 200
    assert (
        client.get("/api/v1/proposals/solver-stats", headers=login(client, "pharmacist.a@medrelay.demo")).status_code
        == 403
    )
    assert client.get("/api/v1/proposals/solver-stats").status_code == 401
    # the numeric proposal route still works next to the literal one
    pid = db_session.scalars(select(rd.TransferProposal.id)).first()
    assert client.get(f"/api/v1/proposals/{pid}", headers=admin).status_code == 200
    assert sc
