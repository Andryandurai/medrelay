"""Alternatives considered: each binding reason on constructed inputs, consistency with the optimiser's
feasible pairs, forced re-solve pricing, the pipeline rows and the API (incl. pharmacist redaction)."""

from __future__ import annotations

from datetime import timedelta

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import select

from app.db.models import (
    Batch,
    Facility,
    ForecastMetric,
    IncomingShipment,
    ProposalAlternative,
    Route,
    StockLedger,
    StockoutRisk,
    Surplus,
    TransferProposal,
)
from app.engines import redistribute as rd
from app.engines.params import EngineParams
from app.tests.conftest import login
from app.tests.redistribution_procurement import scenario

P = EngineParams()
MED = rd.MedInfo(id=1, ved_class="V", pack_size=10, min_remaining_shelf_days=15)
COLD = rd.MedInfo(id=2, ved_class="V", cold_chain=True, pack_size=10, min_remaining_shelf_days=15)
RECV = rd.ReceiverInfo(facility_id=9, need=30, daily_p50=2.0, has_cold_chain=True, fridge_online=True)
ROUTE = rd.RouteInfo(distance_km=20.0, travel_minutes=40.0, cold_chain_ok=True, cost_per_trip_inr=200.0)
BATCH = rd.DonorBatch(batch_id=1, facility_id=5, shareable=40, days_to_expiry=200)


def why(**kw):  # type: ignore[no-untyped-def]
    args = {
        "level": None,
        "evacuating": False,
        "on_hand": 100,
        "committed_out": 0,
        "safety_stock_units": 10.0,
        "batches": [BATCH],
    }
    med, recv, route = kw.pop("med", MED), kw.pop("recv", RECV), kw.pop("route", ROUTE)
    args.update(kw)
    return rd.binding_reason(med, recv, route, P, **args)


def key(**kw):  # type: ignore[no-untyped-def]
    out = why(**kw)
    return None if out is None else out[0]


# ---------------------------------------------------------------- pure: every reason


def test_feasible_candidate_has_no_binding_reason() -> None:
    assert key() is None


def test_each_reason_key() -> None:
    assert key(level="HIGH") == "OWN_RISK"
    assert key(level="CRITICAL") == "OWN_RISK"
    assert key(level="MEDIUM") is None
    assert key(on_hand=10, safety_stock_units=12.0) == "SAFETY_STOCK"
    assert key(committed_out=95) == "SAFETY_STOCK"
    assert key(batches=[]) == "NO_SURPLUS"
    assert key(route=None) == "ROUTE_CLOSED"
    assert key(route=rd.RouteInfo(20.0, 40.0, True, 200.0, available=False)) == "ROUTE_CLOSED"
    assert key(route=rd.RouteInfo(61.0, 120.0, True, 200.0)) == "DISTANCE"
    assert key(med=COLD) is None
    assert key(med=COLD, route=rd.RouteInfo(20.0, 40.0, False, 200.0)) == "COLD_CHAIN"
    assert key(med=COLD, route=rd.RouteInfo(55.0, 300.0, True, 200.0)) == "COLD_CHAIN"
    assert key(med=COLD, recv=rd.ReceiverInfo(9, 30, 2.0, has_cold_chain=False)) == "COLD_CHAIN"
    assert key(med=COLD, recv=rd.ReceiverInfo(9, 30, 2.0, has_cold_chain=True, fridge_online=False)) == "COLD_CHAIN"
    assert key(batches=[rd.DonorBatch(1, 5, 40, days_to_expiry=10)]) == "SHELF_LIFE"
    # 20 days: 19 left on arrival (>= 15) but only (20 - 1 - 15) x 2/day = 8 usable units < 1 pack (10)
    assert key(batches=[rd.DonorBatch(1, 5, 40, days_to_expiry=20)]) == "USABLE_BEFORE_EXPIRY"


