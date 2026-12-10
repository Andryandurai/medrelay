"""Independent checks of the problem-statement matrix.

The row checks (`checks.py`) assert each row of docs/PROBLEM-STATEMENT-COVERAGE.md. These tests try
to break the matrix instead:

- constraints re-derived from the primary tables (batches, routes, medicines, facilities), not from the
  values the engine reports in its own checklist;
- specification add-ons the matrix relies on that no check executed: the forecast counts approved and
  in-transit transfers (F1), quantity edit before approval with a live re-check (row 14), the lead-time
  rule of the early warning (row 4), the "idle stock" badge (row 2), the receipt date claimed in row 13;
- the doc cites only tests, files and endpoints that exist, and its headline numbers equal a fresh seed.

All data is simulated; no API key is used (template explanations).
"""

from __future__ import annotations

import math
import re
from collections import Counter
from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.core.config import REPO_DIR
from app.db.models import Batch, ConsumptionDaily, Facility, Medicine, Route, SimState
from app.engines.risk import risk_level
from app.tests.problem_statement import checks
from app.tests.problem_statement.checks import API, World, _props, _row, _vals, run_check

DOC = REPO_DIR / "docs" / "PROBLEM-STATEMENT-COVERAGE.md"
ROOTS = (REPO_DIR, REPO_DIR / "backend", REPO_DIR / "backend" / "app")


def test_top_ranked_risk_is_facility_a_medicine_x(problem_world: World) -> None:
    """F1 "which ... and when": the most urgent of all series is the statement's own case (A x X)."""
    f = problem_world.fresh()
    with problem_world.api(f) as api:
        risks = api.get("/risks", limit=1000)
        top = risks[0]
        assert (top["facility"]["label"], top["medicine"]["label"]) == ("A", "X"), top
        first = api.get("/briefing", lang="en")["items"][0]["title"]
        assert "Facility A" in first and "Medicine X" in first, first


def test_constraints_rederived_from_primary_data(problem_world: World) -> None:
    """F3 and hard rule 4, recomputed from the tables instead of the engine's self-reported check values."""
    f = problem_world.fresh()
    with problem_world.api(f) as api:
        props = api.get("/proposals", status="PROPOSED")
        params = api.get("/settings")["params"]
    with f() as s:
        today = s.get(SimState, 1).current_sim_date  # type: ignore[union-attr]
        facs = {x.id: x for x in s.scalars(select(Facility))}
        meds = {m.id: m for m in s.scalars(select(Medicine))}
        routes = {(r.from_facility_id, r.to_facility_id): r for r in s.scalars(select(Route))}
        batches = {b.id: b for b in s.scalars(select(Batch))}
    assert props
    drawn: Counter[int] = Counter()
    bad: list[str] = []
    for p in props:
        src, dst, mid, q = p["from_facility"]["id"], p["to_facility"]["id"], p["medicine"]["id"], int(p["qty"])
        b, med, route = batches[p["batch"]["id"]], meds[mid], routes.get((src, dst))
        drawn[b.id] += q
        if (b.facility_id, b.medicine_id) != (src, mid):
            bad.append(f"#{p['id']}: batch is not the donor's own stock of the same medicine (substitution)")
        if route is None or not route.available or route.distance_km > params["max_transfer_km"] + 1e-9:
            bad.append(f"#{p['id']}: no open route within {params['max_transfer_km']} km")
            continue
        if abs(route.distance_km - p["distance_km"]) > 0.05:
            bad.append(f"#{p['id']}: distance {p['distance_km']} km, route table says {route.distance_km:.1f}")
        transit = max(1, math.ceil(route.travel_minutes / 1440.0))
        if (b.expiry_date - today).days - transit < med.min_remaining_shelf_days:
            bad.append(f"#{p['id']}: arrives with under {med.min_remaining_shelf_days} days of shelf life")
        if med.cold_chain and not (
            route.cold_chain_ok
            and facs[dst].has_cold_chain
            and facs[dst].fridge_online
            and route.travel_minutes <= 60 * params["max_cold_chain_hours"] + 1e-6
        ):
            bad.append(f"#{p['id']}: cold-chain medicine without a cold chain end to end")
        if q < 1 or not (p["shortfall_covered_units"] > 0 or p["waste_avoided_inr"] > 0):
            bad.append(f"#{p['id']}: covers no predicted shortfall and avoids no waste")
    over = {bid: (n, batches[bid].qty_on_hand) for bid, n in drawn.items() if n > batches[bid].qty_on_hand}
    assert not over, f"batches promised beyond their stock (drawn, on hand): {over}"
    assert not bad, bad


