"""Engines I on a full-size synthetic network: speed, idempotency, data validation, spikes."""

from __future__ import annotations

import time
from datetime import timedelta

import numpy as np
from sqlalchemy import select

from app.db.models import Facility, Forecast, ForecastMetric, OutbreakEvent, Signal, StockoutRisk
from app.engines.pipeline import run_pipeline
from app.engines.spikes import detect_spikes
from app.tests.forecast_risk_expiry import synth

ENGINES_I = ["validate", "forecast", "risk", "expiry", "surplus", "spikes"]


def test_engines_i_fast_on_13x20x365(db_session) -> None:  # type: ignore[no-untyped-def]
    synth.build_network(db_session, 13, 20, 365)
    t0 = time.perf_counter()
    run = run_pipeline(db_session, only=ENGINES_I)
    elapsed = time.perf_counter() - t0
    assert run.status == "OK", run.steps
    assert elapsed < 30.0, elapsed
    steps = {s["name"]: s for s in run.steps}
    assert steps["forecast"]["summary"]["series"] == 260  # 12 facilities x 20 + warehouse x 20
    assert steps["forecast"]["ms"] < 15000
    assert steps["risk"]["summary"]["warehouse_series"] == 20
    n_metrics = len(list(db_session.scalars(select(ForecastMetric).where(ForecastMetric.run_id == run.id))))
    assert n_metrics == 260
    # every forecast row is non-negative and ordered
    bad = db_session.scalars(select(Forecast).where(
        Forecast.run_id == run.id, (Forecast.p10 > Forecast.p50) | (Forecast.p50 > Forecast.p90) | (Forecast.p10 < 0)
    )).first()
    assert bad is None


def _snapshot(db_session, run_id: str) -> list[tuple]:  # type: ignore[no-untyped-def]
    rows = db_session.scalars(select(StockoutRisk).where(StockoutRisk.run_id == run_id)
                              .order_by(StockoutRisk.facility_id, StockoutRisk.medicine_id))
    return [(r.facility_id, r.medicine_id, r.p_stockout_7d, r.p_stockout_14d, r.p_stockout_30d, r.days_p50, r.level)
            for r in rows]


def test_idempotent_for_same_sim_date(db_session) -> None:  # type: ignore[no-untyped-def]
    synth.build_network(db_session, 5, 6, 200)
    r1 = run_pipeline(db_session, only=ENGINES_I)
    r2 = run_pipeline(db_session, only=ENGINES_I)
    assert r1.id != r2.id
    assert _snapshot(db_session, r1.id) == _snapshot(db_session, r2.id)
    s1 = {s["name"]: s["summary"] for s in r1.steps}
    s2 = {s["name"]: s["summary"] for s in r2.steps}
    for name in ("expiry", "surplus", "spikes"):
        assert s1[name] == s2[name]


def test_validate_flags_stale_facility_low_confidence(db_session) -> None:  # type: ignore[no-untyped-def]
    rng = np.random.default_rng(3)
    synth.add_state(db_session)
    ok = synth.add_facility(db_session, "OK1", "PHC")
    stale = synth.add_facility(db_session, "ST1", "PHC", last=synth.SIM_DATE - timedelta(days=10))
    m = synth.add_medicine(db_session, "M1")
    synth.add_history(db_session, ok.id, m.id, rng.poisson(3, 200))
    synth.add_history(db_session, stale.id, m.id, rng.poisson(3, 190), end=synth.SIM_DATE - timedelta(days=11))
    synth.add_batch(db_session, stale.id, m.id, -2, 100)  # negative stock -> quality flag
    db_session.commit()
    run = run_pipeline(db_session, only=["validate", "forecast"])
    v = {s["name"]: s["summary"] for s in run.steps}["validate"]
    assert v["stale_facility_ids"] == [stale.id]
    assert v["negative_stock_batches"] == 1
    fm = {r.facility_id: r for r in db_session.scalars(select(ForecastMetric).where(ForecastMetric.run_id == run.id))}
    assert fm[stale.id].low_confidence is True
    assert fm[ok.id].low_confidence is False
    # imputed data gap: forecast does not collapse to zero
    fc = db_session.scalars(select(Forecast).where(Forecast.run_id == run.id, Forecast.facility_id == stale.id)).first()
    assert fc is not None and fc.p50 > 1.0