def test_reason_details_carry_the_numbers() -> None:
    k, text, d = why(on_hand=10, safety_stock_units=12.0)
    assert k == "SAFETY_STOCK" and d["safety_stock"] == 12.0 and d["on_hand"] == 10 and "12.0" in text
    k, text, d = why(route=rd.RouteInfo(72.4, 140.0, True, 200.0))
    assert k == "DISTANCE" and d == {"distance_km": 72.4, "max_transfer_km": P.max_transfer_km} and "72.4" in text
    k, _t, d = why(batches=[rd.DonorBatch(7, 5, 40, days_to_expiry=10)])
    assert k == "SHELF_LIFE" and d["remaining_on_arrival"] == 9 and d["min_remaining_shelf_days"] == 15
    k, _t, d = why(batches=[rd.DonorBatch(8, 5, 40, days_to_expiry=20)])
    assert k == "USABLE_BEFORE_EXPIRY" and d["max_usable_units"] == 8 and d["min_qty"] == 10 and d["batch_id"] == 8
    k, text, d = why(med=COLD, route=rd.RouteInfo(55.0, 300.0, True, 200.0))
    assert k == "COLD_CHAIN" and d["travel_hours"] == 5.0 and "5.0 h" in text


def test_precedence_facility_then_route_then_batch() -> None:
    closed = rd.RouteInfo(80.0, 40.0, False, 200.0, available=False)
    short = [rd.DonorBatch(1, 5, 40, days_to_expiry=10)]
    assert key(level="HIGH", on_hand=5, batches=[], route=closed) == "OWN_RISK"
    assert key(on_hand=5, safety_stock_units=9.0, batches=[], route=closed) == "SAFETY_STOCK"
    assert key(batches=[], route=closed) == "NO_SURPLUS"
    assert key(route=closed, batches=short) == "ROUTE_CLOSED"
    assert key(route=rd.RouteInfo(80.0, 40.0, True, 200.0), batches=short) == "DISTANCE"
    assert key(evacuating=True, level="CRITICAL") is None  # failed fridge: at-risk stock must still leave


@settings(max_examples=150, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    on_hand=st.integers(0, 200),
    committed=st.integers(0, 60),
    ss=st.floats(0, 80),
    shares=st.lists(st.tuples(st.integers(0, 60), st.integers(1, 120)), min_size=0, max_size=3),
    need=st.integers(1, 80),
    daily=st.floats(0.05, 6.0),
    km=st.floats(1, 90),
    minutes=st.floats(5, 2000),
    available=st.booleans(),
    cc_ok=st.booleans(),
    cold=st.booleans(),
    fridge=st.booleans(),
)
def test_binding_reason_is_none_exactly_when_the_optimiser_has_a_feasible_pair(
    on_hand, committed, ss, shares, need, daily, km, minutes, available, cc_ok, cold, fridge
) -> None:  # type: ignore[no-untyped-def]
    med = COLD if cold else MED
    batches = [rd.DonorBatch(i + 1, 5, s, d) for i, (s, d) in enumerate(shares)]
    recv = rd.ReceiverInfo(9, need, daily, has_cold_chain=fridge, fridge_online=True)
    route = rd.RouteInfo(km, minutes, cc_ok, 100.0, available=available)
    donor = rd.DonorInfo(5, on_hand, ss, committed)
    live = [b for b in batches if b.shareable > 0 and b.days_to_expiry > 0]
    pairs = rd._pairs(med, live, {5: donor}, [recv], {(5, 9): route}, P) if donor.capacity > 0 else {}
    out = rd.binding_reason(
        med,
        recv,
        route,
        P,
        level=None,
        evacuating=False,
        on_hand=on_hand,
        committed_out=committed,
        safety_stock_units=ss,
        batches=batches,
    )
    assert (out is None) == bool(pairs), (out, pairs)
    if out is not None:
        assert out[0] in rd.ALT_REASON_KEYS and out[0] != "HIGHER_COST"


