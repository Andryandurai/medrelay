"""Forecast, risk and expiry edge cases: degenerate series, approved reservations, settings guards."""

from __future__ import annotations

import math
from datetime import timedelta

import numpy as np
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import select

from app.db.models import AppSetting, Forecast, ForecastMetric, StockoutRisk, Surplus, TransferProposal
from app.engines.common import rng_for
from app.engines.forecast import fit_and_forecast
from app.engines.pipeline import run_pipeline
from app.engines.risk import assess
from app.tests.forecast_risk_expiry import synth

ENGINES_I = ["validate", "forecast", "risk", "expiry", "surplus", "spikes"]


def _edge_series() -> dict[str, np.ndarray]:
    rng = np.random.default_rng(1)
    T = 180
    spike = np.zeros(T)
    spike[-3] = 10_000
    noisy_spike = rng.poisson(2, T).astype(float)
    noisy_spike[-20] = 5_000
    new10 = np.zeros(T)
    new10[-10:] = rng.poisson(3, 10)
    return {
        "zeros": np.zeros(T), "const": np.full(T, 5.0), "spike": spike, "noisy_spike": noisy_spike,
        "new_facility_10_days": new10, "huge": np.full(T, 1e6), "negative_rows": np.where(np.arange(T) % 9 == 0, -4.0, 3.0),
    }


@pytest.mark.parametrize("name", list(_edge_series()))
def test_forecast_edge_series_finite_non_negative_ordered(name: str) -> None:
    y = _edge_series()[name]
    r = fit_and_forecast(y[None, :], 60)
    for band in (r.p10, r.p50, r.p90):
        assert np.all(np.isfinite(band)) and (band >= 0).all(), name
    assert (r.p10 <= r.p50 + 1e-12).all() and (r.p50 <= r.p90 + 1e-12).all(), name
    assert r.mase[0] is None or np.isnan(r.mase[0]) or r.mase[0] >= 0
    if name == "zeros":
        assert r.family[0] == "zero" and float(r.p90.max()) == 0.0


@pytest.mark.parametrize("t", [1, 5, 10, 20, 27, 41])
def test_forecast_very_short_history_does_not_crash(t: int) -> None:
    y = np.random.default_rng(t).poisson(2, (3, t)).astype(float)
    r = fit_and_forecast(y, 60)
    assert r.p50.shape == (3, 60)
    assert np.all(np.isfinite(r.p50)) and (r.p10 <= r.p50).all() and (r.p50 <= r.p90).all()


H = 60


def _assess(stock: float, rate: float, spread: float) -> dict:
    p50 = np.full(H, rate)
    batches = [(400, float(stock))] if stock > 0 else []
    return assess(np.maximum(p50 - spread, 0.0), p50, p50 + spread, batches, np.zeros(H), 7.0, 400,
                  rng_for("review", "risk"))


LEVEL_RANK = {"LOW": 0, "MEDIUM": 1, "HIGH": 2, "CRITICAL": 3}


@settings(max_examples=60, deadline=None)
@given(stock=st.integers(0, 300), rate=st.floats(0.0, 20.0), more=st.floats(0.0, 5.0), spread=st.floats(0.0, 15.0),
       extra=st.integers(1, 60))
def test_risk_monotonic_property(stock: int, rate: float, more: float, spread: float, extra: int) -> None:
    base = _assess(stock, rate, spread)
    more_demand = _assess(stock, rate + more, spread)
    more_stock = _assess(stock + extra, rate, spread)
    for k in ("p7", "p14", "p30"):
        assert more_demand[k] >= base[k] - 1e-12
        assert more_stock[k] <= base[k] + 1e-12
    assert LEVEL_RANK[more_demand["level"]] >= LEVEL_RANK[base["level"]]
    assert LEVEL_RANK[more_stock["level"]] <= LEVEL_RANK[base["level"]]


def _two_facilities(db_session):  # type: ignore[no-untyped-def]
    rng = np.random.default_rng(21)
    synth.add_state(db_session)
    fa = synth.add_facility(db_session, "FA", "DISTRICT_HOSPITAL", label="A")
    fb = synth.add_facility(db_session, "FB", "CHC", label="B", lat=11.05)
    mx = synth.add_medicine(db_session, "MX", label="X")
    synth.add_history(db_session, fa.id, mx.id, rng.poisson(8.0, 365))
    synth.add_history(db_session, fb.id, mx.id, rng.poisson(2.0, 365))
    synth.add_batch(db_session, fa.id, mx.id, 5, 200)
    near = synth.add_batch(db_session, fb.id, mx.id, 100, 30)  # ~60 used at 2/day -> ~40 at risk
    synth.add_batch(db_session, fb.id, mx.id, 400, 300)
    return fa, fb, mx, near


def _approve(db_session, mx, src, dst, qty: int, batch_id: int | None) -> None:  # type: ignore[no-untyped-def]
    db_session.add(TransferProposal(medicine_id=mx.id, batch_id=batch_id, from_facility_id=src.id,
                                    to_facility_id=dst.id, qty=qty, status="APPROVED",
                                    created_sim_date=synth.SIM_DATE, approved_sim_date=synth.SIM_DATE))