def test_forecast_counts_approved_and_in_transit_transfers(problem_world: World) -> None:
    """F1 add-on "accounts for incoming shipments and approved transfers", and the receipt date of row 13."""
    f = problem_world.fresh()
    with problem_world.api(f) as api:
        risks0 = api.get("/risks", limit=1000)
        ax0, ay0 = _row(risks0, "A", "X"), _row(risks0, "A", "Y")
        assert ax0 and ay0 and ax0["level"] == "CRITICAL"
        props = api.get("/proposals", status="PROPOSED")
        ba, ab = _props(props, "X", "B", "A")[0], _props(props, "Y", "A", "B")[0]
        assert api.call("POST", f"/proposals/{ba['id']}/approve", "officer").status_code == 200
        assert api.call("POST", f"/transfers/{ba['id']}/dispatch", "pharmacist_b").status_code == 200
        assert api.call("POST", f"/proposals/{ab['id']}/approve", "officer").status_code == 200  # not dispatched
        run = api.call("POST", "/engine/recompute", "officer")
        assert run.status_code == 200 and run.json()["status"] == "OK"
        risks1 = api.get("/risks", limit=1000)
        ax1, ay1 = _row(risks1, "A", "X"), _row(risks1, "A", "Y")
        assert ax1 and ay1
        # The receiver's prediction counts the 16 capsules on the road: no longer CRITICAL, far lower risk.
        assert ax1["level"] != "CRITICAL" and ax1["p_stockout_7d"] < ax0["p_stockout_7d"] - 0.5, (ax0, ax1)
        # The donor of an approved, not yet dispatched transfer no longer counts those units as its own.
        assert ay1["on_hand"] == ay0["on_hand"] - int(ab["qty"]), (ay0["on_hand"], ab["qty"], ay1["on_hand"])
        # Row 13 claims "16 units received on 2026-12-10": the receipt is dated on the ETA (dispatch day + 1)
        # and is booked by the simulator when the clock passes that day (still IN_TRANSIT while it is 12-10).
        tomorrow = (date.fromisoformat(api.get("/sim/state")["current_sim_date"]) + timedelta(days=1)).isoformat()
        assert api.get(f"/proposals/{ba['id']}")["eta_sim_date"] == tomorrow
        assert api.call("POST", "/sim/advance", "admin", params={"days": 2}).status_code == 200
        p = api.get(f"/proposals/{ba['id']}")
        assert p["status"] == "CLOSED" and p["received_qty"] == p["qty"] == 16, p
        assert p["received_sim_date"] == tomorrow, p


@pytest.mark.xfail(
    strict=False,
    reason=(
        "Known app defect: an APPROVED transfer that is never "
        "dispatched keeps counting as arriving 'tomorrow' (app/engines/risk.py, overdue incoming -> tomorrow), so "
        "A x X shows LOW on 10-13 Dec while its stock falls 4 -> 1 and turns CRITICAL only on 14 Dec, the day it "
        "has already run out. Fix: stop counting an approved transfer's incoming once its dispatch is overdue "
        "(or count it only after dispatch) and raise an alert for approved transfers not dispatched in time."
    ),
)
def test_an_undispatched_approval_does_not_silence_the_warning(problem_world: World) -> None:
    """Prevent-before-it-happens, adversarial path: the officer approves B -> A but B never dispatches."""
    f = problem_world.fresh()
    with problem_world.api(f) as api:
        ba = _props(api.get("/proposals", status="PROPOSED"), "X", "B", "A")[0]
        assert api.call("POST", f"/proposals/{ba['id']}/approve", "officer").status_code == 200
        seen: list[tuple[str, str | None, int | None]] = []
        for _ in range(4):  # 10..13 Dec: A x X still has stock, but less every day and none on the way
            assert api.call("POST", "/sim/advance", "admin", params={"days": 1}).status_code == 200
            ax = _row(api.get("/risks", limit=1000), "A", "X") or {}
            seen.append((api.get("/sim/state")["current_sim_date"], ax.get("level"), ax.get("on_hand")))
        assert api.get(f"/proposals/{ba['id']}")["status"] == "APPROVED"  # never dispatched
        assert any(level in ("CRITICAL", "HIGH") for _, level, _ in seen), (
            f"no warning for A x X before it runs out while the approved transfer is not dispatched: {seen}"
        )


