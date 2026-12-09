"""What-if risk (GET /whatif/risk): reproduces the risk engine, monotone by construction, fast, scoped."""

from __future__ import annotations

import statistics
import time

import numpy as np
import pytest
from sqlalchemy import select

from app.api.v1 import whatif
from app.api.v1.risks import run_sim_date
from app.db.models import Facility, Medicine, StockoutRisk, User
from app.engines import risk
from app.engines.common import rng_for
from app.engines.params import load_params
from app.engines.pipeline import latest_run_id
from app.tests.conftest import login

API = "/api/v1"


def _ctx(db):  # type: ignore[no-untyped-def]
    run_id = latest_run_id(db)
    return run_id, run_sim_date(db, run_id), max(1, int(load_params(db).mc_paths))


def _wi(db, row: StockoutRisk, **kw):  # type: ignore[no-untyped-def]
    run_id, sd, paths = _ctx(db)
    fac, med = db.get(Facility, row.facility_id), db.get(Medicine, row.medicine_id)
    inp = whatif.load_series(db, run_id, sd, fac, row.medicine_id)
    return whatif.compute_whatif(inp, sd, rng_for(sd, "risk", row.facility_id, row.medicine_id), paths,
                                 med.ved_class or "E", **kw)


def _rows(db) -> list[StockoutRisk]:  # type: ignore[no-untyped-def]
    run_id = latest_run_id(db)
    return list(db.scalars(select(StockoutRisk).where(StockoutRisk.run_id == run_id).order_by(StockoutRisk.id)))


def _p(row: dict) -> tuple[float, float, float]:
    return row["p_stockout_7d"], row["p_stockout_14d"], row["p_stockout_30d"]


def test_evaluate_matches_risk_assess() -> None:
    """Same formulas as app.engines.risk.assess when given the same random numbers."""
    H = 30
    p50 = np.full(H, 3.0)
    p10, p90 = p50 * 0.4, p50 * 1.8
    batches = [(5, 10.0), (40, 25.0)]
    inc = np.zeros(H)
    inc[9] = 30.0
    ref = risk.assess(p10, p50, p90, batches, inc, 7.0, 500, rng_for("t-whatif"))
    mean, var = risk.demand_moments(p10, p50, p90)
    paths = risk.sample_demand(rng_for("t-whatif"), mean, var, 500)
    got = whatif.evaluate(paths, mean, batches, inc, 7.0)
    for k in ("on_hand", "daily_p50", "days_of_cover", "p7", "p14", "p30", "days_p10", "days_p50", "days_p90",
              "level"):
        assert got[k] == ref[k], k
    assert np.array_equal(got["projected"], ref["projected"])


def test_baseline_reproduces_the_stored_risk_rows(depth_session) -> None:  # type: ignore[no-untyped-def]
    """Measured on the seed: every level matches; probabilities differ by <= 0.003 because the forecasts are
    stored rounded to 3 decimals (the risk step used the unrounded values)."""
    rows = _rows(depth_session)
    assert len(rows) > 200
    worst = 0.0
    for r in rows:
        b = _wi(depth_session, r)["baseline"]
        assert b["level"] == r.level
        assert b["on_hand"] == r.on_hand
        worst = max(worst, *(abs(x - y) for x, y in zip(_p(b), (r.p_stockout_7d, r.p_stockout_14d,
                                                                   r.p_stockout_30d), strict=True)))
    assert worst <= 0.01


def test_identity_scenario_has_zero_delta(depth_session) -> None:  # type: ignore[no-untyped-def]
    r = _rows(depth_session)[0]
    out = _wi(depth_session, r)
    assert out["baseline"] == out["scenario"]
    assert all(v in (0, 0.0, None) for k, v in out["delta"].items() if k not in ("level_from", "level_to"))


def test_monotone_in_demand_and_stock(depth_session) -> None:  # type: ignore[no-untyped-def]
    rows = _rows(depth_session)[::12]
    for r in rows:
        prev = None
        for m in (0.0, 0.5, 0.9, 1.0, 1.1, 1.5, 2.5):
            cur = _p(_wi(depth_session, r, demand_mult=m)["scenario"])
            if prev is not None:
                assert all(c >= p for c, p in zip(cur, prev, strict=True)), (r.facility_id, r.medicine_id, m)
            prev = cur
        prev = None
        for d in (-500, -20, -1, 0, 1, 20, 500):
            cur = _p(_wi(depth_session, r, on_hand_delta=d)["scenario"])
            if prev is not None:
                assert all(c <= p for c, p in zip(cur, prev, strict=True)), (r.facility_id, r.medicine_id, d)
            prev = cur
        prev = None
        for d in (-500, -20, 0, 20, 500):
            cur = _p(_wi(depth_session, r, incoming_delta=d)["scenario"])
            if prev is not None:
                assert all(c <= p for c, p in zip(cur, prev, strict=True)), (r.facility_id, r.medicine_id, d)
            prev = cur