def test_forced_trip_never_improves_the_objective() -> None:
    """Pricing an alternative = optimum of a restricted model, so its objective can only be >= the optimum."""
    med = rd.MedInfo(id=3, ved_class="E", pack_size=10, min_remaining_shelf_days=15)
    batches = [rd.DonorBatch(11, 1, 50, 200), rd.DonorBatch(12, 2, 50, 200)]
    donors = [rd.DonorInfo(1, 120, 10.0), rd.DonorInfo(2, 120, 10.0)]
    recvs = [rd.ReceiverInfo(9, 30, 2.0, True, True)]
    routes = {(1, 9): rd.RouteInfo(10.0, 30.0, True, 100.0), (2, 9): rd.RouteInfo(30.0, 60.0, True, 400.0)}
    base = rd.solve_medicine(med, batches, donors, recvs, routes, P, seed=7)
    forced = rd.solve_medicine(med, batches, donors, recvs, routes, P, seed=7, force_trip=(2, 9))
    assert base.solver == forced.solver == "CP-SAT" and base.status == forced.status == "OPTIMAL"
    assert {a.donor_id for a in base.allocations} == {1}
    assert 2 in {a.donor_id for a in forced.allocations}
    assert forced.objective is not None and base.objective is not None and forced.objective >= base.objective
    # stats are recorded on both
    for r in (base, forced):
        assert r.stats["variables"] > 0 and r.stats["constraints"] > 0 and r.stats["gap_pct"] == 0.0
    # an infeasible forced trip is reported, not crashed
    bad = rd.solve_medicine(med, batches, donors, recvs, routes, P, force_trip=(3, 9))
    assert bad.solver == "NONE" and bad.status == "FORCE_INFEASIBLE"


# ---------------------------------------------------------------- pipeline + API on a constructed world

# key -> (lat, lon, qty, days to expiry, surplus units, km to A, travel minutes, trip cost, route open)
EXTRA = {
    "D1": (11.12, 78.05, 30, 200, 10, 12.0, 30.0, 150.0, True),  # safety stock above on-hand -> SAFETY_STOCK
    "D2": (11.14, 78.05, 100, 200, 40, 14.0, 30.0, 150.0, True),  # itself at HIGH risk -> OWN_RISK
    "D3": (11.16, 78.05, 100, 200, 40, 16.0, 35.0, 150.0, False),  # road D3 -> A closed -> ROUTE_CLOSED
    "D4": (11.18, 78.05, 100, 200, 40, 80.0, 150.0, 900.0, True),  # 80 km > 60 -> DISTANCE
    "D5": (11.20, 78.05, 60, 10, 40, 18.0, 40.0, 150.0, True),  # 9 days left on arrival -> SHELF_LIFE
    "D6": (11.22, 78.05, 60, 20, 40, 20.0, 40.0, 150.0, True),  # 5 usable units < 1 pack -> USABLE_BEFORE_EXPIRY
    "D7": (11.08, 78.08, 80, 200, 50, 8.0, 20.0, 100.0, True),  # cheapest -> chosen
    "D8": (11.24, 78.05, 80, 200, 50, 30.0, 60.0, 400.0, True),  # feasible but dearer -> HIGHER_COST
}
EXPECTED = {
    "C": "NO_SURPLUS",
    "D1": "SAFETY_STOCK",
    "D2": "OWN_RISK",
    "D3": "ROUTE_CLOSED",
    "D4": "DISTANCE",
    "D5": "SHELF_LIFE",
    "D6": "USABLE_BEFORE_EXPIRY",
    "D8": "HIGHER_COST",
}


