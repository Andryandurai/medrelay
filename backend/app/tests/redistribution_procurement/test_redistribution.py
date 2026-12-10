"""Redistribution optimiser: Scenario 0 outcome, constraint properties, greedy fallback."""

from __future__ import annotations

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import select

from app.db.models import AuditLog, TransferProposal
from app.engines import redistribute as rd
from app.engines.params import EngineParams
from app.tests.redistribution_procurement import scenario


def _by_pair(session, sc):  # type: ignore[no-untyped-def]
    out = {}
    inv_f = {f.id: k for k, f in sc.fac.items()}
    inv_m = {m.id: k for k, m in sc.med.items()}
    for p in session.scalars(select(TransferProposal).where(TransferProposal.status == "PROPOSED")):
        out.setdefault((inv_m[p.medicine_id], inv_f[p.from_facility_id], inv_f[p.to_facility_id]), []).append(p)
    return out


def test_scenario0_proposals(db_session) -> None:  # type: ignore[no-untyped-def]
    sc = scenario.build(db_session, with_users=False)
    summary = rd.run_step(sc.ctx(db_session))
    assert summary["proposals"] >= 3
    assert summary["solvers"].get("CP-SAT", 0) >= 1
    base = summary["greedy_baseline"]
    assert base["medicines"] >= 3 and base["cpsat_unmet_units"] <= base["greedy_unmet_units"]
    pairs = _by_pair(db_session, sc)
    # B -> A for X, using B's near-expiry batch
    bx = pairs[("X", "B", "A")]
    assert all(p.batch_id == sc.batch[("B", "X")].id for p in bx)
    assert sum(p.qty for p in bx) > 0
    # A -> B for Y, C -> B for Z (C's near-expiry Z)
    assert sum(p.qty for p in pairs[("Y", "A", "B")]) > 0
    cz = pairs[("Z", "C", "B")]
    assert sum(p.qty for p in cz) > 0 and cz[0].batch_id == sc.batch[("C", "Z")].id
    # never the reverse direction for a critical receiver, never the warehouse
    assert ("X", "A", "B") not in pairs and ("Y", "B", "A") not in pairs
    wid = sc.fac["W"].id
    for p in db_session.scalars(select(TransferProposal)):
        assert wid not in (p.from_facility_id, p.to_facility_id)
        keys = [c["key"] for c in p.constraint_checks]
        assert keys == list(rd.CHECK_KEYS)
        assert rd.all_passed(p.constraint_checks), p.constraint_checks
        assert p.solver == "CP-SAT" and p.source == "ENGINE" and p.run_id == scenario.RUN
        assert p.value_inr > 0 and p.distance_km > 0 and p.travel_minutes > 0
        donor = next(c for c in p.constraint_checks if c["key"] == "donor_safety_stock")
        assert donor["values"]["on_hand_after"] >= donor["values"]["safety_stock"]
    # usable before expiry: A uses 1.25/day; B's X batch has 30 days, 1 day transit, 15 days minimum shelf
    assert sum(p.qty for p in bx) <= int(1.25 * (30 - 1 - 15))
    # waste avoided is reported for the near-expiry donor batch
    assert sum(p.waste_avoided_inr for p in bx) > 0


def test_rerun_supersedes_previous_engine_proposals(db_session) -> None:  # type: ignore[no-untyped-def]
    sc = scenario.build(db_session, with_users=False)
    rd.run_step(sc.ctx(db_session))
    first = {p.id for p in db_session.scalars(select(TransferProposal))}
    ctx2 = sc.ctx(db_session, run_id="R20261209-test02")
    # the second run reads its own engine outputs: copy them under the new run id
    from app.db.models import ExpiryRisk, Forecast, ForecastMetric, StockoutRisk, Surplus

    for model in (Forecast, ForecastMetric, StockoutRisk, ExpiryRisk, Surplus):
        for row in list(db_session.scalars(select(model).where(model.run_id == scenario.RUN))):
            data = {c.name: getattr(row, c.name) for c in model.__table__.columns if c.name != "id"}
            data["run_id"] = ctx2.run_id
            db_session.add(model(**data))
    db_session.flush()
    s2 = rd.run_step(ctx2)
    assert s2["superseded"] == len(first)
    for p in db_session.scalars(select(TransferProposal).where(TransferProposal.id.in_(first))):
        assert p.status == "SUPERSEDED"
    assert db_session.scalars(select(AuditLog).where(AuditLog.action == "proposal.supersede")).first() is not None


