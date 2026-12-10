"""Model selection, calibration, leakage and speed of the probabilistic backtest (app.engines.forecast)."""

from __future__ import annotations

import time

import numpy as np

from app.engines.forecast import CANDIDATES, POLICIES, POOLS, fit_and_forecast


def _weekly(rng: np.random.Generator, S: int, T: int = 180, rate: float = 20.0, amp: float = 0.45) -> np.ndarray:
    t = np.arange(T)
    week = 1.0 + amp * np.array([0.9, 0.6, 0.2, 0.0, -0.3, -0.6, -0.8])[t % 7]
    return rng.poisson(rate * week, (S, T)).astype(float)


def _intermittent(rng: np.random.Generator, S: int, T: int = 180, p: float = 0.15) -> np.ndarray:
    sizes = rng.integers(2, 5, (S, T))  # 2..4 units: CV^2 of sizes well under 0.49
    return ((rng.random((S, T)) < p) * sizes).astype(float)


def test_selection_croston_or_tsb_on_intermittent_and_ets_on_weekly_seasonal() -> None:
    rng = np.random.default_rng(11)
    Y = np.vstack([_intermittent(rng, 20), _weekly(rng, 20)])
    fit = fit_and_forecast(Y, 60)
    assert set(fit.demand_class[:20]) == {"INTERMITTENT"}
    assert set(fit.demand_class[20:]) == {"SMOOTH"}
    assert set(fit.family[:20]) <= {"croston", "tsb"}
    assert list(fit.family[20:]) == ["ets"] * 20
    # the scoreboard ranks every candidate; on weekly data ETS beats the non-seasonal level models
    cand = fit.ev["cand"]["pinball_mean"]
    ets, ses, ma = (CANDIDATES.index(m) for m in ("ets", "ses", "ma"))
    assert np.all(cand[ets, 20:] < cand[ses, 20:]) and np.all(cand[ets, 20:] < cand[ma, 20:])
    # selected models are always allowed for the series' class
    for i, fam in enumerate(fit.family):
        assert fam in POOLS[str(fit.demand_class[i])]


def test_calibrated_coverage_close_to_nominal_on_known_distribution() -> None:
    """i.i.d. Normal(50, 8): calibrated P10 / P90 coverage within 0.07 of nominal; P50 near 0.5."""
    rng = np.random.default_rng(5)
    Y = rng.normal(50.0, 8.0, (60, 180))
    fit = fit_and_forecast(Y, 60)
    after, before = fit.ev["after"], fit.ev["before"]
    assert abs(float(after["coverage_p10"].mean()) - 0.1) < 0.07
    assert abs(float(after["coverage_p90"].mean()) - 0.9) < 0.07
    assert abs(float(after["coverage_p50"].mean()) - 0.5) < 0.07
    assert np.isfinite(before["coverage_p90"]).all()
    # the production band of a stationary series matches the true quantiles roughly (z = 1.2816)
    assert abs(float(np.median(fit.p90[:, 0] - fit.p50[:, 0])) - 1.2816 * 8.0) < 3.0


def test_calibration_widens_under_covering_bands() -> None:
    """Noise that grows over time: the trailing error window under-covers; conformal offsets push P90 up."""
    rng = np.random.default_rng(9)
    T = 180
    sd = np.linspace(2.0, 14.0, T)
    Y = 60.0 + rng.normal(0.0, 1.0, (80, T)) * sd
    fit = fit_and_forecast(Y, 60)
    b10, a10 = (float(fit.ev[w]["coverage_p10"].mean()) for w in ("before", "after"))
    b90, a90 = (float(fit.ev[w]["coverage_p90"].mean()) for w in ("before", "after"))
    # measured: P10 0.175 -> 0.104 and P90 0.824 -> 0.893
    assert abs(b10 - 0.1) > 0.05 and abs(b90 - 0.9) > 0.05  # the empirical bands alone are miscalibrated
    assert abs(a10 - 0.1) < 0.03 and abs(a90 - 0.9) < 0.03  # the conformal offsets fix most of it