def build_world(session):  # type: ignore[no-untyped-def]
    sc = scenario.build(session, with_users=True)
    a, x = sc.fac["A"], sc.med["X"]
    for k, (lat, lon, qty, dte, units, km, mins, cost, open_) in EXTRA.items():
        f = Facility(
            code=f"T-{k}",
            name=f"Fictional Test Centre {k}",
            type="PHC",
            scenario_label=None,
            block="Fictional Block",
            lat=lat,
            lon=lon,
            has_cold_chain=True,
            fridge_online=True,
            last_data_update=scenario.SIM,
        )
        session.add(f)
        session.flush()
        sc.fac[k] = f
        b = Batch(
            medicine_id=x.id,
            facility_id=f.id,
            lot_no=f"LOT-X{k}",
            qty_on_hand=qty,
            expiry_date=scenario.SIM + timedelta(days=dte),
            received_on=scenario.SIM - timedelta(days=30),
        )
        session.add(b)
        session.flush()
        session.add(
            StockLedger(
                sim_date=scenario.SIM - timedelta(days=30),
                facility_id=f.id,
                medicine_id=x.id,
                batch_id=b.id,
                txn_type="RECEIPT",
                qty=qty,
                ref_type="SIM",
            )
        )
        session.add(
            Surplus(
                run_id=scenario.RUN,
                facility_id=f.id,
                medicine_id=x.id,
                batch_id=b.id,
                shareable_units=units,
                reason="NEAR_EXPIRY" if dte < 60 else "EXCESS",
            )
        )
        session.add(
            Route(
                from_facility_id=f.id,
                to_facility_id=a.id,
                distance_km=km,
                base_travel_minutes=mins,
                travel_minutes=mins,
                cold_chain_ok=True,
                cost_per_trip_inr=cost,
                available=open_,
            )
        )
        session.add(
            Route(
                from_facility_id=a.id,
                to_facility_id=f.id,
                distance_km=km,
                base_travel_minutes=mins,
                travel_minutes=mins,
                cold_chain_ok=True,
                cost_per_trip_inr=cost,
                available=True,
            )
        )
    d1, d2 = sc.fac["D1"], sc.fac["D2"]
    # D1: large demand spread -> safety stock 1.65 x 10 x sqrt(7) = 43.7 > 30 on hand; a pending delivery
    # covers its own need, so it is not a receiver either
    session.add(
        ForecastMetric(
            run_id=scenario.RUN,
            facility_id=d1.id,
            medicine_id=x.id,
            demand_class="SMOOTH",
            adi=1.0,
            cv2=0.1,
            model="TEST",
            mean_daily=1.0,
            sd_daily=10.0,
        )
    )
    session.add(
        IncomingShipment(
            facility_id=d1.id,
            medicine_id=x.id,
            qty=300,
            source="REPLENISHMENT",
            expected_date=scenario.SIM + timedelta(days=3),
            status="PENDING",
        )
    )
    session.add(
        StockoutRisk(
            run_id=scenario.RUN,
            facility_id=d2.id,
            medicine_id=x.id,
            on_hand=100,
            incoming_qty=0,
            daily_p50=1.0,
            days_of_cover=100.0,
            lead_time_days=7.0,
            p_stockout_7d=0.6,
            p_stockout_14d=0.7,
            p_stockout_30d=0.8,
            level="HIGH",
            sort_score=1.0,
        )
    )
    session.commit()
    return sc


def _alts_for_receiver_a(session, sc):  # type: ignore[no-untyped-def]
    inv = {f.id: k for k, f in sc.fac.items()}
    props = list(
        session.scalars(
            select(TransferProposal).where(
                TransferProposal.medicine_id == sc.med["X"].id, TransferProposal.to_facility_id == sc.fac["A"].id
            )
        )
    )
    assert props, "expected proposals to A for X"
    rows = list(session.scalars(select(ProposalAlternative).where(ProposalAlternative.proposal_id == props[0].id)))
    return props, {inv[r.facility_id]: r for r in rows}, inv