def test_greedy_fallback_when_cpsat_fails(db_session, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    sc = scenario.build(db_session, with_users=False)

    def boom(*_a, **_k):  # type: ignore[no-untyped-def]
        raise RuntimeError("solver unavailable")

    monkeypatch.setattr(rd, "_solve_cpsat", boom)
    summary = rd.run_step(sc.ctx(db_session))
    assert summary["solvers"].get("GREEDY", 0) >= 1
    rows = list(db_session.scalars(select(TransferProposal)))
    assert rows and all(p.solver == "GREEDY" for p in rows)
    assert all(rd.all_passed(p.constraint_checks) for p in rows)
    pairs = _by_pair(db_session, sc)
    assert ("X", "B", "A") in pairs and ("Y", "A", "B") in pairs and ("Z", "C", "B") in pairs


# ---------------------------------------------------------------- property tests on the pure solver

PARAMS = EngineParams(opt_time_limit_s=2.0)


@st.composite
def instances(draw):  # type: ignore[no-untyped-def]
    cold = draw(st.booleans())
    med = rd.MedInfo(
        id=1,
        ved_class=draw(st.sampled_from("VED")),
        cold_chain=cold,
        pack_size=draw(st.sampled_from([1, 10, 20])),
        min_remaining_shelf_days=15,
        unit_cost_inr=3.0,
    )
    n_fac = draw(st.integers(2, 4))
    fids = list(range(1, n_fac + 1))
    donor_ids = draw(st.lists(st.sampled_from(fids), min_size=1, max_size=n_fac - 1, unique=True))
    donors, batches = [], []
    bid = 100
    for fid in donor_ids:
        on_hand = draw(st.integers(0, 300))
        ss = draw(st.floats(0, 60))
        donors.append(rd.DonorInfo(fid, on_hand, ss, draw(st.integers(0, 20))))
        for _ in range(draw(st.integers(1, 2))):
            bid += 1
            batches.append(
                rd.DonorBatch(bid, fid, draw(st.integers(0, 200)), draw(st.integers(1, 120)), draw(st.integers(0, 80)))
            )
    receivers = []
    for fid in fids:
        if fid in donor_ids:
            continue
        receivers.append(
            rd.ReceiverInfo(
                fid,
                draw(st.integers(0, 150)),
                draw(st.floats(0.0, 8.0)),
                draw(st.booleans()),
                draw(st.booleans()),
                draw(st.sampled_from(["CRITICAL", "HIGH", "MEDIUM", "LOW"])),
            )
        )
    routes = {}
    for a in fids:
        for b in fids:
            if a != b:
                routes[(a, b)] = rd.RouteInfo(
                    distance_km=draw(st.floats(1, 120)),
                    travel_minutes=draw(st.floats(10, 3000)),
                    cold_chain_ok=draw(st.booleans()),
                    cost_per_trip_inr=draw(st.floats(0, 800)),
                    available=draw(st.booleans()),
                )
    return med, batches, donors, receivers, routes


def _assert_valid(med, batches, donors, receivers, routes, res) -> None:  # type: ignore[no-untyped-def]
    bmap = {b.batch_id: b for b in batches}
    dmap = {d.facility_id: d for d in donors}
    rmap = {r.facility_id: r for r in receivers}
    per_batch: dict[int, int] = {}
    per_donor: dict[int, int] = {}
    per_recv: dict[int, int] = {}
    for a in res.allocations:
        b, r = bmap[a.batch_id], rmap[a.receiver_id]
        route = routes[(a.donor_id, a.receiver_id)]
        assert a.qty > 0 and a.donor_id == b.facility_id
        per_batch[a.batch_id] = per_batch.get(a.batch_id, 0) + a.qty
        per_donor[a.donor_id] = per_donor.get(a.donor_id, 0) + a.qty
        per_recv[a.receiver_id] = per_recv.get(a.receiver_id, 0) + a.qty
        # nothing that would expire before use (incl. minimum remaining shelf life on arrival)
        assert a.qty <= rd.usable_units(r.daily_p50, b.days_to_expiry, route.transit_days, med.min_remaining_shelf_days)
        assert b.days_to_expiry - route.transit_days >= med.min_remaining_shelf_days
        # cold chain only on cold-chain routes into working fridges, within the time limit
        if med.cold_chain:
            assert route.cold_chain_ok and route.travel_hours <= PARAMS.max_cold_chain_hours
            assert r.has_cold_chain and r.fridge_online
        assert route.available and route.distance_km <= PARAMS.max_transfer_km
        # minimum quantity: one pack unless the whole need / shareable amount is smaller
        avail = min(b.shareable, dmap[a.donor_id].capacity)
        assert a.qty >= rd.min_quantity(med, PARAMS, r.need, avail)
        # every check of the checklist passes for the allocation
        checks = rd.build_checks(
            med=med,
            qty=a.qty,
            donor=dmap[a.donor_id],
            batch_qty=None,
            days_to_expiry=b.days_to_expiry,
            receiver=r,
            route=route,
            params=PARAMS,
            available=avail,
        )
        failed = [c["key"] for c in checks if not c["passed"] and c["key"] != "donor_safety_stock"]
        assert not failed, failed
    for bid_, q in per_batch.items():
        assert q <= bmap[bid_].shareable
    for fid, q in per_donor.items():
        d = dmap[fid]
        # no donor below its safety stock
        assert d.on_hand - d.committed_out - q >= d.safety_stock - 1e-6
    for fid, q in per_recv.items():
        assert q <= rmap[fid].need + rmap[fid].buffer  # receiver not flooded


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(instances())
def test_redistribution_constraints_cpsat(inst) -> None:  # type: ignore[no-untyped-def]
    med, batches, donors, receivers, routes = inst
    res = rd.solve_medicine(med, batches, donors, receivers, routes, PARAMS, method="auto", seed=7)
    assert res.solver in ("CP-SAT", "GREEDY", "NONE")
    _assert_valid(med, batches, donors, receivers, routes, res)


@settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(instances())
def test_redistribution_constraints_greedy(inst) -> None:  # type: ignore[no-untyped-def]
    med, batches, donors, receivers, routes = inst
    res = rd.solve_medicine(med, batches, donors, receivers, routes, PARAMS, method="greedy")
    assert res.solver in ("GREEDY", "NONE")
    _assert_valid(med, batches, donors, receivers, routes, res)


def test_cpsat_not_worse_than_greedy_on_shortfall() -> None:
    med = rd.MedInfo(id=1, ved_class="V", pack_size=10)
    donors = [rd.DonorInfo(1, 200, 10.0), rd.DonorInfo(2, 100, 10.0)]
    batches = [rd.DonorBatch(11, 1, 60, 90, 0), rd.DonorBatch(21, 2, 50, 40, 30)]
    receivers = [rd.ReceiverInfo(3, 70, 3.0, level="CRITICAL"), rd.ReceiverInfo(4, 30, 2.0, level="HIGH")]
    routes = {(a, b): rd.RouteInfo(20.0 + a + b, 60.0, True, 100.0) for a in (1, 2) for b in (3, 4)}
    cp = rd.solve_medicine(med, batches, donors, receivers, routes, PARAMS, method="cpsat")
    gr = rd.solve_medicine(med, batches, donors, receivers, routes, PARAMS, method="greedy")
    assert cp.solver == "CP-SAT"
    assert sum(cp.unmet.values()) <= sum(gr.unmet.values())
    _assert_valid(med, batches, donors, receivers, routes, cp)
    ev_c = rd.evaluate(med, cp, batches, receivers, routes, PARAMS)
    ev_g = rd.evaluate(med, gr, batches, receivers, routes, PARAMS)
    assert ev_c["objective"] <= ev_g["objective"] * 1.001 + 1.0


def test_cold_chain_medicine_needs_cold_route_and_fridge() -> None:
    med = rd.MedInfo(id=1, ved_class="V", cold_chain=True, pack_size=1)
    donors = [rd.DonorInfo(1, 100, 5.0)]
    batches = [rd.DonorBatch(11, 1, 50, 100, 0)]
    warm = {(1, 2): rd.RouteInfo(10.0, 30.0, cold_chain_ok=False)}
    cold = {(1, 2): rd.RouteInfo(10.0, 30.0, cold_chain_ok=True)}
    fridge = [rd.ReceiverInfo(2, 20, 2.0, has_cold_chain=True, fridge_online=True)]
    offline = [rd.ReceiverInfo(2, 20, 2.0, has_cold_chain=True, fridge_online=False)]
    assert rd.solve_medicine(med, batches, donors, fridge, warm, PARAMS).allocations == []
    assert rd.solve_medicine(med, batches, donors, offline, cold, PARAMS).allocations == []
    assert sum(a.qty for a in rd.solve_medicine(med, batches, donors, fridge, cold, PARAMS).allocations) == 20
