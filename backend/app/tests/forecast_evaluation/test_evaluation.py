"""Scoring rules of app.engines.evaluation against hand-computed values and closed forms."""

from __future__ import annotations

import math

import numpy as np
import pytest

from app.engines.evaluation import (
    conformal_offset,
    coverage,
    crps_from_quantiles,
    diebold_mariano,
    fva_pct,
    interp_quantile,
    mid_coverage,
    pinball,
    quantile_scores,
    t_sf,
)


@pytest.mark.parametrize(
    ("y", "q", "tau", "expected"),
    [
        (10.0, 8.0, 0.9, 1.8),  # under-forecast: tau * (y - q)
        (10.0, 8.0, 0.1, 0.2),
        (5.0, 8.0, 0.9, 0.3),  # over-forecast: (1 - tau) * (q - y)
        (5.0, 8.0, 0.1, 2.7),
        (5.0, 8.0, 0.5, 1.5),  # half the absolute error
        (7.0, 7.0, 0.9, 0.0),
    ],
)
def test_pinball_hand_computed(y: float, q: float, tau: float, expected: float) -> None:
    assert float(pinball(y, q, tau)) == pytest.approx(expected)


def test_pinball_vectorised_and_mean_matches_hand_sum() -> None:
    y = np.array([0.0, 3.0, 10.0, 4.0])
    q = np.array([1.0, 1.0, 6.0, 4.0])
    # tau 0.9: 0.1*1, 0.9*2, 0.9*4, 0 -> 0.1 + 1.8 + 3.6 + 0 = 5.5
    assert float(pinball(y, q, 0.9).sum()) == pytest.approx(5.5)
    s = quantile_scores(y, q - 1, q, q + 1)
    assert set(s) >= {"pinball_p10", "pinball_p50", "pinball_p90", "pinball_mean", "crps", "coverage_p90", "mid_p90"}
    assert float(s["pinball_mean"]) == pytest.approx(
        (float(s["pinball_p10"]) + float(s["pinball_p50"]) + float(s["pinball_p90"])) / 3
    )


def test_crps_of_a_point_forecast_is_the_absolute_error() -> None:
    y = np.array([0.0, 2.0, 9.5, 4.0])
    x = np.array([1.0, 2.0, 6.0, 7.5])
    assert np.allclose(crps_from_quantiles(y, x, x, x), np.abs(y - x))


def test_crps_approximation_against_closed_form_gaussian() -> None:
    from scipy.stats import norm

    mu, sd = 50.0, 8.0
    q10, q50, q90 = norm.ppf([0.1, 0.5, 0.9], mu, sd)
    y = np.random.default_rng(1).normal(mu, sd, 100_000)
    z = (y - mu) / sd
    exact = sd * (z * (2 * norm.cdf(z) - 1) + 2 * norm.pdf(z) - 1 / math.sqrt(math.pi))
    approx = crps_from_quantiles(y, np.full_like(y, q10), np.full_like(y, q50), np.full_like(y, q90))
    ratio = float(approx.mean() / exact.mean())
    assert 1.0 < ratio < 1.15  # documented: ~ +10 % (tails beyond P10/P90 are not represented)


def test_interp_quantile_hits_the_knots() -> None:
    assert float(interp_quantile(1.0, 3.0, 7.0, 0.1)) == pytest.approx(1.0)
    assert float(interp_quantile(1.0, 3.0, 7.0, 0.5)) == pytest.approx(3.0)
    assert float(interp_quantile(1.0, 3.0, 7.0, 0.9)) == pytest.approx(7.0)
    assert float(interp_quantile(1.0, 3.0, 7.0, 0.7)) == pytest.approx(5.0)


def test_coverage_and_mid_coverage_with_ties() -> None:
    y = np.array([0.0, 0.0, 0.0, 1.0, 2.0, 5.0])
    q = np.zeros(6)
    assert float(coverage(y, q)) == pytest.approx(0.5)  # three zeros <= 0
    assert float(mid_coverage(y, q)) == pytest.approx(0.25)  # ties count half
    assert float(coverage(y, np.full(6, 10.0))) == 1.0


def test_conformal_offset_finite_sample_order_statistics() -> None:
    s = np.arange(1, 100, dtype=float)  # n = 99
    assert conformal_offset(s, 0.9) == 90.0  # ceil(100 * 0.9) = 90th smallest
    assert conformal_offset(s, 0.1) == 10.0  # floor(100 * 0.1) = 10th smallest
    assert conformal_offset(np.array([np.nan, np.inf]), 0.9) == 0.0
    assert conformal_offset(s[:10], 0.9, min_n=30) == 0.0  # too few scores: no adjustment


def test_fva_sign_and_undefined() -> None:
    assert float(fva_pct(0.8, 1.0)) == pytest.approx(20.0)
    assert float(fva_pct(1.2, 1.0)) == pytest.approx(-20.0)
    assert np.isnan(fva_pct(0.5, 0.0))


def test_diebold_mariano_detects_a_real_difference_only() -> None:
    rng = np.random.default_rng(0)
    d = np.vstack([rng.normal(0.5, 1.0, 200), rng.normal(0.0, 1.0, 200), np.zeros(200)])
    _, p = diebold_mariano(d, h=1)
    assert p[0] < 0.001  # the model is clearly better
    assert p[1] > 0.05  # no real difference
    assert p[2] == 0.5  # identical losses: no evidence either way


def test_diebold_mariano_size_with_overlapping_horizons() -> None:
    """MA(13) loss differentials (14-day windows), n = 56, no true difference: HAC + HLN keeps the false-positive
    rate far below the i.i.d. formula (measured 0.113 vs 0.336 at nominal 0.05; small-sample oversizing remains)."""
    rng = np.random.default_rng(1)
    e = rng.normal(size=(4000, 56 + 13))
    d = np.stack([e[:, k : k + 56] for k in range(14)]).sum(axis=0)
    _, p_hac = diebold_mariano(d, h=14)
    _, p_iid = diebold_mariano(d, h=1)
    assert float((p_hac < 0.05).mean()) < 0.15
    assert float((p_iid < 0.05).mean()) > 2 * float((p_hac < 0.05).mean())


def test_t_survival_approximation_matches_scipy() -> None:
    from scipy import stats

    ts = np.linspace(-6.0, 6.0, 121)
    for df in (5, 10, 55, 200):
        assert np.abs(t_sf(ts, df) - stats.t.sf(ts, df)).max() < (5e-4 if df < 10 else 1e-4)