def test_no_leakage_changing_data_after_an_origin_keeps_that_fold() -> None:
    rng = np.random.default_rng(21)
    Y = np.vstack([_weekly(rng, 6), _intermittent(rng, 6)])
    base = fit_and_forecast(Y, 30)
    origins = base.ev["fold_origins"]
    assert len(origins) == 4
    for k in (1, 3):
        Y2 = Y.copy()
        Y2[:, origins[k] :] = Y2[:, origins[k] :] * 3.0 + 7.0  # rewrite everything from fold k's origin on
        alt = fit_and_forecast(Y2, 30)
        for key in ("cand_lo", "cand_mid", "cand_hi"):
            # every candidate's forecasts and calibrated bands for folds <= k are unchanged
            assert np.allclose(base.ev[key][:, :, : k + 1], alt.ev[key][:, :, : k + 1]), (key, k)
        assert not np.allclose(base.ev["actual"][:, k], alt.ev["actual"][:, k])  # the actuals did change
    # and the production forecast does react to the newest data
    Y3 = Y.copy()
    Y3[:, -14:] += 20.0
    assert not np.allclose(fit_and_forecast(Y3, 30).p50, base.p50)


def test_nested_policy_evaluation_and_fva() -> None:
    rng = np.random.default_rng(3)
    Y = np.vstack([_weekly(rng, 10), _intermittent(rng, 10)])
    fit = fit_and_forecast(Y, 60)
    nested = fit.ev["nested"]
    assert set(nested) == set(POLICIES)
    for v in nested.values():
        assert v.shape == (20,) and np.isfinite(v).all() and (v >= 0).all()
    # on weekly-seasonal data the forecasts add value over seasonal naive (FVA > 0 on pinball loss)
    assert float(np.median(fit.ev["fva"][:10])) > 0
    assert float(np.mean(nested["class_gated"][:10])) < float(np.mean(nested["seasonal_naive"][:10]))


def test_fit_speed_260_series() -> None:
    rng = np.random.default_rng(1)
    Y = np.vstack([_weekly(rng, 130), _intermittent(rng, 130)])
    t0 = time.perf_counter()
    fit = fit_and_forecast(Y, 60)
    elapsed = time.perf_counter() - t0
    assert fit.p50.shape == (260, 60)
    assert elapsed < 5.0, elapsed  # measured ~0.2-0.4 s on the dev laptop


def test_every_allowed_backtest_setting_works() -> None:
    """Settings page ranges: backtest_folds 1..8, backtest_horizon_days 7..28 (DECISIONS D33)."""
    from datetime import date, timedelta

    from app.engines.forecast import ForecastBundle, History, eval_rows, eval_summary

    rng = np.random.default_rng(8)
    Y = np.vstack([_weekly(rng, 3), _intermittent(rng, 3), np.zeros((1, 180))])
    keys = [(1, m) for m in range(Y.shape[0])]
    hist = History(
        keys=keys,
        index={k: i for i, k in enumerate(keys)},
        start=date(2026, 6, 12),
        end=date(2026, 12, 8),
        demand=Y,
        issued=Y,
        observed=Y > 0,
    )
    for folds, h in ((1, 7), (1, 28), (2, 7), (4, 14), (8, 7), (8, 28), (5, 11)):
        fit = fit_and_forecast(Y, 60, folds=folds, bt_h=h)
        F = len(fit.ev["fold_origins"])
        assert 1 <= F <= folds
        assert (fit.p10 <= fit.p50 + 1e-9).all() and (fit.p50 <= fit.p90 + 1e-9).all() and (fit.p10 >= 0).all()
        bundle = ForecastBundle(hist, fit, [date(2026, 12, 9) + timedelta(days=k) for k in range(60)], {})
        rows = eval_rows("R1", bundle)
        assert len(rows) == Y.shape[0]
        assert all(len(r["details"]["folds"]) == F and len(r["details"]["folds"][0]["actual"]) == h for r in rows)
        assert rows[-1]["selected_model"] == "zero" and rows[-1]["details"]["folds"][0]["p90"] == [0.0] * h
        summ = eval_summary(fit)
        assert summ["calibration"][2]["q"] == 0.9
        assert set(summ["nested_scaled_pinball"]) == (set(POLICIES) if F >= 2 else set())