def test_detect_spikes_flags_injected_surge() -> None:
    rng = np.random.default_rng(9)
    D = rng.poisson(5.0, (2, 120)).astype(float)
    D[0, -10:-7] = 30  # 3-day surge
    spike, z, first = detect_spikes(D, eval_days=60)
    assert first == 60 and spike.shape == (2, 60)
    assert spike[0, 50:53].any()  # columns of the surge days
    assert spike[1].sum() <= 3  # plain Poisson rarely flags


def test_outbreak_signal_from_nearby_facilities(db_session) -> None:  # type: ignore[no-untyped-def]
    rng = np.random.default_rng(21)
    synth.add_state(db_session)
    facs = [synth.add_facility(db_session, f"P{i}", "PHC", lat=11.0 + 0.02 * i, lon=78.0) for i in range(4)]
    far = synth.add_facility(db_session, "FAR", "PHC", lat=12.5, lon=79.5)
    m = synth.add_medicine(db_session, "PCM", group="fever")
    for i, f in enumerate([*facs, far]):
        d = rng.poisson(6.0, 200)
        if f is not far:
            d[-8 + i % 2:] = d[-8 + i % 2:] * 4 + 10  # surge in the last week at the nearby facilities
        synth.add_history(db_session, f.id, m.id, d)
        synth.add_batch(db_session, f.id, m.id, 500, 300)
    db_session.add(OutbreakEvent(start_date=synth.SIM_DATE - timedelta(days=9), end_date=synth.SIM_DATE,
                                 facility_ids=[f.id for f in facs], therapeutic_group="fever", multiplier=4.0,
                                 source="SCENARIO"))
    db_session.commit()
    run = run_pipeline(db_session, only=["validate", "forecast", "spikes"])
    summ = {s["name"]: s["summary"] for s in run.steps}["spikes"]
    sigs = list(db_session.scalars(select(Signal).where(Signal.run_id == run.id)))
    outbreaks = [s for s in sigs if s.kind == "OUTBREAK"]
    assert outbreaks, summ
    assert set(outbreaks[0].details["facility_ids"]) <= {f.id for f in facs}
    assert summ["recall"] == 1.0
    assert summ["precision"] == 1.0
    far_id = db_session.scalars(select(Facility.id).where(Facility.code == "FAR")).one()
    assert not [s for s in sigs if s.kind == "SPIKE" and s.facility_id == far_id and s.details.get("max_z", 0) > 5]


def test_engines_i_on_empty_network(db_session) -> None:  # type: ignore[no-untyped-def]
    synth.add_state(db_session)
    synth.add_facility(db_session, "WH", "WAREHOUSE")
    synth.add_medicine(db_session, "M1")
    db_session.commit()
    run = run_pipeline(db_session, only=ENGINES_I)
    assert run.status == "OK", run.steps
    assert {s["name"]: s["summary"] for s in run.steps}["forecast"]["series"] == 0


def test_nearby_cluster_and_evaluate(db_session) -> None:  # type: ignore[no-untyped-def]
    from app.engines.spikes import evaluate, nearby_cluster

    synth.add_state(db_session)
    near = [synth.add_facility(db_session, f"N{i}", lat=11.0 + 0.05 * i, lon=78.0) for i in range(3)]  # ~11 km span
    far = synth.add_facility(db_session, "FAR2", lat=11.6, lon=78.6)
    facs = {f.id: f for f in [*near, far]}
    members, centre = nearby_cluster(sorted(facs), facs)
    assert members == sorted(f.id for f in near) and centre == near[1].id
    ev = OutbreakEvent(start_date=synth.SIM_DATE - timedelta(days=10), end_date=synth.SIM_DATE - timedelta(days=2),
                       facility_ids=[near[0].id], therapeutic_group="fever", multiplier=2.5)
    hit = {"kind": "OUTBREAK", "therapeutic_group": "fever", "date": synth.SIM_DATE - timedelta(days=5),
           "details": {"facility_ids": [near[0].id, near[1].id]}}
    miss = {**hit, "therapeutic_group": "diarrhoea"}
    out = evaluate([hit, miss], [ev], synth.SIM_DATE - timedelta(days=60), synth.SIM_DATE)
    assert out == {"precision": 0.5, "recall": 1.0, "n_events": 1, "n_signals": 2}
