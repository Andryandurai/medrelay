"""FEFO expiry projection and surplus (shareable stock) rules."""

from __future__ import annotations

import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import select

from app.db.models import ExpiryRisk, Surplus
from app.engines.expiry import cumulative_demand, decide_action, fefo_projection
from app.engines.pipeline import run_pipeline
from app.engines.surplus import p90_over, shareable_split
from app.tests.forecast_risk_expiry import synth


def test_fefo_projection_100_units_30_days_at_2_per_day() -> None:
    cum = cumulative_demand(np.full(60, 2.0))
    (b,) = fefo_projection([{"id": 1, "qty": 100, "days_to_expiry": 30}], cum)
    assert b["expected_consumed_before_expiry"] == 60
    assert b["units_at_risk"] == 40


def test_fefo_projection_consumes_in_expiry_order() -> None:
    cum = cumulative_demand(np.full(60, 2.0))
    batches = [{"id": 2, "qty": 50, "days_to_expiry": 40}, {"id": 1, "qty": 30, "days_to_expiry": 10},
               {"id": 3, "qty": 500, "days_to_expiry": 300}, {"id": 4, "qty": 5, "days_to_expiry": 0}]
    out = {b["id"]: b for b in fefo_projection(batches, cum)}
    assert [b["id"] for b in fefo_projection(batches, cum)] == [4, 1, 2, 3]
    assert out[4]["units_at_risk"] == 5  # already expired
    assert out[1]["expected_consumed_before_expiry"] == 20 and out[1]["units_at_risk"] == 10
    assert out[2]["expected_consumed_before_expiry"] == 50 and out[2]["units_at_risk"] == 0  # 80 - 20 = 60 >= 50
    assert out[3]["units_at_risk"] == 0


@settings(max_examples=150, deadline=None)
@given(
    rate=st.floats(0.0, 50.0),
    batches=st.lists(st.tuples(st.integers(0, 2000), st.integers(-30, 400)), min_size=1, max_size=6),
)
def test_fefo_never_negative_never_above_qty(rate: float, batches: list[tuple[int, int]]) -> None:
    cum = cumulative_demand(np.full(60, rate))
    bl = [{"id": i, "qty": q, "days_to_expiry": t} for i, (q, t) in enumerate(batches)]
    out = fefo_projection(bl, cum)
    total_consumed = 0.0
    for b in out:
        assert 0 <= b["units_at_risk"] <= b["qty"]
        assert -1e-9 <= b["expected_consumed_before_expiry"] <= b["qty"] + 1e-9
        total_consumed += b["expected_consumed_before_expiry"]
    assert total_consumed <= cum[-1] + 1e-6


def test_expiry_action_rules() -> None:
    cum = cumulative_demand(np.full(60, 2.0))
    assert decide_action(0, 10, 10, 15, cum, False) == "WRITE_OFF"
    assert decide_action(10, 5, 30, 15, cum, True) == "WRITE_OFF"  # under minimum shelf days
    assert decide_action(40, 0, 30, 15, cum, False) == "NONE"
    assert decide_action(40, 10, 100, 15, cum, True) == "TRANSFER"
    assert decide_action(40, 10, 60, 15, cum, False) == "USE_FIRST"  # 80 units of demand before expiry >= 60
    assert decide_action(200, 10, 1000, 15, cum, False) == "RETURN"
    assert decide_action(60, 10, 1000, 15, cum, False) == "NONE"


@settings(max_examples=300, deadline=None)
@given(
    on_hand=st.integers(0, 5000),
    near=st.lists(st.integers(0, 2000), max_size=4),
    p90_cover=st.floats(0, 5000),
    safety=st.floats(0, 2000),
    reserved=st.integers(0, 2000),
)
def test_surplus_never_includes_safety_stock(on_hand: int, near: list[int], p90_cover: float, safety: float,
                                             reserved: int) -> None:
    shares, excess = shareable_split(on_hand, list(enumerate(near)), p90_cover, safety, reserved)
    total = sum(u for _, u in shares) + excess
    assert total >= 0 and excess >= 0
    assert all(u > 0 for _, u in shares)
    assert total <= max(0, on_hand - safety - reserved) + 1e-9
    # what the donor keeps always covers its safety stock and reservations
    assert on_hand - total >= min(on_hand, safety + reserved) - 1


def test_surplus_excess_formula() -> None:
    shares, excess = shareable_split(200, [], 50.0, 20.0, 30)
    assert shares == [] and excess == 100
    shares, excess = shareable_split(100, [(7, 40)], 90.0, 10.0, 0)
    assert shares == [(7, 40)] and excess == 0  # near-expiry units offered first, excess none


def test_p90_over_exceeds_mean() -> None:
    p50 = np.full(60, 3.0)
    v = p90_over(p50 - 1.0, p50, p50 + 1.0, 14)
    assert v > 42.0
    assert p90_over(p50, p50, p50, 14) == 42.0


def test_pipeline_expiry_and_surplus(db_session) -> None:  # type: ignore[no-untyped-def]
    rng = np.random.default_rng(5)
    synth.add_state(db_session)
    wh = synth.add_facility(db_session, "WH", "WAREHOUSE")
    fa = synth.add_facility(db_session, "FA", "DISTRICT_HOSPITAL", label="A")
    fb = synth.add_facility(db_session, "FB", "CHC", label="B", lat=11.05)
    mx = synth.add_medicine(db_session, "MX", label="X")
    synth.add_history(db_session, fa.id, mx.id, rng.poisson(8.0, 365))
    synth.add_history(db_session, fb.id, mx.id, rng.poisson(2.0, 365))
    synth.add_batch(db_session, fa.id, mx.id, 5, 200)
    near = synth.add_batch(db_session, fb.id, mx.id, 100, 30)  # ~60 used at 2/day -> ~40 at risk
    synth.add_batch(db_session, fb.id, mx.id, 400, 300)
    synth.add_batch(db_session, wh.id, mx.id, 2000, 400)
    db_session.commit()
    run = run_pipeline(db_session, only=["validate", "forecast", "risk", "expiry", "surplus"])
    assert run.status == "OK", run.steps
    er = db_session.scalars(select(ExpiryRisk).where(ExpiryRisk.run_id == run.id, ExpiryRisk.batch_id == near.id)).one()
    assert 25 <= er.units_at_risk <= 55
    assert er.action == "TRANSFER"  # facility A needs it before expiry
    assert er.value_at_risk_inr == er.units_at_risk * mx.unit_cost_inr
    sp = list(db_session.scalars(select(Surplus).where(Surplus.run_id == run.id)))
    assert all(s.facility_id != wh.id for s in sp)  # warehouse excluded (D5)
    ne = [s for s in sp if s.reason == "NEAR_EXPIRY"]
    assert ne and ne[0].batch_id == near.id and ne[0].facility_id == fb.id
    assert not [s for s in sp if s.facility_id == fa.id]  # A is short: nothing shareable
