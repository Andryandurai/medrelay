"""Edge cases of the probabilistic backtest: degenerate series, JSON safety, leakage of the nested
evaluation, scoring-rule identities, and out-of-sample (walk-forward) calibration of the production bands."""

from __future__ import annotations

import json
from datetime import date, timedelta

import numpy as np
import pytest

from app.engines import evaluation as ev_mod
from app.engines import forecast as fc
from app.engines.evaluation import crps_from_quantiles, diebold_mariano, pinball, quantile_scores


def _bundle(Y: np.ndarray, fit: fc.FitResult) -> fc.ForecastBundle:
    keys = [(1, m) for m in range(Y.shape[0])]
    hist = fc.History(
        keys=keys,
        index={k: i for i, k in enumerate(keys)},
        start=date(2026, 6, 12),
        end=date(2026, 12, 8),
        demand=Y,
        issued=Y,
        observed=Y > 0,
    )
    return fc.ForecastBundle(hist, fit, [date(2026, 12, 9) + timedelta(days=k) for k in range(fit.p50.shape[1])], {})


def _check_fit(Y: np.ndarray, horizon: int = 30, **kw: int) -> fc.FitResult:
    fit = fc.fit_and_forecast(Y, horizon, **kw)
    for a in (fit.p10, fit.p50, fit.p90):
        assert a.shape == (Y.shape[0], horizon) and np.isfinite(a).all()
    assert (fit.p10 >= 0).all() and (fit.p10 <= fit.p50 + 1e-9).all() and (fit.p50 <= fit.p90 + 1e-9).all()
    # everything that is stored or returned must be strict JSON (no NaN / inf)
    rows = fc.eval_rows("R1", _bundle(Y, fit))
    json.dumps(rows, allow_nan=False)
    json.dumps(fc.eval_summary(fit), allow_nan=False, default=float)
    return fit


@pytest.mark.parametrize("T", [0, 1, 5, 27, 41, 42, 43, 60])
def test_short_and_all_zero_histories_give_finite_ordered_json_safe_output(T: int) -> None:
    rng = np.random.default_rng(T)
    Y = np.vstack([np.zeros(T), rng.poisson(4.0, T), (rng.random(T) < 0.2) * 3.0]).astype(float)
    fit = _check_fit(Y)
    assert fit.family[0] == "zero" and (fit.p90[0] == 0).all()


def test_degenerate_series_constant_huge_new_and_single_spike() -> None:
    T = 180
    Y = np.zeros((6, T))
    Y[0] = 5.0  # constant: zero errors, zero DM variance
    Y[1] = 1e7 + (np.arange(T) % 7) * 1e5  # huge values
    Y[2, -3:] = [4.0, 0.0, 6.0]  # new medicine: demand only inside the last fold (scale undefined)
    Y[3, 90] = 50.0  # a single spike in the middle
    Y[4, -1] = 1.0  # one unit yesterday
    Y[5] = 0.5  # fractional constant
    fit = _check_fit(Y, 60)
    assert np.allclose(fit.p50[0], 5.0) and np.allclose(fit.p10[0], 5.0) and np.allclose(fit.p90[0], 5.0)
    # a constant series is forecast perfectly: zero loss, DM undefined -> p = 0.5 (no evidence)
    assert float(fit.ev["after"]["pinball_mean"][0]) == 0.0 and float(fit.ev["dm_p"][0]) == 0.5
    rows = fc.eval_rows("R1", _bundle(Y, fit))
    assert rows[2]["details"]["scaled_pinball"] is None  # no scale before the first fold -> None, not NaN


def test_nested_evaluation_does_not_peek_at_later_folds() -> None:
    """Fold k's nested score (choice made on folds < k) must not change when data after fold k changes."""
    rng = np.random.default_rng(31)
    t = np.arange(180)
    week = 1.0 + 0.4 * np.sin(2 * np.pi * t / 7)
    Y = np.vstack([rng.poisson(12 * week, (8, 180)), (rng.random((8, 180)) < 0.2) * rng.integers(1, 4, (8, 180))])
    Y = Y.astype(float)
    base = fc.fit_and_forecast(Y, 30)
    o = base.ev["fold_origins"]
    Y2 = Y.copy()
    Y2[:, o[3] :] = Y2[:, o[3] :] * 2.0 + 5.0  # change only the last fold's data
    alt = fc.fit_and_forecast(Y2, 30)
    # per-fold losses of folds 0..2 identical for every candidate (so the choices for folds 1..3 are identical)
    for key in ("cand_lo", "cand_mid", "cand_hi"):
        assert np.array_equal(base.ev[key][:, :, :3], alt.ev[key][:, :, :3])
    # the calibration groups and scale used by the folds come from data before the first fold
    assert np.array_equal(base.ev["class_bt"], alt.ev["class_bt"])
    assert np.allclose(base.ev["scale"], alt.ev["scale"], equal_nan=True)


