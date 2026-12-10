"""Pure optimiser rules for cold-chain evacuation (no DB): reason COLD_CHAIN batches must leave."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.engines.params import EngineParams
from app.engines.redistribute import (
    EVACUATION_REASON,
    DonorBatch,
    DonorInfo,
    MedInfo,
    ReceiverInfo,
    RouteInfo,
    derive_donor_batches,
    evacuation_weight,
    proposal_score,
    solve_medicine,
    ved_weight,
)

P = EngineParams()
INS = MedInfo(id=1, ved_class="V", cold_chain=True, pack_size=1, min_remaining_shelf_days=15, unit_cost_inr=150.0)
COLD = RouteInfo(distance_km=20.0, travel_minutes=40.0, cold_chain_ok=True, cost_per_trip_inr=300.0)


def _batch(reason: str, qty: int = 8) -> DonorBatch:
    return DonorBatch(
        batch_id=10,
        facility_id=1,
        shareable=qty,
        days_to_expiry=300,
        units_at_risk=qty if reason == EVACUATION_REASON else 0,
        reason=reason,
    )


def _recv(fid: int, need: int, *, cold: bool = True, online: bool = True) -> ReceiverInfo:
    return ReceiverInfo(fid, need, daily_p50=2.0, has_cold_chain=cold, fridge_online=online, level="LOW")


ROUTES = {(1, 2): COLD, (1, 3): COLD, (1, 4): COLD}


@pytest.mark.parametrize("method", ["auto", "greedy"])
def test_evacuated_stock_goes_to_working_fridges_even_without_need(method: str) -> None:
    receivers = [_recv(2, 0), _recv(3, 0, online=False), _recv(4, 0, cold=False)]
    res = solve_medicine(INS, [_batch(EVACUATION_REASON)], [DonorInfo(1, 8, 0.0)], receivers, ROUTES, P, method=method)
    assert res.allocations
    assert {a.receiver_id for a in res.allocations} == {2}  # never to an offline / missing fridge
    assert sum(a.qty for a in res.allocations) <= receivers[0].need + receivers[0].buffer  # not flooded


@pytest.mark.parametrize("method", ["auto", "greedy"])
def test_ordinary_surplus_never_goes_to_a_receiver_without_need(method: str) -> None:
    res = solve_medicine(INS, [_batch("EXCESS")], [DonorInfo(1, 8, 0.0)], [_recv(2, 0)], ROUTES, P, method=method)
    assert res.allocations == []


def test_evacuation_outweighs_need_and_waste() -> None:
    w = evacuation_weight(INS, P)
    assert w > P.opt_alpha * ved_weight("V") and w > P.opt_beta
    plain = proposal_score(INS, covered=0, waste_units=4, trip_cost=300.0, params=P)
    evac = proposal_score(INS, covered=0, waste_units=4, trip_cost=300.0, params=P, evacuated_units=4)
    assert evac > plain and evac > 0  # the trip is worth it only because the stock must leave


def test_derive_donor_batches_marks_cold_chain_rows_fully_at_risk() -> None:
    today = date(2026, 12, 9)
    b = SimpleNamespace(id=7, facility_id=1, qty_on_hand=12, expiry_date=today + timedelta(days=200))
    rows = [
        SimpleNamespace(batch_id=7, shareable_units=12, reason=EVACUATION_REASON),
        SimpleNamespace(batch_id=7, shareable_units=3, reason="NEAR_EXPIRY"),
    ]
    (db,) = derive_donor_batches(rows, [b], today, {}, {7: 2})  # type: ignore[arg-type]
    assert db.reason == EVACUATION_REASON and db.evacuate
    assert db.shareable == 12 and db.units_at_risk == 12
