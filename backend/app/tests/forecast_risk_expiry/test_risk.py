"""Monte-Carlo stockout risk: monotonicity, Scenario-0-like levels, incoming and expiry handling."""

from __future__ import annotations

import numpy as np
import pytest
from sqlalchemy import select

from app.db.models import StockoutRisk
from app.engines.common import rng_for
from app.engines.pipeline import run_pipeline
from app.engines.risk import assess, risk_level, sample_demand
from app.tests.forecast_risk_expiry import synth

H = 60


def _flat(rate: float, spread: float = 0.0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    p50 = np.full(H, rate)
    return np.maximum(p50 - spread, 0.0), p50, p50 + spread


def _run(stock: float, rate: float, spread: float = 0.0, incoming: np.ndarray | None = None,
         expiry_day: int = 400, lead: float = 7.0) -> dict:
    p10, p50, p90 = _flat(rate, spread)
    inc = np.zeros(H) if incoming is None else incoming
    batches = [(expiry_day, float(stock))] if stock > 0 else []
    return assess(p10, p50, p90, batches, inc, lead, 1000, rng_for("test", "risk", 1, 1))


@pytest.mark.parametrize("spread", [0.0, 2.0])
def test_risk_monotonic_in_stock(spread: float) -> None:
    prev = None
    for stock in (0, 5, 10, 20, 40, 80, 160):
        r = _run(stock, 3.0, spread)
        if prev is not None:
            for k in ("p7", "p14", "p30"):
                assert r[k] <= prev[k] + 1e-12, (stock, k)
        prev = r


@pytest.mark.parametrize("spread", [0.0, 1.5])
def test_risk_monotonic_in_demand(spread: float) -> None:
    prev = None
    for rate in (0.5, 1.0, 2.0, 3.0, 5.0, 8.0):
        r = _run(40, rate, spread)
        if prev is not None:
            for k in ("p7", "p14", "p30"):
                assert r[k] >= prev[k] - 1e-12, (rate, k)
        prev = r


def test_scenario0_like_5_units_at_1_25_per_day_is_critical() -> None:
    r = _run(5, 1.25, 0.8)
    assert r["level"] == "CRITICAL"
    assert r["days_p50"] is not None and 3 <= r["days_p50"] <= 5
    assert r["p7"] >= 0.5
    assert r["days_of_cover"] == pytest.approx(4.0, rel=0.05)


def test_scenario0_like_10_units_at_2_5_per_day_is_critical() -> None:
    r = _run(10, 2.5, 1.2)
    assert r["level"] == "CRITICAL"
    assert r["days_p50"] is not None and r["days_p50"] <= 5


def test_ample_stock_is_low_and_no_stockout_percentiles() -> None:
    r = _run(10_000, 2.0, 1.0)
    assert r["level"] == "LOW"
    assert r["days_p10"] is None and r["days_p50"] is None and r["days_p90"] is None
    assert r["p30"] == 0.0


def test_incoming_shipment_reduces_risk() -> None:
    inc = np.zeros(H)
    inc[3] = 200
    without = _run(20, 3.0, 1.0)
    with_inc = _run(20, 3.0, 1.0, incoming=inc)
    assert with_inc["p30"] < without["p30"]


def test_expiring_batch_stops_counting() -> None:
    fresh = _run(300, 3.0, 1.0)
    expiring = _run(300, 3.0, 1.0, expiry_day=5)
    assert fresh["p30"] == 0.0
    assert expiring["p14"] > 0.9


def test_risk_level_rules() -> None:
    assert risk_level(0.6, 0.7, 0.8, 100, 0, 10) == "CRITICAL"
    assert risk_level(0.1, 0.1, 0.1, 5, 0, 10) == "CRITICAL"  # below lead-time demand
    assert risk_level(0.1, 0.6, 0.7, 100, 0, 10) == "HIGH"
    assert risk_level(0.1, 0.2, 0.6, 100, 0, 10) == "MEDIUM"
    assert risk_level(0.0, 0.0, 0.1, 100, 0, 10) == "LOW"


def test_sampled_demand_matches_mean() -> None:
    mean = np.full(30, 4.0)
    d = sample_demand(np.random.default_rng(0), mean, np.full(30, 12.0), 4000)
    assert abs(d.mean() - 4.0) < 0.15
    assert d.var() > 8.0  # over-dispersed (negative binomial)
    d2 = sample_demand(np.random.default_rng(0), mean, np.full(30, 1.0), 4000)
    assert abs(d2.var() - 4.0) < 0.6  # Poisson when variance <= mean


def test_pipeline_scenario0_like_critical(db_session) -> None:  # type: ignore[no-untyped-def]
    rng = np.random.default_rng(11)
    synth.add_state(db_session)
    fa = synth.add_facility(db_session, "FA", "DISTRICT_HOSPITAL", label="A")
    fb = synth.add_facility(db_session, "FB", "CHC", label="B")
    mx = synth.add_medicine(db_session, "MX", label="X")
    synth.add_history(db_session, fa.id, mx.id, rng.poisson(1.25, 365))
    synth.add_history(db_session, fb.id, mx.id, rng.poisson(2.5, 365))
    synth.add_batch(db_session, fa.id, mx.id, 5, 200)
    synth.add_batch(db_session, fb.id, mx.id, 10, 200)
    db_session.commit()
    run = run_pipeline(db_session, only=["validate", "forecast", "risk"])
    assert run.status == "OK", run.steps
    rows = {r.facility_id: r for r in db_session.scalars(select(StockoutRisk).where(StockoutRisk.run_id == run.id))}
    a, b = rows[fa.id], rows[fb.id]
    assert a.level == "CRITICAL" and b.level == "CRITICAL"
    assert a.days_p50 is not None and 2 <= a.days_p50 <= 5
    assert len(a.projected_stock) == 60
    assert a.projected_stock[0]["p50"] <= 5