def test_scoring_rule_identities() -> None:
    rng = np.random.default_rng(4)
    y = rng.poisson(3.0, 5000).astype(float)
    # pinball is a proper scoring rule: the true quantile minimises the expected loss over a grid
    grid = np.arange(0, 9, 1.0)
    for tau in (0.1, 0.5, 0.9):
        best = grid[int(np.argmin([pinball(y, q, tau).mean() for q in grid]))]
        assert best == np.quantile(y, tau, method="inverted_cdf")
    # CRPS approximation of a degenerate forecast is the absolute error, element-wise
    x = rng.normal(3.0, 1.0, 5000)
    assert np.allclose(crps_from_quantiles(y, x, x, x), np.abs(y - x))
    # quantile_scores means agree with the element-wise definitions
    p10, p50, p90 = x - 1.0, x, x + 1.5
    qs = quantile_scores(y, p10, p50, p90)
    assert np.isclose(
        qs["pinball_mean"], (pinball(y, p10, 0.1) + pinball(y, p50, 0.5) + pinball(y, p90, 0.9)).mean() / 3
    )
    assert np.isclose(qs["coverage_p90"], np.mean(y <= p90))


def test_conformal_offset_attains_coverage_out_of_sample() -> None:
    """Split-conformal guarantee: offset from n calibration scores covers a fresh score with prob >= tau."""
    rng = np.random.default_rng(12)
    hits90, hits10 = [], []
    for _ in range(4000):
        s = rng.standard_t(3, 41)
        d90 = ev_mod.conformal_offset(s[:40], 0.9, 30)
        d10 = ev_mod.conformal_offset(s[:40], 0.1, 30)
        hits90.append(s[40] <= d90)
        hits10.append(s[40] <= d10)
    assert np.mean(hits90) >= 0.9 - 0.015  # exact: ceil(41 * 0.9) / 41 = 0.927
    assert np.mean(hits10) <= 0.1 + 0.015  # exact: floor(41 * 0.1) / 41 = 0.098


def test_dm_statistic_is_antisymmetric_and_finite_for_ties() -> None:
    rng = np.random.default_rng(2)
    d = rng.normal(0.2, 1.0, (50, 56))
    s1, p1 = diebold_mariano(d, 14)
    s2, p2 = diebold_mariano(-d, 14)
    assert np.allclose(s1, -s2) and np.allclose(p1 + p2, 1.0, atol=1e-9)
    s0, p0 = diebold_mariano(np.zeros((3, 56)), 14)
    assert np.all(s0 == 0) and np.all(p0 == 0.5)


def test_walk_forward_production_bands_are_calibrated_out_of_sample() -> None:
    """Refit the whole production pipeline (selection + calibration) at successive cutoffs and score the next
    14 days, which the fit never saw: the production P10 / P90 must hold their nominal coverage."""
    rng = np.random.default_rng(17)
    S, T = 120, 236
    t = np.arange(T)
    week = 1.0 + 0.35 * np.array([0.9, 0.6, 0.2, 0.0, -0.3, -0.6, -0.8])[t % 7]
    Y = rng.negative_binomial(5, 5 / (5 + 15 * week), (S, T)).astype(float)  # NB(mean 15 x weekday, size 5)
    hits10, hits90 = [], []
    for c in (T - 56, T - 42, T - 28, T - 14):
        fit = fc.fit_and_forecast(Y[:, c - 180 : c], 14)
        act = Y[:, c : c + 14]
        hits10.append(act <= fit.p10 + 1e-9)
        hits90.append(act <= fit.p90 + 1e-9)
    c10, c90 = float(np.mean(hits10)), float(np.mean(hits90))
    assert abs(c10 - 0.1) < 0.04, c10
    assert abs(c90 - 0.9) < 0.04, c90


def test_selection_is_stable_across_refits_on_stationary_intermittent_demand() -> None:
    """Croston-SBA and TSB are equally good on stationary intermittent demand: refitting 14 days later must not
    flip the selected model for many series (the 5 % margin applies to TSB vs Croston-SBA as well)."""
    rng = np.random.default_rng(23)
    S, T = 60, 194
    Y = ((rng.random((S, T)) < 0.25) * rng.integers(1, 4, (S, T))).astype(float)
    a = fc.fit_and_forecast(Y[:, : T - 14], 14).family
    b = fc.fit_and_forecast(Y, 14).family
    assert set(a) | set(b) <= {"croston", "tsb"}
    assert float(np.mean(a != b)) < 0.15, float(np.mean(a != b))


def test_tsb_still_wins_when_clearly_better_obsolescence() -> None:
    """Demand that stops (obsolescence): TSB decays towards 0, Croston-SBA does not, so TSB clears the margin."""
    rng = np.random.default_rng(29)
    S, T = 10, 180
    Y = ((rng.random((S, T)) < 0.3) * rng.integers(1, 4, (S, T))).astype(float)
    Y[:, 110:] = 0.0  # no demand in the last 70 days
    fit = fc.fit_and_forecast(Y, 14)
    assert set(fit.demand_class) <= {"INTERMITTENT", "LUMPY"}
    assert list(fit.family) == ["tsb"] * S
