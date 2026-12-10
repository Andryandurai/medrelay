"""Multi-stop route bundling on constructed networks: feasibility (pickup before delivery on the same vehicle,
capacity, cold chain, cold box, shift, closed roads), savings vs dedicated trips, determinism, fallback."""

from __future__ import annotations

import math

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.engines import routing as R

COORDS = {1: (0.0, 0.0), 2: (10.0, 0.0), 3: (10.0, 10.0), 4: (0.0, 10.0), 5: (20.0, 5.0), 6: (-10.0, 5.0)}
COST = R.CostModel(fixed_inr=300.0, per_km_inr=18.0)


def euclid_legs(coords, closed=()):  # type: ignore[no-untyped-def]
    legs = {}
    for a, (xa, ya) in coords.items():
        for b, (xb, yb) in coords.items():
            if a != b:
                km = math.hypot(xa - xb, ya - yb)
                legs[(a, b)] = R.Leg(round(km, 3), round(2.0 * km, 3), (a, b) not in closed)
    return legs


LEGS = euclid_legs(COORDS)
VANS = [R.Van(1, "VAN-01", 1, False, 100), R.Van(2, "VAN-CC-01", 1, True, 50)]
JOBS = [
    R.Job(101, 2, 3, 20), R.Job(102, 3, 4, 30), R.Job(103, 5, 2, 10, cold_chain=True), R.Job(104, 6, 4, 40),
    R.Job(105, 4, 5, 15), R.Job(106, 2, 6, 25, cold_chain=True),
]


def check_plan(plan, jobs, vans, legs, rp):  # type: ignore[no-untyped-def]
    """Independent feasibility checks (not via simulate())."""
    vans_by = {v.id: v for v in vans}
    seen: dict[int, int] = {}
    for r in plan.routes:
        van = vans_by[r.van.id]
        load = 0
        pos: dict[int, dict[str, int]] = {}
        facs = [van.base]
        for k, (ji, kind) in enumerate(r.visits):
            job = jobs[ji]
            pos.setdefault(ji, {})[kind] = k
            load += job.qty if kind == "P" else -job.qty
            assert 0 <= load <= van.capacity
            if job.cold_chain:
                assert van.cold_chain, "cold-chain transfer on a normal vehicle"
            facs.append(job.pickup if kind == "P" else job.delivery)
        facs.append(van.base)
        for ji, p in pos.items():
            assert set(p) == {"P", "D"} and p["P"] < p["D"], "pickup before delivery on the same vehicle"
            assert ji not in seen, "a transfer is served twice"
            seen[ji] = van.id
            if jobs[ji].cold_chain:
                assert r.ev.arrivals[p["D"]] - r.ev.arrivals[p["P"]] <= rp.max_cold_min + 1e-6
        travel = 0.0
        for a, b in zip(facs, facs[1:], strict=False):
            if a != b:
                assert legs[(a, b)].available, f"closed road {a}->{b} used"
                travel += legs[(a, b)].minutes
        assert travel <= r.ev.duration_min + 1e-6 <= rp.shift_min + 1e-6
        assert r.ev.ok and r.ev.max_load <= van.capacity
    unassigned = {tid for tid, _k in plan.unassigned}
    for ji, job in enumerate(jobs):
        assert (ji in seen) != (job.transfer_id in unassigned), f"transfer {job.transfer_id} lost or doubled"
    return seen


def test_plan_is_feasible_and_cheaper_than_dedicated_trips() -> None:
    rp = R.RoutingParams(max_cold_min=240.0)
    plan = R.plan_routes(JOBS, VANS, LEGS, COST, rp)
    seen = check_plan(plan, JOBS, VANS, LEGS, rp)
    assert len(seen) == len(JOBS) and not plan.unassigned
    assert plan.baseline["trips"] == len(JOBS)
    assert plan.savings["km"] > 0 and plan.savings["inr"] > 0 and plan.savings["minutes"] > 0
    assert plan.savings["trips"] == len(JOBS) - len(plan.routes)
    assert "OR-Tools" in plan.solver["method"] and plan.solver["status"] in ("SUCCESS", "OPTIMAL")
    assert plan.solver["plan_cost_inr"] <= plan.solver["heuristic_cost_inr"] + 0.05
    # baseline = cheapest dedicated base -> pickup -> delivery -> base trip per transfer
    ded = sum(R.dedicated_trip(j, i, VANS, JOBS, LEGS, COST, rp)[1].cost_inr for i, j in enumerate(JOBS))
    assert abs(plan.baseline["cost_inr"] - ded) < 0.05


