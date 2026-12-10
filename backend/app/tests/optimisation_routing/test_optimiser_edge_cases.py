"""Adversarial review of the optim package (independent reviewer, 9 Dec 2026).

* Binding reasons on the REAL seed: re-run the optimise step, capture the exact solver inputs and check every
  stored reason against the optimiser's own feasible pairs and a forced re-solve (not via binding_reason()).
* binding_reason() contract on the inputs the first property test did not draw: receivers without a need,
  cold-chain stock evacuated from a failed fridge, donor risk levels (mirroring run_step's donor filter).
* HIGHER_COST wording when the forced plan is better than a not-proven-optimal plan.
* Routing: every kind of infeasible solver output is rejected by re-simulation; the comparator heuristic is
  skipped above HEURISTIC_COMPARATOR_MAX_JOBS (it measured 9.5 s for 70 transfers) but still runs as fallback.
"""

from __future__ import annotations

import json
import math

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import select

from app.db.models import ProposalAlternative, TransferProposal
from app.engines import redistribute as rd
from app.engines import routing as R
from app.engines.common import get_sim_state
from app.engines.params import EngineParams, load_params
from app.engines.pipeline import PipelineContext

P = EngineParams()
MED = rd.MedInfo(id=1, ved_class="V", pack_size=10, min_remaining_shelf_days=15)
COLD = rd.MedInfo(id=2, ved_class="V", cold_chain=True, pack_size=10, min_remaining_shelf_days=15)


# ---------------------------------------------------------------- binding reasons on the real seed


def _row(p, a):  # type: ignore[no-untyped-def]
    return (
        p.medicine_id,
        p.from_facility_id,
        p.to_facility_id,
        p.batch_id,
        p.qty,
        a.facility_id,
        a.reason_key,
        a.available_units,
        a.distance_km,
        json.dumps(a.details, sort_keys=True),
    )


