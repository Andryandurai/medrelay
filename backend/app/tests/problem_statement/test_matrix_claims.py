"""Claims of the matrix that the row checks do not execute.

- Redistribution must not move the shortage: approve EVERY proposal of the seed, recompute, and check that
  no donor becomes a new risk and that the purchase the transfers saved is not shifted to the donors
  (the F4 counterfactual only removed the receivers' cover; the procurement step ignores PROPOSED
  outflows, so the donors' side was never measured).
- Add-on F4 (S) "a budget cap with VED/ABC priority": a smaller budget funds a strict prefix of the
  priority list, V before E before D (the row check only asserts the sort order).
- Row 4 (M) "lead-time-aware alerts" on seed data, not only in a unit call of `risk_level`.

All data is simulated; no API key is used.
"""

from __future__ import annotations

import math

from sqlalchemy import select

from app.core.config import REPO_DIR
from app.db.models import IncomingShipment, SimState
from app.tests.problem_statement.checks import World

DOC = REPO_DIR / "docs" / "PROBLEM-STATEMENT-COVERAGE.md"


def test_approving_every_proposal_moves_no_shortage_to_a_donor(problem_world: World) -> None:
    """Rows 8 and F3/F4: all proposals approved together keep every donor safe and save the purchase net."""
    f = problem_world.fresh()
    with problem_world.api(f) as api:
        risks0 = api.get("/risks", limit=1000)
        props = api.get("/proposals", status="PROPOSED")
        buy0 = api.get("/procurement/suggestions")["items"]
        donors = {(p["from_facility"]["id"], p["medicine"]["id"]) for p in props}
        receivers = {(p["to_facility"]["id"], p["medicine"]["id"]) for p in props}
        assert len(props) >= 3 and len(donors) >= 3
        codes = {p["id"]: api.call("POST", f"/proposals/{p['id']}/approve", "officer").status_code for p in props}
        assert set(codes.values()) == {200}, f"approvals refused by the live re-check: {codes}"
        run = api.call("POST", "/engine/recompute", "officer")
        assert run.status_code == 200 and run.json()["status"] == "OK"
        risks1 = {(r["facility"]["id"], r["medicine"]["id"]): r for r in api.get("/risks", limit=1000)}
        buy1 = api.get("/procurement/suggestions")["items"]

    warned = ("CRITICAL", "HIGH")
    hurt = {
        f"{r['facility']['code']} x {r['medicine']['code']}": r["level"]
        for k in donors
        if (r := risks1[k])["level"] in warned
    }
    assert not hurt, f"donors at risk after all transfers were approved: {hurt}"
    still = {
        f"{r['facility']['code']} x {r['medicine']['code']}": r["level"]
        for k in receivers
        if (r := risks1[k])["level"] in warned
    }
    assert not still, f"receivers still at risk after all transfers were approved: {still}"
    n0 = sum(1 for r in risks0 if r["level"] in warned)
    n1 = sum(1 for r in risks1.values() if r["level"] in warned)
    assert n1 < n0, (n0, n1)

    def units(items: list[dict], keys: set[tuple[int, int]] | None = None) -> int:
        return sum(int(i["qty"]) for i in items if keys is None or (i["facility"]["id"], i["medicine"]["id"]) in keys)

    # The saving measured with the transfers only PROPOSED holds once they are approved: donors buy no more.
    assert units(buy1) <= units(buy0), (units(buy0), units(buy1))
    assert units(buy1, donors) <= units(buy0, donors), (units(buy0, donors), units(buy1, donors))
    assert all(risks1[k]["level"] == "LOW" for k in donors)

    # The coverage doc states these measured values (row 8); a change that moves them must update the doc.
    def count(rows: list[dict], level: str) -> int:
        return sum(1 for r in rows if r["level"] == level)

    r1 = list(risks1.values())
    phrases = [
        f"approving all {len(props)} proposals together",
        f"none of the {len(donors)} donor x medicine pairs is at risk (all LOW)",
        f"network CRITICAL {count(risks0, 'CRITICAL')} -> {count(r1, 'CRITICAL')}, "
        f"HIGH {count(risks0, 'HIGH')} -> {count(r1, 'HIGH')}",
        f"purchase {units(buy0)} -> {units(buy1)} units, donors {units(buy0, donors)} -> {units(buy1, donors)}",
    ]
    text = DOC.read_text(encoding="utf-8")
    assert not [p for p in phrases if p not in text], [p for p in phrases if p not in text]


