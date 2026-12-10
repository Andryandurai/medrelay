"""Forecast engine: classification, accuracy on simple series, quantile bands."""

from __future__ import annotations

import numpy as np

from app.engines.forecast import classify, fit_and_forecast


def test_classification_smooth_vs_intermittent() -> None:
    rng = np.random.default_rng(1)
    smooth = rng.poisson(20.0, 180)
    intermittent = (rng.random(180) < 0.15) * 4  # many zero days, constant size
    lumpy = (rng.random(180) < 0.15) * rng.geometric(0.1, 180)  # many zero days, variable size
    erratic = rng.choice([1, 5, 40], size=180)  # demand every day, very variable size
    cls, adi, cv2 = classify(np.vstack([smooth, intermittent, lumpy, erratic]).astype(float))
    assert list(cls) == ["SMOOTH", "INTERMITTENT", "LUMPY", "ERRATIC"]
    assert adi[0] < 1.32 < adi[1]
    assert cv2[1] < 0.49 < cv2[2]


def test_constant_rate_series_p50_near_rate_and_finite_mase() -> None:
    rng = np.random.default_rng(2)
    rate = 6.0
    Y = rng.poisson(rate, (3, 180)).astype(float)
    fit = fit_and_forecast(Y, horizon=60, folds=4, bt_h=14)
    assert fit.p50.shape == (3, 60)
    assert np.all(np.abs(fit.p50.mean(axis=1) - rate) < 0.25 * rate)
    assert np.all(np.isfinite(fit.mase))
    assert np.all(fit.mase < 1.5)
    # bands are ordered and non-negative
    assert np.all(fit.p10 >= 0)
    assert np.all(fit.p10 <= fit.p50 + 1e-9)
    assert np.all(fit.p50 <= fit.p90 + 1e-9)
    # coverage of the P90 band is a proportion
    assert np.all((fit.p90_coverage >= 0) & (fit.p90_coverage <= 1))


def test_intermittent_series_uses_croston_or_tsb() -> None:
    rng = np.random.default_rng(3)
    Y = ((rng.random((2, 180)) < 0.2) * 3).astype(float)
    fit = fit_and_forecast(Y, horizon=30)
    assert set(fit.family) <= {"croston", "tsb"}
    assert np.all(np.abs(fit.p50.mean(axis=1) - 0.6) < 0.35)


def test_constant_series_constant_forecast_and_zero_series() -> None:
    Y = np.vstack([np.full(180, 4.0), np.zeros(180)])
    fit = fit_and_forecast(Y, horizon=60)
    assert np.allclose(fit.p50[0], 4.0, atol=0.05)
    assert np.allclose(fit.p50[1], 0.0) and np.allclose(fit.p90[1], 0.0)
    assert fit.family[1] == "zero"


def test_band_widens_with_horizon() -> None:
    rng = np.random.default_rng(4)
    Y = rng.poisson(10.0, (1, 180)).astype(float)
    fit = fit_and_forecast(Y, horizon=60)
    width = fit.p90[0] - fit.p10[0]
    assert width[-1] >= width[0]