def test_surplus_does_not_reoffer_units_of_an_approved_batch_transfer(db_session) -> None:  # type: ignore[no-untyped-def]
    fa, fb, mx, near = _two_facilities(db_session)
    db_session.commit()
    before = run_pipeline(db_session, only=ENGINES_I)
    ne_before = {s.batch_id: s.shareable_units for s in db_session.scalars(
        select(Surplus).where(Surplus.run_id == before.id, Surplus.reason == "NEAR_EXPIRY"))}
    assert ne_before.get(near.id, 0) > 0
    _approve(db_session, mx, fb, fa, ne_before[near.id], near.id)
    db_session.commit()
    after = run_pipeline(db_session, only=ENGINES_I)
    ne_after = {s.batch_id: s.shareable_units for s in db_session.scalars(
        select(Surplus).where(Surplus.run_id == after.id, Surplus.reason == "NEAR_EXPIRY"))}
    assert ne_after.get(near.id, 0) == 0  # the at-risk units are already on their way


def test_surplus_total_respects_reservations_and_safety_stock(db_session) -> None:  # type: ignore[no-untyped-def]
    fa, fb, mx, _near = _two_facilities(db_session)
    _approve(db_session, mx, fb, fa, 150, None)
    db_session.commit()
    run = run_pipeline(db_session, only=ENGINES_I)
    assert run.status == "OK", run.steps
    summary = {s["name"]: s["summary"] for s in run.steps}
    assert summary["surplus"]["series"] >= 1
    m = db_session.get(ForecastMetric, (run.id, fb.id, mx.id))
    shared = sum(s.shareable_units for s in db_session.scalars(
        select(Surplus).where(Surplus.run_id == run.id, Surplus.facility_id == fb.id)))
    safety = 1.65 * m.sd_daily * math.sqrt(7.0)
    assert shared <= 500 - 150 - safety + 1e-6


def test_risk_counts_approved_outgoing_transfer_at_the_donor(db_session) -> None:  # type: ignore[no-untyped-def]
    fa, fb, mx, near = _two_facilities(db_session)
    db_session.commit()
    r1 = run_pipeline(db_session, only=["validate", "forecast", "risk"])
    donor1 = db_session.scalars(select(StockoutRisk).where(StockoutRisk.run_id == r1.id,
                                                           StockoutRisk.facility_id == fb.id)).one()
    _approve(db_session, mx, fb, fa, 480, near.id)
    db_session.commit()
    r2 = run_pipeline(db_session, only=["validate", "forecast", "risk"])
    donor2 = db_session.scalars(select(StockoutRisk).where(StockoutRisk.run_id == r2.id,
                                                           StockoutRisk.facility_id == fb.id)).one()
    assert donor1.on_hand == 500 and donor2.on_hand == 20
    assert donor2.p_stockout_30d > donor1.p_stockout_30d
    assert donor2.level in ("CRITICAL", "HIGH")


def test_new_and_all_zero_facilities_produce_clean_outputs(db_session) -> None:  # type: ignore[no-untyped-def]
    rng = np.random.default_rng(4)
    synth.add_state(db_session)
    old = synth.add_facility(db_session, "OLD", "CHC")
    new = synth.add_facility(db_session, "NEW", "PHC", last=synth.SIM_DATE - timedelta(days=1))
    quiet = synth.add_facility(db_session, "QUIET", "PHC")
    m = synth.add_medicine(db_session, "M1")
    synth.add_history(db_session, old.id, m.id, rng.poisson(3.0, 365))
    synth.add_history(db_session, new.id, m.id, rng.poisson(3.0, 5))  # opened 5 days ago
    synth.add_history(db_session, quiet.id, m.id, np.zeros(365, dtype=int))
    for f in (old, new, quiet):
        synth.add_batch(db_session, f.id, m.id, 40, 120)
    db_session.commit()
    run = run_pipeline(db_session, only=ENGINES_I)
    assert run.status == "OK", run.steps
    for r in db_session.scalars(select(Forecast).where(Forecast.run_id == run.id)):
        assert all(math.isfinite(v) and v >= 0 for v in (r.p10, r.p50, r.p90)) and r.p10 <= r.p50 <= r.p90
    risks = {r.facility_id: r for r in db_session.scalars(select(StockoutRisk).where(StockoutRisk.run_id == run.id))}
    for r in risks.values():
        for v in (r.p_stockout_7d, r.p_stockout_14d, r.p_stockout_30d, r.daily_p50, r.sort_score):
            assert math.isfinite(v) and v >= 0
    assert risks[quiet.id].level == "LOW" and risks[quiet.id].days_of_cover is None
    assert db_session.get(ForecastMetric, (run.id, new.id, m.id)).low_confidence is True


def test_zero_paths_and_horizon_settings_do_not_break_the_pipeline(db_session) -> None:  # type: ignore[no-untyped-def]
    _two_facilities(db_session)
    db_session.add_all([AppSetting(key="mc_paths", value=0), AppSetting(key="forecast_horizon_days", value=0)])
    db_session.commit()
    run = run_pipeline(db_session, only=ENGINES_I)
    assert run.status == "OK", run.steps