def test_pipeline_writes_the_binding_reason_for_each_candidate(db_session, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    sc = build_world(db_session)
    monkeypatch.setattr(rd, "MAX_ALTERNATIVES", 20)
    summary = rd.run_step(sc.ctx(db_session))
    props, alts, inv = _alts_for_receiver_a(db_session, sc)
    chosen = {inv[p.from_facility_id] for p in props}
    assert "D7" in chosen and not chosen & set(EXPECTED)
    got = {k: alts[k].reason_key for k in EXPECTED}
    assert got == EXPECTED
    assert not chosen & set(alts)  # a chosen donor is never listed as an alternative
    # numbers behind the reasons
    assert alts["D1"].details["safety_stock"] > alts["D1"].details["on_hand"] == 30
    assert alts["D2"].details["level"] == "HIGH"
    assert alts["D3"].details["route_available"] is False
    assert alts["D4"].details["distance_km"] == 80.0 > alts["D4"].details["max_transfer_km"]
    assert alts["D5"].details["remaining_on_arrival"] < alts["D5"].details["min_remaining_shelf_days"]
    assert alts["D6"].details["max_usable_units"] < alts["D6"].details["min_qty"]
    d8 = alts["D8"].details
    assert d8["delta_objective"] > 0 and d8["objective_if_forced"] > d8["objective_chosen"]
    assert "re-solve" in d8["method"] and d8["delta_trip_cost_inr"] == 300.0
    assert alts["D8"].available_units == 50 and alts["D1"].available_units == 0
    assert summary["alternatives"]["rows"] >= len(EXPECTED) and summary["alternatives"]["resolves"] >= 1
    # rows of every proposal are distance-ordered candidates of that proposal's receiver
    for p in db_session.scalars(select(TransferProposal)):
        rows = list(db_session.scalars(select(ProposalAlternative).where(ProposalAlternative.proposal_id == p.id)))
        assert all(r.facility_id not in (p.from_facility_id, p.to_facility_id) for r in rows)
        assert all(r.reason_key in rd.ALT_REASON_KEYS for r in rows)


def test_default_keeps_the_five_nearest(db_session) -> None:  # type: ignore[no-untyped-def]
    sc = build_world(db_session)
    rd.run_step(sc.ctx(db_session))
    for p in db_session.scalars(select(TransferProposal)):
        rows = list(
            db_session.scalars(
                select(ProposalAlternative)
                .where(ProposalAlternative.proposal_id == p.id)
                .order_by(ProposalAlternative.id)
            )
        )
        assert len(rows) <= rd.MAX_ALTERNATIVES
        kms = [r.distance_km for r in rows]
        assert kms == sorted(kms)
    _props, alts, _inv = _alts_for_receiver_a(db_session, sc)
    assert set(alts) == {"D1", "D2", "D3", "D5", "D6"}  # the five nearest of the eight candidates


def test_api_alternatives_and_pharmacist_redaction(db_session, client) -> None:  # type: ignore[no-untyped-def]
    sc = build_world(db_session)
    rd.run_step(sc.ctx(db_session))
    db_session.commit()
    props, _alts, inv = _alts_for_receiver_a(db_session, sc)
    p = props[0]
    admin = login(client, "admin@medrelay.demo")
    one = client.get(f"/api/v1/proposals/{p.id}", headers=admin)
    assert one.status_code == 200
    body = one.json()
    assert "constraint_checks" in body and len(body["alternatives"]) >= 1
    lst = client.get(f"/api/v1/proposals/{p.id}/alternatives", headers=admin).json()
    assert lst == body["alternatives"]
    for a in lst:
        assert set(a) >= {"facility", "available_units", "distance_km", "reason_key", "reason", "details"}
        assert a["facility"]["lat"] is not None and a["reason_key"] in rd.ALT_REASON_KEYS
    assert any(a["details"] for a in lst)
    # pharmacist of the receiver sees the proposal but only aggregated facts about other facilities
    ph_a = login(client, "pharmacist.a@medrelay.demo")
    red = client.get(f"/api/v1/proposals/{p.id}/alternatives", headers=ph_a)
    assert red.status_code == 200
    assert [a["reason_key"] for a in red.json()] == [a["reason_key"] for a in lst]
    assert all(a["details"] == {} and a["batch_id"] is None for a in red.json())
    # a pharmacist of an unrelated facility cannot see it at all
    other = next(
        q
        for q in db_session.scalars(select(TransferProposal))
        if sc.fac["B"].id not in (q.from_facility_id, q.to_facility_id)
    )
    ph_b = login(client, "pharmacist.b@medrelay.demo")
    assert client.get(f"/api/v1/proposals/{other.id}/alternatives", headers=ph_b).status_code == 404
    assert client.get(f"/api/v1/proposals/{other.id}/alternatives").status_code == 401
    assert inv  # silence unused