def test_units_for_target_is_minimal(depth_session) -> None:  # type: ignore[no-untyped-def]
    crit = [r for r in _rows(depth_session) if r.level == "CRITICAL"][:3]
    assert crit
    for r in crit:
        out = _wi(depth_session, r)
        x = out["units_for_target"]["baseline_extra_units"]
        assert x > 0
        hit = _wi(depth_session, r, on_hand_delta=x)["scenario"]["p_stockout_14d"]
        miss = _wi(depth_session, r, on_hand_delta=x - 1)["scenario"]["p_stockout_14d"]
        assert hit <= whatif.TARGET_P14 < miss


def test_stock_delta_helpers() -> None:
    b = [(3, 5.0), (10, 5.0)]
    assert whatif.apply_on_hand_delta(b, 4, 60) == [(3, 5.0), (10, 5.0), (61, 4.0)]
    assert whatif.apply_on_hand_delta(b, -7, 60) == [(10, 3.0)]  # FEFO removal
    assert whatif.apply_on_hand_delta(b, -100, 60) == []
    inc = np.array([0.0, 10.0, 0.0, 5.0])
    assert whatif.apply_incoming_delta(inc, 3, 2).tolist() == [0.0, 10.0, 3.0, 5.0]
    assert whatif.apply_incoming_delta(inc, -8, 2).tolist() == [0.0, 7.0, 0.0, 0.0]  # latest arrivals first
    assert whatif.apply_incoming_delta(inc, 3, 99).tolist() == [0.0, 10.0, 0.0, 8.0]  # clamped to the horizon
    paths = np.array([[0.0, 1.0, 3.0]])
    assert whatif.scale_paths(paths, 1.5).tolist() == [[0.0, 2.0, 5.0]]
    assert whatif.scale_paths(paths, 1.0) is paths


def test_api_scope_validation_and_speed(depth_client, depth_factory) -> None:  # type: ignore[no-untyped-def]
    s = depth_factory()
    try:
        pharm = s.scalars(select(User).where(User.email == "pharmacist.a@medrelay.demo")).one()
        own = pharm.facility_id
        run_id = latest_run_id(s)
        row = s.scalars(select(StockoutRisk).where(StockoutRisk.run_id == run_id, StockoutRisk.facility_id == own)
                        .order_by(StockoutRisk.sort_score.desc())).first()
        other = s.scalars(select(StockoutRisk).where(StockoutRisk.run_id == run_id, StockoutRisk.facility_id != own)
                          ).first()
    finally:
        s.close()
    url = f"{API}/whatif/risk?facility_id={own}&medicine_id={row.medicine_id}"
    assert depth_client.get(url).status_code == 401
    ph = login(depth_client, "pharmacist.a@medrelay.demo")
    r = depth_client.get(url + "&demand_mult=1.3&on_hand_delta=10&incoming_delta=-5&lead_time_days=10", headers=ph)
    assert r.status_code == 200, r.text
    body = r.json()
    assert {"baseline", "scenario", "delta", "units_for_target", "stored", "inputs", "label"} <= set(body)
    assert body["baseline"]["level"] == row.level and body["stored"]["level"] == row.level
    assert len(body["scenario"]["projected_stock"]) == body["inputs"]["horizon_days"]
    assert body["inputs"]["lead_time_days"] == 10.0 and body["scenario"]["lead_time_days"] == 10.0
    assert body["delta"]["on_hand"] == 10
    other_url = f"{API}/whatif/risk?facility_id={other.facility_id}&medicine_id={other.medicine_id}"
    assert depth_client.get(other_url, headers=ph).status_code == 403
    officer = login(depth_client, "officer@medrelay.demo")
    assert depth_client.get(other_url, headers=officer).status_code == 200
    assert depth_client.get(url + "&demand_mult=6", headers=officer).status_code == 422
    assert depth_client.get(url + "&lead_time_days=0", headers=officer).status_code == 422
    assert depth_client.get(f"{API}/whatif/risk?facility_id=99999&medicine_id=1", headers=officer).status_code == 404
    # deterministic and fast (end to end through the API, after one warm-up call)
    a = depth_client.get(url + "&demand_mult=1.2", headers=officer).json()
    times = []
    for _ in range(5):
        t0 = time.perf_counter()
        b = depth_client.get(url + "&demand_mult=1.2", headers=officer).json()
        times.append(time.perf_counter() - t0)
    assert a == b
    assert statistics.median(times) < 0.3


@pytest.mark.parametrize("mult", [0.5, 2.0])
def test_demand_multiplier_moves_daily_rate(depth_session, mult: float) -> None:  # type: ignore[no-untyped-def]
    r = [x for x in _rows(depth_session) if x.daily_p50 > 1][0]
    out = _wi(depth_session, r, demand_mult=mult)
    assert abs(out["scenario"]["daily_p50"] - mult * out["baseline"]["daily_p50"]) < 1e-3
