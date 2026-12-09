"""End to end on the full Scenario-0 seed: approve the three Scenario-0 proposals, then a bundled vehicle plan
exists; solver stats and alternatives are present; RBAC of the new endpoints."""

from __future__ import annotations

from sqlalchemy import select

from app.db.models import Facility, Medicine, ProposalAlternative, TransferProposal
from app.engines import redistribute as rd
from app.tests.conftest import login


def _scenario0(session):  # type: ignore[no-untyped-def]
    fac = {f.scenario_label: f.id for f in session.scalars(select(Facility)) if f.scenario_label}
    med = {m.scenario_label: m.id for m in session.scalars(select(Medicine)) if m.scenario_label}
    want = [("X", "B", "A"), ("Y", "A", "B"), ("Z", "C", "B")]
    out = {}
    for m, a, b in want:
        rows = list(session.scalars(select(TransferProposal).where(
            TransferProposal.status == "PROPOSED", TransferProposal.medicine_id == med[m],
            TransferProposal.from_facility_id == fac[a], TransferProposal.to_facility_id == fac[b])))
        assert rows, f"Scenario 0 proposal {m}: {a}->{b} missing"
        out[(m, a, b)] = [p.id for p in rows]
    return out


def test_plan_after_approving_scenario0(seeded_factory, seeded_client) -> None:  # type: ignore[no-untyped-def]
    s = seeded_factory()
    ids = [pid for lst in _scenario0(s).values() for pid in lst]
    s.close()
    c = seeded_client
    officer = login(c, "officer@medrelay.demo")
    empty = c.get("/api/v1/routing/plan", headers=officer).json()
    assert empty["transfers_considered"] == 0 and empty["vehicles"] == []  # nothing approved in a fresh seed
    admin = login(c, "admin@medrelay.demo")
    for pid in ids:
        r = c.post(f"/api/v1/proposals/{pid}/approve", headers=admin)
        assert r.status_code == 200 and r.json()["status"] == "APPROVED", r.text
    r = c.get("/api/v1/routing/plan", headers=officer)
    assert r.status_code == 200, r.text
    plan = r.json()
    assert set(plan) >= {"sim_date", "vehicles", "unassigned", "baseline", "savings", "solver"}
    assert plan["transfers_considered"] == len(ids) and plan["unassigned"] == []
    served = sorted(t for v in plan["vehicles"] for st in v["stops"] if st["action"] == "PICKUP"
                    for t in st["transfer_ids"])
    assert served == sorted(ids)
    for v in plan["vehicles"]:
        assert set(v["vehicle"]) >= {"id", "code", "cold_chain", "base"} and v["vehicle"]["base"]["lat"] is not None
        assert v["duration_min"] <= plan["params"]["shift_min"] and v["max_load"] <= v["vehicle"]["capacity_units"]
        seqs = [st["seq"] for st in v["stops"]]
        assert seqs == list(range(1, len(seqs) + 1))
        for st in v["stops"]:
            assert st["action"] in ("PICKUP", "DELIVERY") and st["facility"]["lon"] is not None
            assert st["medicines"] and st["load_after"] >= 0 and st["arrive_minute"] >= 0
        arrivals = [st["arrive_minute"] for st in v["stops"]]
        assert arrivals == sorted(arrivals)
    assert plan["baseline"]["trips"] == len(ids)
    assert plan["savings"]["km"] >= 0 and plan["savings"]["inr"] >= 0
    assert plan["savings"]["inr"] == round(plan["baseline"]["cost_inr"] - plan["totals"]["cost_inr"], 2)
    assert plan["cost_model"]["per_km_inr"] > 0 and plan["cost_model"]["r2"] > 0.99
    # planning mode also bundles the still-PROPOSED transfers
    plan2 = c.get("/api/v1/routing/plan?include_proposed=true", headers=officer).json()
    assert plan2["transfers_considered"] > len(ids)
    assert plan2["totals"]["transfers"] + len(plan2["unassigned"]) == plan2["transfers_considered"]
    assert plan2["savings"]["inr"] >= 0
    # deterministic
    again = c.get("/api/v1/routing/plan?include_proposed=true", headers=officer).json()
    assert again["vehicles"] == plan2["vehicles"] and again["savings"] == plan2["savings"]


def test_routing_rbac(seeded_client) -> None:  # type: ignore[no-untyped-def]
    c = seeded_client
    for email in ("admin@medrelay.demo", "officer@medrelay.demo", "warehouse@medrelay.demo"):
        assert c.get("/api/v1/routing/plan", headers=login(c, email)).status_code == 200
    for email in ("pharmacist.a@medrelay.demo", "pharmacist.b@medrelay.demo", "auditor@medrelay.demo"):
        assert c.get("/api/v1/routing/plan", headers=login(c, email)).status_code == 403
    assert c.get("/api/v1/routing/plan").status_code == 401


def test_seed_has_solver_stats_and_alternatives(seeded_factory, seeded_client) -> None:  # type: ignore[no-untyped-def]
    c = seeded_client
    body = c.get("/api/v1/proposals/solver-stats", headers=login(c, "officer@medrelay.demo")).json()
    t = body["totals"]
    assert body["step_status"] == "ok" and t["cpsat_medicines"] >= 3
    assert t["objective_cpsat"] <= t["objective_greedy"] and t["improvement_pct"] >= 0
    s = seeded_factory()
    ids = [pid for lst in _scenario0(s).values() for pid in lst]
    rows = list(s.scalars(select(ProposalAlternative)))
    s.close()
    assert rows and all(r.reason_key in rd.ALT_REASON_KEYS for r in rows)
    assert {r.reason_key for r in rows} >= {"NO_SURPLUS", "HIGHER_COST"}
    one = c.get(f"/api/v1/proposals/{ids[0]}", headers=login(c, "admin@medrelay.demo")).json()
    assert isinstance(one["alternatives"], list)