def test_seed_reasons_match_the_optimisers_feasible_pairs(seeded_factory, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    s = seeded_factory()
    stored = sorted(
        _row(p, a)
        for p in s.scalars(select(TransferProposal).where(TransferProposal.status == "PROPOSED"))
        for a in s.scalars(select(ProposalAlternative).where(ProposalAlternative.proposal_id == p.id))
    )
    assert stored
    captured = []
    orig = rd._write_alternatives

    def spy(session, run_id, props, **kw):  # type: ignore[no-untyped-def]
        captured.append((list(props), kw))
        return orig(session, run_id, props, **kw)

    monkeypatch.setattr(rd, "_write_alternatives", spy)
    state = get_sim_state(s)
    rd.run_step(
        PipelineContext(
            session=s,
            run_id=state.latest_run_id,
            sim_date=state.current_sim_date,
            params=load_params(s),
            trigger="test",
        )
    )
    rerun = []
    checked = higher = 0
    for props, kw in captured:
        mi, params = kw["mi"], kw["params"]
        donors, batches, receivers, routes = kw["donors"], kw["donor_batches"], kw["receivers"], kw["med_routes"]
        live = [b for b in batches if b.shareable > 0 and b.days_to_expiry > 0]
        evac = any(b.evacuate for b in live)
        recv = [r for r in receivers if r.need > 0 or (evac and r.has_cold_chain and r.fridge_online)]
        pairs = rd._pairs(mi, live, donors, recv, routes, params)
        feasible_trips = {(live[bi].facility_id, recv[j].facility_id) for bi, j in pairs}
        chosen = {(p.from_facility_id, p.to_facility_id) for p in props}
        for p in props:
            for a in s.scalars(select(ProposalAlternative).where(ProposalAlternative.proposal_id == p.id)):
                checked += 1
                rerun.append(_row(p, a))
                assert (a.facility_id, p.to_facility_id) not in chosen, "a chosen donor is listed as an alternative"
                feasible = (a.facility_id, p.to_facility_id) in feasible_trips
                assert (a.reason_key == "HIGHER_COST") == feasible, (mi.name, a.facility_id, a.reason_key)
                if feasible:
                    higher += 1
                    forced = rd.solve_medicine(
                        mi,
                        batches,
                        donors.values(),
                        receivers,
                        routes,
                        params,
                        force_trip=(a.facility_id, p.to_facility_id),
                    )
                    assert forced.solver == "CP-SAT"
                    assert any(
                        x.donor_id == a.facility_id and x.receiver_id == p.to_facility_id for x in forced.allocations
                    )
                    assert "re-solve" in a.details["method"] and a.details["delta_objective"] > 0
    assert checked == len(stored) and higher > 0
    # deterministic across processes: the seed (built in another process) stored exactly the same rows
    assert sorted(rerun) == stored
    s.rollback()
    s.close()


# ---------------------------------------------------------------- binding_reason() contract, wider inputs


@settings(max_examples=200, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    on_hand=st.integers(0, 200),
    committed=st.integers(0, 60),
    ss=st.floats(0, 80),
    shares=st.lists(st.tuples(st.integers(0, 60), st.integers(1, 120), st.booleans()), min_size=0, max_size=3),
    need=st.one_of(st.just(0), st.integers(1, 40)),
    daily=st.floats(0.05, 6.0),
    km=st.floats(1, 90),
    minutes=st.floats(5, 2000),
    available=st.booleans(),
    cc_ok=st.booleans(),
    cold=st.booleans(),
    has_cc=st.booleans(),
    level=st.sampled_from([None, "LOW", "MEDIUM", "HIGH", "CRITICAL"]),
    evacuating=st.booleans(),
)
def test_binding_reason_matches_run_step_and_pairs_on_wider_inputs(
    on_hand, committed, ss, shares, need, daily, km, minutes, available, cc_ok, cold, has_cc, level, evacuating
) -> None:  # type: ignore[no-untyped-def]
    """Receivers without a need, evacuated cold-chain batches and donor risk levels included. A donor reaches
    _pairs only through run_step's filter (not CRITICAL/HIGH unless evacuating, capacity > 0)."""
    med = COLD if cold else MED
    batches = [
        rd.DonorBatch(i + 1, 5, s_, d, reason=rd.EVACUATION_REASON if ev and cold else "EXCESS")
        for i, (s_, d, ev) in enumerate(shares)
    ]
    recv = rd.ReceiverInfo(9, need, daily, has_cold_chain=has_cc, fridge_online=True)
    route = rd.RouteInfo(km, minutes, cc_ok, 100.0, available=available)
    donor = rd.DonorInfo(5, on_hand, ss, committed)
    live = [b for b in batches if b.shareable > 0 and b.days_to_expiry > 0]
    eligible = (level not in rd.NON_DONOR_LEVELS or evacuating) and donor.capacity > 0 and bool(live)
    pairs = rd._pairs(med, live, {5: donor}, [recv], {(5, 9): route}, P) if eligible else {}
    out = rd.binding_reason(
        med,
        recv,
        route,
        P,
        level=level,
        evacuating=evacuating,
        on_hand=on_hand,
        committed_out=committed,
        safety_stock_units=ss,
        batches=batches,
    )
    assert (out is None) == bool(pairs), (out, pairs)
    if out is not None:
        assert out[0] in rd.ALT_REASON_KEYS and out[0] != "HIGHER_COST"


def test_receiver_without_need_gets_a_reason_unless_evacuated_stock_can_go() -> None:
    recv0 = rd.ReceiverInfo(9, 0, 2.0, has_cold_chain=True, fridge_online=True)
    route = rd.RouteInfo(20.0, 40.0, True, 200.0)
    kw = {"level": None, "evacuating": False, "on_hand": 100, "committed_out": 0, "safety_stock_units": 10.0}
    plain = rd.binding_reason(COLD, recv0, route, P, batches=[rd.DonorBatch(1, 5, 40, 200)], **kw)
    assert plain is not None and plain[0] == "NO_SURPLUS"  # nothing that may go to a receiver without a need
    evac = rd.binding_reason(COLD, recv0, route, P, batches=[rd.DonorBatch(1, 5, 40, 200, reason="COLD_CHAIN")], **kw)
    assert evac is None


# ---------------------------------------------------------------- HIGHER_COST wording


def _one_receiver_case():  # type: ignore[no-untyped-def]
    med = rd.MedInfo(id=3, ved_class="E", pack_size=10, min_remaining_shelf_days=15)
    batches = [rd.DonorBatch(11, 1, 50, 200), rd.DonorBatch(12, 2, 50, 200)]
    donors = {1: rd.DonorInfo(1, 120, 10.0), 2: rd.DonorInfo(2, 120, 10.0)}
    recvs = [rd.ReceiverInfo(9, 30, 2.0, True, True)]
    routes = {(1, 9): rd.RouteInfo(10.0, 30.0, True, 100.0), (2, 9): rd.RouteInfo(30.0, 60.0, True, 400.0)}
    return med, batches, donors, recvs, routes


def test_higher_cost_wording_when_the_plan_was_not_proven_optimal() -> None:
    med, batches, donors, recvs, routes = _one_receiver_case()
    best = rd.solve_medicine(med, batches, donors.values(), recvs, routes, P, seed=1)
    ev_best = rd.evaluate(med, best, batches, recvs, routes, P)
    # a time-limited main solve that stopped at a worse plan (e.g. FEASIBLE): forcing the trip from donor 1
    # (the better donor) finds a better plan, so the text must not claim "equally good" or "worse"
    stale = rd.SolveResult([rd.Allocation(12, 2, 9, 30)], "CP-SAT", "FEASIBLE", None, {9: 0})
    ev_stale = rd.evaluate(med, stale, batches, recvs, routes, P)
    assert ev_stale["objective"] > ev_best["objective"]
    counter = {"rows": 0, "resolves": 0, "estimates": 0}
    key, text, details = rd._price_alternative(
        med, stale, ev_stale, 1, P, 1, 9, {2}, donors, batches, recvs, routes, counter
    )
    assert key == "HIGHER_COST" and details["delta_objective"] < 0
    assert "better" in text and "equally good" not in text and "worsen" not in text
    # on a proven-optimal plan the forced trip is never better
    key, text, details = rd._price_alternative(
        med, best, ev_best, 1, P, 2, 9, {1}, donors, batches, recvs, routes, counter
    )
    assert details["delta_objective"] > 0 and "worsen the plan" in text


# ---------------------------------------------------------------- routing: infeasible solver output is rejected

COORDS = {1: (0.0, 0.0), 2: (10.0, 0.0), 3: (10.0, 10.0), 4: (0.0, 10.0), 5: (60.0, 60.0)}
COST = R.CostModel(fixed_inr=300.0, per_km_inr=18.0)


def _legs(closed=()):  # type: ignore[no-untyped-def]
    return {
        (a, b): R.Leg(
            round(math.hypot(xa - xb, ya - yb), 3), round(2.0 * math.hypot(xa - xb, ya - yb), 3), (a, b) not in closed
        )
        for a, (xa, ya) in COORDS.items()
        for b, (xb, yb) in COORDS.items()
        if a != b
    }


VANS = [R.Van(1, "VAN-01", 1, False, 50), R.Van(2, "VAN-CC-01", 1, True, 50)]
JOBS = [R.Job(1, 2, 3, 20), R.Job(2, 3, 4, 20, cold_chain=True), R.Job(3, 2, 4, 40)]

BUGS = {  # what a buggy solver could return for JOBS (job index, P/D) on vehicle id -> the check that catches it
    "delivery before pickup": {1: [(0, "D"), (0, "P")]},
    "cold chain on an ordinary van": {1: [(1, "P"), (1, "D")]},
    "over capacity": {1: [(0, "P"), (2, "P"), (0, "D"), (2, "D")]},
    "pickup and delivery on different vans": {1: [(0, "P")], 2: [(0, "D")]},
    "closed road driven": {1: [(0, "P"), (0, "D")]},
}


@pytest.mark.parametrize("bug", sorted(BUGS))
def test_every_kind_of_infeasible_solver_output_is_rejected(bug, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    legs = _legs(closed={(2, 3)} if bug == "closed road driven" else ())
    routes = {v.id: [] for v in VANS}
    routes.update(BUGS[bug])
    served = {ji for seq in BUGS[bug].values() for ji, _k in seq}
    monkeypatch.setattr(
        R,
        "solve_ortools",
        lambda jobs, idx, vans, lg, cost, rp: (
            dict(routes),
            [i for i in idx if i not in served],
            {"status": "SUCCESS", "ms": 1.0},
        ),
    )
    rp = R.RoutingParams(max_cold_min=240.0)
    plan = R.plan_routes(JOBS, VANS, legs, COST, rp)
    assert plan.solver.get("ortools_error") == "route failed re-simulation", bug
    for r in plan.routes:
        assert R.simulate(r.van, r.visits, JOBS, legs, COST, rp).ok
        for ji, _k in r.visits:
            assert not JOBS[ji].cold_chain or r.van.cold_chain
    served_ok = {ji for r in plan.routes for ji, _k in r.visits}
    assert len(served_ok) + len(plan.unassigned) == len(JOBS)


def test_cold_box_is_enforced_by_every_method() -> None:
    """A cold-chain transfer must reach the receiver within max_cold_min of its pickup, even in a bundle."""
    jobs = [R.Job(1, 2, 3, 10, cold_chain=True), R.Job(2, 2, 5, 10), R.Job(3, 5, 3, 10)]
    legs = _legs()
    rp = R.RoutingParams(max_cold_min=60.0)  # 2 -> 3 is 20 min + 15 min loading: fine alone, not via 5
    for method in ("auto", "ortools", "heuristic"):
        plan = R.plan_routes(jobs, VANS, legs, COST, rp, method=method)
        for r in plan.routes:
            pos = {(ji, k): i for i, (ji, k) in enumerate(r.visits)}
            if (0, "P") in pos:
                assert r.ev.arrivals[pos[(0, "D")]] - r.ev.arrivals[pos[(0, "P")]] <= 60.0 + 1e-6, method


# ---------------------------------------------------------------- routing: bounded comparator


def test_comparator_heuristic_is_skipped_above_the_cap_but_still_the_fallback(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    legs = _legs()
    rp = R.RoutingParams(max_cold_min=240.0)
    monkeypatch.setattr(R, "HEURISTIC_COMPARATOR_MAX_JOBS", 2)
    calls = []
    orig = R.solve_heuristic
    monkeypatch.setattr(R, "solve_heuristic", lambda *a, **k: calls.append(1) or orig(*a, **k))
    plan = R.plan_routes(JOBS, VANS, legs, COST, rp)  # 3 transfers > cap: OR-Tools only (+ exact certificate)
    assert calls == [] and plan.solver["heuristic_skipped"] is True and "heuristic_cost_inr" not in plan.solver
    assert not plan.unassigned and plan.solver["proved_optimal"] is True

    def boom(*_a, **_k):  # type: ignore[no-untyped-def]
        raise RuntimeError("routing unavailable")

    monkeypatch.setattr(R, "solve_ortools", boom)
    fb = R.plan_routes(JOBS, VANS, legs, COST, rp)
    assert calls == [1] and fb.solver["heuristic_ms"] >= 0 and "heuristic_cost_inr" in fb.solver
    assert not fb.unassigned