def test_budget_cap_funds_a_strict_v_e_d_priority_prefix(problem_world: World) -> None:
    """F4 add-on: under a budget cap the planner funds items strictly in priority order (V, E, D)."""
    f = problem_world.fresh()
    with problem_world.api(f) as api:
        meds = {m["id"]: m for m in api.get("/medicines")}
        total = float(api.get("/procurement/suggestions")["total_required_inr"])
        assert total > 0
        for frac in (0.3, 0.6, 0.9):
            budget = round(total * frac, 2)
            res = api.get("/procurement/suggestions", budget_inr=budget)
            items = sorted(res["items"], key=lambda i: i["priority"])
            ok = [bool(i["budget_ok"]) for i in items]
            assert ok and not all(ok), f"budget {budget}: nothing or everything funded ({sum(ok)}/{len(ok)})"
            k = ok.index(False)
            assert not any(ok[k:]), f"budget {budget}: an item after the first unfunded one was funded"
            spent = sum(float(i["value_inr"]) for i in items[:k])
            assert spent <= budget + 1e-6 and spent + float(items[k]["value_inr"]) > budget, (budget, spent)
            ved = [meds[i["medicine"]["id"]]["ved_class"] for i in items]
            assert ved == sorted(ved, key="VED".index), ved


def test_lead_time_rule_fires_on_the_seed(problem_world: World) -> None:
    """Row 4 (M): a series is CRITICAL when stock plus what arrives within the lead time cannot cover the
    lead-time demand, even if the 7-day stockout probability is below 0.5 (measured on seed data)."""
    f = problem_world.fresh()
    with problem_world.api(f) as api:
        lt_only = [r for r in api.get("/risks", limit=1000) if r["level"] == "CRITICAL" and r["p_stockout_7d"] < 0.5]
    assert lt_only, "no seed series is CRITICAL through the lead-time rule alone"
    first = lt_only[0]
    phrase = (
        f"{len(lt_only)} CRITICAL series with P(7 days) under 0.5 ({first['facility']['code']} x "
        f"{first['medicine']['code']}, P(7 days) {first['p_stockout_7d']:g}, {first['on_hand']} on hand"
    )
    assert phrase in DOC.read_text(encoding="utf-8"), f"row 4 of the coverage doc does not state: {phrase}"
    with f() as s:
        today = s.get(SimState, 1).current_sim_date  # type: ignore[union-attr]
        for r in lt_only:
            lt = float(r["lead_time_days"])
            inc = s.scalars(
                select(IncomingShipment).where(
                    IncomingShipment.facility_id == r["facility"]["id"],
                    IncomingShipment.medicine_id == r["medicine"]["id"],
                    IncomingShipment.status == "PENDING",
                )
            )
            # risk.py: overdue receipts count as tomorrow; "within the lead time" = days 0..floor(L).
            # Lead-time demand is approximated by the API's mean daily demand x L (the engine uses the
            # forecast mean over the lead-time window), so this re-derivation is close, not exact.
            within = sum(int(x.qty) for x in inc if max(1, (x.expected_date - today).days) <= math.floor(lt))
            assert r["on_hand"] + within < r["daily_p50"] * lt, (
                f"{r['facility']['code']} x {r['medicine']['code']}: {r['on_hand']} on hand + {within} arriving "
                f"within {lt} days covers the lead-time demand, yet CRITICAL at P(7 days) {r['p_stockout_7d']}"
            )