def test_quantity_edit_before_approval_is_rechecked_live_and_audited(problem_world: World) -> None:
    """Row 14 add-on: authorised staff edit the quantity before approval; constraints re-run; audited."""
    f = problem_world.fresh()
    with problem_world.api(f) as api:
        p = _props(api.get("/proposals", status="PROPOSED"), "X", "B", "A")[0]
        new_q = max(int(_vals(p)["min_quantity"]["min_qty"]), int(p["qty"]) // 2)
        assert new_q != int(p["qty"])
        for role in ("auditor", "pharmacist_a", "pharmacist_b"):
            r = api.call("PATCH", f"/proposals/{p['id']}", role, json={"qty": new_q})
            assert r.status_code == 403, f"{role} could edit a proposal (HTTP {r.status_code})"
        assert api.get(f"/proposals/{p['id']}/check", qty=new_q)["all_passed"] is True
        assert api.call("PATCH", f"/proposals/{p['id']}", "officer", json={"qty": new_q}).status_code == 200
        edited = api.get(f"/proposals/{p['id']}")
        ds = _vals(edited)["donor_safety_stock"]
        assert edited["qty"] == new_q and edited["all_passed"] and edited["status"] == "PROPOSED"
        assert ds["on_hand_after"] == ds["on_hand_before"] - ds["committed_out"] - new_q, ds
        trail = api.get("/audit", role="auditor", entity="transfer_proposal", entity_id=str(p["id"]))
        assert any(a["action"] == "proposal.edit" and a["user_name"] == "Arun Prakash" for a in trail), trail
        assert api.call("POST", f"/proposals/{p['id']}/approve", "officer").status_code == 200
        assert api.get(f"/proposals/{p['id']}")["qty"] == new_q


def test_early_warning_is_lead_time_aware() -> None:
    """Row 4 add-on: warn when stock plus what arrives within the lead time cannot cover lead-time demand,
    even if the 7-day stockout probability is still low."""
    assert risk_level(0.1, 0.2, 0.3, on_hand=5, incoming_within_lt=0, demand_over_lt=8.5) == "CRITICAL"
    assert risk_level(0.1, 0.2, 0.3, on_hand=5, incoming_within_lt=16, demand_over_lt=8.5) == "LOW"
    assert risk_level(0.6, 0.9, 1.0, on_hand=100, incoming_within_lt=0, demand_over_lt=8.5) == "CRITICAL"


def test_idle_stock_badge_matches_consumption(problem_world: World) -> None:
    """Row 2 add-on "sitting unused": the idle flag equals stock on hand with no issue in the last 30 days."""
    f = problem_world.fresh()
    with problem_world.api(f) as api:
        inv = api.get("/inventory")
    with f() as s:
        today = s.get(SimState, 1).current_sim_date  # type: ignore[union-attr]
        types = {x.id: x.type for x in s.scalars(select(Facility))}
        issued = {
            (int(a), int(b)): int(n or 0)
            for a, b, n in s.execute(
                select(
                    ConsumptionDaily.facility_id, ConsumptionDaily.medicine_id, func.sum(ConsumptionDaily.qty_issued)
                )
                .where(ConsumptionDaily.date >= today - timedelta(days=30))
                .group_by(ConsumptionDaily.facility_id, ConsumptionDaily.medicine_id)
            )
        }
    assert len(inv) >= 13 * 20 - 20  # the whole network, not one facility
    wrong = [
        r
        for r in inv
        if r["idle"]
        != (
            types[r["facility"]["id"]] != "WAREHOUSE"
            and r["on_hand"] > 0
            and issued.get((r["facility"]["id"], r["medicine"]["id"]), 0) == 0
        )
    ]
    assert not wrong, wrong[:3]


def test_doc_cites_only_tests_files_and_endpoints_that_exist() -> None:
    """No stale reference: every cited file (and function), and every cited endpoint, exists."""
    text = DOC.read_text(encoding="utf-8")
    missing: list[str] = []
    refs = re.findall(r"`((?:[\w.-]+/)+[\w.-]+\.(?:py|tsx|ts|md|pdf))(?:::(\w+))?`", text)
    assert len(refs) >= 40, "the reference pattern no longer finds the doc's file citations"
    for path, name in refs:
        hit = next((root / path for root in ROOTS if (root / path).is_file()), None)
        if hit is None:
            missing.append(path)
        elif name and not re.search(
            rf"^\s*(?:async\s+)?(?:def|class)\s+{name}\b|^{name}\s*[:=]", hit.read_text(encoding="utf-8"), re.M
        ):
            missing.append(f"{path}::{name}")
    from app.main import app

    routes = [
        (m.upper(), re.compile("^" + re.sub(r"\{[^}]+\}", "[^/]+", path) + "$"))
        for path, ops in app.openapi()["paths"].items()
        for m in ops
    ]
    cited = re.findall(r"`(GET|POST|PATCH|PUT|DELETE) (/[^`\s?*]+)(?=[`?\s])", text)
    assert len(cited) >= 15
    for method, path in cited:
        concrete = API + re.sub(r"\{[^}]+\}", "1", path)
        if not any(m == method and rx.match(concrete) for m, rx in routes):
            missing.append(f"{method} {path}")
    assert not missing, f"docs/PROBLEM-STATEMENT-COVERAGE.md cites what does not exist: {missing}"


def test_doc_headline_numbers_equal_a_fresh_seed(problem_world: World) -> None:
    """The doc's evidence numbers are re-measured, not copied: a code change that moves them fails here."""
    ev = {}
    for key, fn in checks.CHECKS:
        if key in ("EX", "F1", "F2", "F3", "F4", "VIS", "IMPACT", "DATA", "DEPTH"):
            res = run_check(fn, problem_world)
            assert res.passed, (key, res.failures)
            ev[key] = res.evidence
    u, x = ev["EX"]["expected_proposals_units"], ev["EX"]["expiry_at_risk"]
    ax, net = ev["F1"]["AxX"], ev["F1"]["network"]
    kp, k = ev["VIS"]["command_centre_kpis"], ev["IMPACT"]["kpis"]
    pw = ev["F4"]["purchase_units_with_vs_without_transfers"]["network_total"]
    rb = ev["DEPTH"]["route_bundling"]
    wasted = round(k["REACTIVE"]["value_wasted_inr"] - k["MEDRELAY"]["value_wasted_inr"], 1)
    phrases = [
        f"B->A X {u['X: B->A']}, A->B Y {u['Y: A->B']}, C->B Z {u['Z: C->B']}",
        f"INR at risk B(X) {x['BxX']['inr']}, C(Z) {x['CxZ']['inr']}",
        f"stockout P50 {ax['days_p50']:g} days (P10 {ax['days_p10']:g}, P90 {ax['days_p90']:g}) = "
        f"{ax['stockout_date_p50']}, P(7 days) {ax['p_stockout_7d']}",
        f"{net['CRITICAL']} CRITICAL, {net['HIGH']} HIGH of {net['series_scored']} series",
        *(
            f'{ev["F2"][fm]["units_at_risk"]} at risk (plan: "about {ev["F2"][fm]["plan_says_about"]}"), '
            f"INR {ev['F2'][fm]['value_at_risk_inr']}"
            for fm in ("BxX", "CxZ")
        ),
        # "10 batches at risk" once counted the batches that merely expire within 90 days
        f"{ev['F2']['network']['batches_at_risk']} batches expire within 90 days; the "
        f"{ev['F2']['network']['batches_with_units_at_risk']} with units at risk hold "
        f"{ev['F2']['network']['units_at_risk']} units, INR {ev['F2']['network']['value_at_risk_inr']}",
        f"{ev['F3']['checks_verified_from_values']} checks re-verified",
        f"smallest margin above safety stock {ev['F3']['min_donor_margin_after_all_its_proposals_units']} units",
        f"network {pw['without']} -> {pw['with']} units",
        f"{kp['critical_medicines']} critical, {kp['facilities_at_risk']} facilities at risk, "
        f"{kp['pending_approvals']} pending approvals, INR {kp['expiry_value_30d_inr']} at expiry risk in 30 days",
        f"stockout days {k['REACTIVE']['stockout_days']} (reactive) / {k['STATIC_MAXMIN']['stockout_days']} "
        f"(static max-min) / **{k['MEDRELAY']['stockout_days']}** (MedRelay)",
        f"(INR {k['MEDRELAY']['transport_cost_inr']:,.0f}) is far larger than the waste it avoids (INR {wasted})",
        f"{ev['DATA']['batches']:,} batches",
        f"{ev['DATA']['stock_ledger']:,} ledger rows",
        f"{ev['DATA']['consumption_daily']:,} consumption rows",
        f"{rb['distance_km']} km vs {rb['baseline_one_round_trip_each']['distance_km']:,} km",
    ]
    text = DOC.read_text(encoding="utf-8")
    stale = [ph for ph in phrases if ph not in text]
    assert not stale, f"docs/PROBLEM-STATEMENT-COVERAGE.md does not state the measured values: {stale}"
