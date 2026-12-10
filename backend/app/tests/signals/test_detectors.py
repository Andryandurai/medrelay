"""Space-time scan, CUSUM / EWMA and the evaluation harness on synthetic data with known truth."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

import numpy as np

from app.engines import scan

START = date(2026, 1, 5)  # a Monday


def grid_world(n: int = 9, spacing_deg: float = 0.05) -> tuple[list[int], dict[int, tuple[float, float]]]:
    """n facilities on a 3-column grid ~5.5 km apart."""
    ids = list(range(1, n + 1))
    coords = {i: (11.0 + spacing_deg * ((i - 1) // 3), 78.0 + spacing_deg * ((i - 1) % 3)) for i in ids}
    return ids, coords


def nb_counts(rng: np.random.Generator, mu: np.ndarray, k: float = 8.0) -> np.ndarray:
    lam = rng.gamma(k, mu / k)
    return rng.poisson(lam).astype(float)


def null_mu(n: int, T: int, level: float = 20.0) -> np.ndarray:
    wk = np.array([1.2, 1.1, 1.05, 1.05, 1.05, 0.95, 0.6])
    dow = (np.arange(T) + START.weekday()) % 7
    sizes = np.linspace(0.6, 1.4, n)[:, None]
    return level * sizes * wk[dow][None, :]


def test_scan_finds_injected_cluster() -> None:
    rng = np.random.default_rng(7)
    ids, coords = grid_world()
    T = 180
    mu = null_mu(len(ids), T)
    cluster = [0, 1, 3]  # facilities 1, 2, 4: adjacent on the grid
    mu[cluster, T - 4 :] *= 2.5
    X = nb_counts(rng, mu)
    base = scan.baseline(X, START)
    res = scan.space_time_scan(X, base, ids, coords, np.random.default_rng(1), R=99, start=START)
    t = T - 1
    members = {ids[j] for j in np.flatnonzero(res.zones[res.zone[t]] > 0)}
    assert res.p_mc[t] <= 0.01 and res.p_pooled[t] < 1e-3, (res.p_mc[t], res.p_pooled[t])
    assert members & {1, 2, 4}
    assert len(members - {1, 2, 4}) <= 1, members  # at most one innocent neighbour in the circle
    assert res.observed[t] > 1.8 * res.expected[t]
    sigs = scan.scan_signals(res, "fever", START, 1.0 / scan.RECURRENCE_DAYS)
    assert any(s["date"] >= START + timedelta(days=T - 4) and set(s["facility_ids"]) & {1, 2, 4} for s in sigs)


def test_scan_fires_at_about_alpha_on_null_data() -> None:
    """Under the null the Monte Carlo p-value is ~uniform: P(p < 0.05) ~ 0.05 (pooled over 3 worlds)."""
    ids, coords = grid_world()
    T = 200
    rates, pooled, gumbel = [], [], []
    for seed in (11, 12, 13):
        rng = np.random.default_rng(seed)
        X = nb_counts(rng, null_mu(len(ids), T))
        base = scan.baseline(X, START)
        res = scan.space_time_scan(X, base, ids, coords, np.random.default_rng(seed + 100), R=99, start=START)
        ev = res.evaluated
        rates.append(float((res.p_mc[ev] < scan.ALPHA).mean()))
        pooled.append(float((res.p_pooled[ev] < scan.ALPHA).mean()))
        gumbel.append(float((res.p_gumbel[ev] < scan.ALPHA).mean()))
    assert 0.01 <= float(np.mean(rates)) <= 0.12, rates
    assert 0.01 <= float(np.mean(pooled)) <= 0.12, pooled
    # the Gumbel tail is reported but anti-conservative on these worlds (documented): only sanity-check it
    assert float(np.mean(gumbel)) <= 0.25, gumbel


def test_zones_respect_radius() -> None:
    ids, coords = grid_world()
    Z, meta = scan.build_zones(ids, coords, 15.0)
    assert Z.shape[1] == len(ids) and Z.shape[0] >= len(ids)
    assert all(r <= 15.0 for _c, r in meta)
    assert len({tuple(row) for row in Z.tolist()}) == Z.shape[0]  # no duplicate zones


def test_ebp_llr() -> None:
    assert scan.ebp_llr(np.array([5.0]), np.array([10.0]))[0] == 0.0
    c, e = 30.0, 10.0
    assert abs(scan.ebp_llr(np.array([c]), np.array([e]))[0] - (c * np.log(c / e) - (c - e))) < 1e-9


def test_siegmund_and_cusum_arl() -> None:
    h = scan.cusum_h(300.0)
    assert abs(scan.siegmund_arl(h) - 300.0) < 1.0
    rng = np.random.default_rng(3)
    z = rng.standard_normal((400, 1500))
    alarm, _ = scan.cusum(z, h)
    first = np.where(alarm.any(axis=1), alarm.argmax(axis=1) + 1, 1500)
    assert 0.7 * 300 <= first.mean() <= 1.3 * 300, first.mean()  # Siegmund is accurate to ~10 %


def test_cusum_detection_delay_on_injected_step() -> None:
    rng = np.random.default_rng(5)
    h = scan.cusum_h(1000.0)
    z = rng.standard_normal((200, 300))
    z[:, 200:] += 1.5  # +1.5 sd step at day 200
    alarm, _ = scan.cusum(z, h)
    pre = alarm[:, :200].any(axis=1)
    post = np.array([np.argmax(alarm[i, 200:]) if alarm[i, 200:].any() else 99 for i in range(200)])
    assert pre.mean() < 0.4  # ARL0 1000: few pre-step false alarms in 200 days
    # theory: delay ~ (h + 1.166) / (1.5 - k) days
    expected = (h + 1.166) / (1.5 - scan.CUSUM_K)
    assert np.median(post[~pre]) <= expected + 2, (np.median(post), expected)


def test_ewma_threshold_matches_arl() -> None:
    h = scan.ewma_h(400.0)
    assert abs(scan.ewma_arl(h) - 400.0) / 400.0 < 0.02
    rng = np.random.default_rng(9)
    z = rng.standard_normal((300, 2500))
    alarm, _ = scan.ewma(z, h)
    first = np.where(alarm.any(axis=1), alarm.argmax(axis=1) + 1, 2500)
    assert 0.7 * 400 <= first.mean() <= 1.3 * 400, first.mean()


def test_baseline_tracks_weekday_and_level() -> None:
    rng = np.random.default_rng(2)
    T = 160
    mu = null_mu(3, T, level=30.0)
    X = nb_counts(rng, mu, k=50.0)
    base = scan.baseline(X, START)
    ev = base.valid[0]
    ratio = base.expected[:, ev].sum(axis=1) / mu[:, ev].sum(axis=1)
    assert np.all(np.abs(ratio - 1.0) < 0.08), ratio
    z = scan.standardised_residuals(X, base)[:, ev]
    assert abs(float(z.mean())) < 0.25 and 0.6 < float(z.std()) < 1.4


def test_evaluate_signals_metrics() -> None:
    ev = [
        SimpleNamespace(
            id=1,
            start_date=date(2026, 3, 1),
            end_date=date(2026, 3, 10),
            facility_ids=[1, 2, 3],
            therapeutic_group="fever",
        ),
        SimpleNamespace(
            id=2,
            start_date=date(2026, 6, 1),
            end_date=date(2026, 6, 10),
            facility_ids=[7],
            therapeutic_group="diarrhoea",
        ),
    ]
    sigs = [
        {"group": "fever", "date": date(2026, 3, 3), "facility_ids": [2]},  # TP, lag 2
        {"group": "fever", "date": date(2026, 3, 4), "facility_ids": [3, 9]},  # TP (same event)
        {"group": "diarrhoea", "date": date(2026, 3, 4), "facility_ids": [2]},  # FP: wrong group
        {"group": "fever", "date": date(2026, 4, 20), "facility_ids": [1]},
    ]  # FP: no event
    out = scan.evaluate_signals(sigs, ev, date(2026, 2, 1), date(2026, 7, 31))
    assert out["precision"] == 0.5 and out["recall"] == 0.5
    assert out["f1"] == 0.5 and out["detection_lag_days"] == 2.0
    assert out["false_alarms"] == 2 and out["n_events"] == 2 and out["n_signals"] == 4
    assert abs(out["false_alarms_per_30d"] - 2 * 30 / 181) < 1e-3
    assert (
        scan.select_method(
            [
                {"method": "rule", "f1": 0.6, "precision": 0.7, "detection_lag_days": 6},
                {"method": "scan", "f1": 0.9, "precision": 0.8, "detection_lag_days": 1},
            ]
        )
        == "scan"
    )


def test_attribution_drops_signal_explained_by_other_group() -> None:
    T = 100
    keys = [(1, "diarrhoea"), (1, "fever")]
    B = np.full((2, T), 10.0)
    X = B.copy()
    X[1, 90:] = 25.0  # fever x2.5 at facility 1
    X[0, 90:] = 15.0  # diarrhoea x1.5 (ORS inside the fever outbreak)
    sig_d = {
        "group": "diarrhoea",
        "date": START + timedelta(days=92),
        "facility_ids": [1],
        "first": {"relative_risk": 1.5},
    }
    sig_f = {"group": "fever", "date": START + timedelta(days=92), "facility_ids": [1], "first": {"relative_risk": 2.5}}
    out = scan.attribute_groups([sig_d, sig_f], X, B, keys, START)
    assert [s["group"] for s in out] == ["fever"]  # same 7-day window: fever RR 1.64 >= diarrhoea RR 1.21