def test_deterministic() -> None:
    rp = R.RoutingParams(max_cold_min=240.0)
    a = R.plan_routes(JOBS, VANS, LEGS, COST, rp)
    b = R.plan_routes(JOBS, VANS, LEGS, COST, rp)
    assert [(r.van.id, r.visits) for r in a.routes] == [(r.van.id, r.visits) for r in b.routes]
    assert a.savings == b.savings and a.baseline == b.baseline


def test_fallback_when_ortools_fails(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def boom(*_a, **_k):  # type: ignore[no-untyped-def]
        raise RuntimeError("routing unavailable")

    monkeypatch.setattr(R, "solve_ortools", boom)
    rp = R.RoutingParams(max_cold_min=240.0)
    plan = R.plan_routes(JOBS, VANS, LEGS, COST, rp)
    assert plan.solver["method"].startswith("cheapest-insertion") and plan.solver["status"] == "HEURISTIC"
    assert "ortools_error" in plan.solver
    check_plan(plan, JOBS, VANS, LEGS, rp)
    assert plan.savings["inr"] >= 0
    h = R.plan_routes(JOBS, VANS, LEGS, COST, rp, method="heuristic")
    assert [(r.van.id, r.visits) for r in h.routes] == [(r.van.id, r.visits) for r in plan.routes]


def test_infeasible_solver_output_is_rejected(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """A (simulated) solver bug delivering before pickup is caught by re-simulation; the heuristic plan wins."""
    def bad(jobs, idx, vans, legs, cost, rp):  # type: ignore[no-untyped-def]
        return {vans[0].id: [(0, "D"), (0, "P")]}, [i for i in idx if i != 0], {"status": "SUCCESS", "ms": 1.0}

    monkeypatch.setattr(R, "solve_ortools", bad)
    rp = R.RoutingParams(max_cold_min=240.0)
    plan = R.plan_routes(JOBS, VANS, LEGS, COST, rp)
    assert plan.solver["ortools_error"] == "route failed re-simulation"
    check_plan(plan, JOBS, VANS, LEGS, rp)


def test_closed_road_is_never_driven() -> None:
    legs = euclid_legs(COORDS, closed={(2, 3), (4, 5)})
    rp = R.RoutingParams(max_cold_min=240.0)
    plan = R.plan_routes(JOBS, VANS, legs, COST, rp)
    check_plan(plan, JOBS, VANS, legs, rp)  # asserts no closed directed road is driven
    reasons = dict(plan.unassigned)
    for tid in (101, 105):  # direct road closed: served only through a detour stop, or ROUTE_CLOSED
        assert tid not in reasons or reasons[tid] == "ROUTE_CLOSED"


def test_closed_direct_road_alone_is_unassigned_but_a_bundle_can_bypass_it() -> None:
    legs = euclid_legs(COORDS, closed={(2, 3)})
    rp = R.RoutingParams(max_cold_min=240.0)
    alone = R.plan_routes([R.Job(1, 2, 3, 10)], VANS, legs, COST, rp)
    assert alone.unassigned == [(1, "ROUTE_CLOSED")] and alone.routes == []
    # a second transfer 2 -> 4 lets the van go 2 -> 4 -> 3 instead of the closed 2 -> 3
    both = R.plan_routes([R.Job(1, 2, 3, 10), R.Job(2, 2, 4, 10)], VANS, legs, COST, rp)
    assert both.unassigned == []
    check_plan(both, [R.Job(1, 2, 3, 10), R.Job(2, 2, 4, 10)], VANS, legs, rp)
    assert both.baseline["served_only_by_bundling"] == 1 and both.baseline["trips"] == 1
    assert both.solver["proved_optimal"] is True


def test_small_plans_are_proven_optimal_by_enumeration() -> None:
    rp = R.RoutingParams(max_cold_min=240.0)
    for k in range(0, len(JOBS) - 3):
        jobs = JOBS[k:k + 4]
        plan = R.plan_routes(jobs, VANS, LEGS, COST, rp)
        served, cost, _routes = R.exhaustive_plan(jobs, VANS, LEGS, COST, rp)
        assert plan.solver["proved_optimal"] is True and plan.solver["exact_served"] == served == len(jobs)
        assert abs(plan.solver["plan_cost_inr"] - cost) <= 0.05 and plan.solver["exact_cost_inr"] == cost
    big = R.plan_routes(JOBS, VANS, LEGS, COST, rp)  # 6 transfers: too many to enumerate
    assert big.solver["proved_optimal"] is None and "exact_cost_inr" not in big.solver


def test_pd_sequences_count() -> None:
    for k, expected in ((1, 1), (2, 6), (3, 90)):
        seqs = R._pd_sequences(list(range(k)))
        assert len(seqs) == expected == math.factorial(2 * k) // 2**k
        assert len({tuple(x) for x in seqs}) == expected


def test_unassigned_reasons() -> None:
    rp = R.RoutingParams(max_cold_min=240.0)
    no_cc = R.plan_routes([R.Job(1, 2, 3, 10, cold_chain=True)], [VANS[0]], LEGS, COST, rp)
    assert no_cc.unassigned == [(1, "NO_COLD_CHAIN_VAN")]
    big = R.plan_routes([R.Job(2, 2, 3, 1000)], VANS, LEGS, COST, rp)
    assert big.unassigned == [(2, "OVER_CAPACITY")]
    short = R.plan_routes([R.Job(3, 5, 6, 10)], VANS, LEGS, COST, R.RoutingParams(shift_min=30.0))
    assert short.unassigned == [(3, "SHIFT_TOO_SHORT")]
    cold = R.plan_routes([R.Job(4, 5, 6, 10, cold_chain=True)], VANS, LEGS, COST, R.RoutingParams(max_cold_min=60))
    assert cold.unassigned == [(4, "COLD_BOX_TIME")]  # 60 min drive + 15 min loading > 60 min cold box
    # a tight shift: every transfer fits alone, not all fit together -> FLEET_FULL for the rest
    rp_tight = R.RoutingParams(shift_min=150.0, max_cold_min=240.0)
    full = R.plan_routes(JOBS, VANS, LEGS, COST, rp_tight)
    keys = {k for _t, k in full.unassigned}
    assert keys == {"FLEET_FULL"} and full.routes
    check_plan(full, JOBS, VANS, LEGS, rp_tight)
    empty = R.plan_routes([], VANS, LEGS, COST)
    assert empty.routes == [] and empty.solver["status"] == "NO_TRANSFERS" and empty.savings["km"] == 0.0


def test_cold_box_limit_inside_a_bundle() -> None:
    rp = R.RoutingParams(max_cold_min=80.0)  # 5 -> 2: 22.4 km = 44.7 min + 15 min loading: fits alone
    plan = R.plan_routes(JOBS, VANS, LEGS, COST, rp)
    check_plan(plan, JOBS, VANS, LEGS, rp)  # asserts arrival(D) - arrival(P) <= 80 for every cold transfer


def test_fit_cost_model() -> None:
    m = R.fit_cost_model([(km, 300 + 18 * km) for km in (5.0, 12.5, 30.0, 47.0)])
    assert m.fixed_inr == pytest.approx(300.0) and m.per_km_inr == pytest.approx(18.0) and m.r2 == 1.0
    one = R.fit_cost_model([(10.0, 150.0), (10.0, 150.0)])
    assert one.fixed_inr == 0.0 and one.per_km_inr == 15.0 and one.r2 is None
    assert R.fit_cost_model([]).per_km_inr == 0.0


@st.composite
def instances(draw):  # type: ignore[no-untyped-def]
    coords = {i: (draw(st.floats(0, 40)), draw(st.floats(0, 40))) for i in range(1, 7)}
    n_vans = draw(st.integers(1, 3))
    vans = [R.Van(k + 1, f"V{k}", draw(st.integers(1, 6)), draw(st.booleans()), draw(st.integers(40, 150)))
            for k in range(n_vans)]
    jobs = []
    for t in range(draw(st.integers(1, 6))):
        a = draw(st.integers(1, 6))
        b = draw(st.integers(1, 6).filter(lambda x, a=a: x != a))
        jobs.append(R.Job(t + 1, a, b, draw(st.integers(1, 60)), draw(st.booleans())))
    return coords, vans, jobs


@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(inst=instances(), shift=st.sampled_from([90.0, 240.0, 480.0]),
       closed=st.sets(st.tuples(st.integers(1, 6), st.integers(1, 6)), max_size=8),
       method=st.sampled_from(["auto", "ortools", "heuristic"]))
def test_property_any_instance_gives_a_feasible_plan(inst, shift, closed, method) -> None:  # type: ignore[no-untyped-def]
    """Feasible on random instances with random closed roads, for every method (this property, with closures,
    is what exposed a relocate-move bug in the fallback during development)."""
    coords, vans, jobs = inst
    legs = euclid_legs(coords, closed=closed)
    rp = R.RoutingParams(shift_min=shift, max_cold_min=120.0, time_limit_s=2.0)
    plan = R.plan_routes(jobs, vans, legs, COST, rp, method=method)
    check_plan(plan, jobs, vans, legs, rp)
    served, cost, _r = R.exhaustive_plan(jobs, vans, legs, COST, rp) if len(jobs) <= 3 else (None, None, None)
    if served is not None:  # never better than the exact optimum; auto is exactly optimal
        n = sum(1 for r in plan.routes for _j, kd in r.visits if kd == "P")
        c = sum(r.ev.cost_inr for r in plan.routes)
        assert n <= served and (n < served or c >= cost - 0.05)
        if method == "auto":
            assert n == served and abs(c - cost) <= 0.05


@settings(max_examples=15, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(inst=instances())
def test_property_bundling_never_costs_more_with_one_depot_and_ample_shift(inst) -> None:  # type: ignore[no-untyped-def]
    """With one depot, metric roads and no binding shift / capacity / cold-box limits, appending a transfer to
    a route costs at most per_km x its dedicated km (triangle inequality), so the plan is never dearer."""
    coords, _vans, jobs = inst
    total = sum(j.qty for j in jobs)
    vans = [R.Van(1, "V1", 1, True, total), R.Van(2, "V2", 1, False, total)]
    legs = euclid_legs(coords)
    rp = R.RoutingParams(shift_min=100_000.0, max_cold_min=100_000.0, time_limit_s=2.0)
    plan = R.plan_routes(jobs, vans, legs, COST, rp)
    check_plan(plan, jobs, vans, legs, rp)
    assert not plan.unassigned
    assert plan.savings["inr"] >= -0.05



def test_unload_before_load_within_a_stop() -> None:
    jobs = [R.Job(1, 2, 3, 60), R.Job(2, 3, 4, 60)]
    van = R.Van(9, "V", 1, False, 100)
    load_first = [(0, "P"), (1, "P"), (0, "D"), (1, "D")]  # at facility 3: picks transfer 2 before unloading 1
    ev_bad = R.simulate(van, load_first, jobs, LEGS, COST, R.RoutingParams())
    assert not ev_bad.ok and ev_bad.reason == "CAPACITY"  # 60 + 60 > 100 on board
    fixed = R.unload_first(load_first, jobs)
    assert fixed == [(0, "P"), (0, "D"), (1, "P"), (1, "D")]
    ev = R.simulate(van, fixed, jobs, LEGS, COST, R.RoutingParams())
    assert ev.ok and ev.max_load == 60 and ev.arrivals[1] == ev.arrivals[2]  # same stop, same time


def test_cold_van_kept_free_on_equal_cost() -> None:
    vans = [R.Van(1, "VAN-CC", 1, True, 100), R.Van(2, "VAN", 1, False, 100)]  # same base, same capacity
    plain = R.plan_routes([R.Job(1, 2, 3, 10)], vans, LEGS, COST, R.RoutingParams())
    assert [r.van.id for r in plain.routes] == [2]
    cold = R.plan_routes([R.Job(1, 2, 3, 10, cold_chain=True)], vans, LEGS, COST, R.RoutingParams())
    assert [r.van.id for r in cold.routes] == [1]
