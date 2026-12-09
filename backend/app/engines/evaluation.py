"""Probabilistic forecast evaluation: proper scoring rules, calibration and conformal offsets.

Pure numpy, vectorised, no DB access. Used by app.engines.forecast (rolling-origin backtest, model
selection, calibration) and by the tests. Notation: y = actual demand, q = predicted tau-quantile.

  pinball (quantile) loss   QS_tau(y, q) = max(tau * (y - q), (tau - 1) * (y - q))
  CRPS (approximation)      CRPS(F, y) = 2 * integral_0^1 QS_tau(y, F^-1(tau)) dtau  (Laio & Tamea 2007)
                            ~= (2 / K) * sum_k QS_tau_k(y, q(tau_k)),  tau_k = 0.1, 0.2, ..., 0.9 (K = 9),
                            q(tau) piecewise-linear through (0.1, P10), (0.5, P50), (0.9, P90).
                            i.e. twice the mean quantile score over tau in [0.1, 0.9]. Exact for a point
                            forecast (P10 = P50 = P90 = x gives |y - x|, the MAE). The tails beyond P10 / P90
                            are not represented; because tail quantile scores are smaller than central ones,
                            the rule over-estimates a Gaussian forecast's CRPS by about 10 % (measured:
                            4.95 vs exact 4.51 for N(50, 8^2), 200 000 draws; test_evaluation.py).
  coverage                  share of actuals <= q (ideal: tau)
  mid coverage              share of actuals < q plus half the share equal to q: the expected
                            randomised-PIT coverage for count data with ties (Czado, Gneiting & Held 2009)
  FVA %                     forecast value added = 100 * (1 - loss_model / loss_naive)
  Diebold-Mariano           d_t = loss_naive_t - loss_model_t; DM = mean(d) / sqrt(HAC var / n) with Newey-West
                            (Bartlett) weights up to lag h - 1 and the Harvey-Leybourne-Newbold small-sample
                            factor sqrt((n + 1 - 2h + h(h - 1)/n) / n); one-sided p-value from Student t(n - 1)
                            (Wallace 1959 normal transform; max abs error 4e-6 at 55 df, 3e-4 at 5 df; no scipy
                            import in the forecast step)
  conformal offset          one-sided split-conformal quantile of the scores s = y - q_base: the
                            ceil((n+1) tau)-th smallest score for tau >= 0.5, the floor((n+1) tau)-th for
                            tau < 0.5 (both conservative for the central interval).
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

QUANTILES = (0.1, 0.5, 0.9)
CRPS_TAUS = tuple(round(0.1 * k, 1) for k in range(1, 10))
EPS = 1e-9


def pinball(y: np.ndarray | float, q: np.ndarray | float, tau: float) -> np.ndarray:
    """Element-wise quantile (pinball) loss of the tau-quantile forecast q for actual y."""
    d = np.asarray(y, dtype=float) - np.asarray(q, dtype=float)
    return np.maximum(tau * d, (tau - 1.0) * d)


def interp_quantile(p10: np.ndarray, p50: np.ndarray, p90: np.ndarray, tau: float) -> np.ndarray:
    """Piecewise-linear quantile function through (0.1, P10), (0.5, P50), (0.9, P90), for 0.1 <= tau <= 0.9."""
    if tau <= 0.5:
        w = (tau - 0.1) / 0.4
        return np.asarray(p10) + w * (np.asarray(p50) - np.asarray(p10))
    w = (tau - 0.5) / 0.4
    return np.asarray(p50) + w * (np.asarray(p90) - np.asarray(p50))


def crps_from_quantiles(y: np.ndarray, p10: np.ndarray, p50: np.ndarray, p90: np.ndarray) -> np.ndarray:
    """Element-wise CRPS approximation from three quantiles (see module docstring)."""
    total = np.zeros(np.broadcast(np.asarray(y), np.asarray(p10)).shape)
    for tau in CRPS_TAUS:
        total = total + pinball(y, interp_quantile(p10, p50, p90, tau), tau)
    return 2.0 * total / len(CRPS_TAUS)


def coverage(y: np.ndarray, q: np.ndarray, axis: int | tuple[int, ...] | None = None) -> Any:
    """Share of actuals <= q (ideal: the nominal quantile level): an array, or a numpy scalar when axis=None."""
    return np.mean(np.asarray(y) <= np.asarray(q) + EPS, axis=axis)


def mid_coverage(y: np.ndarray, q: np.ndarray, axis: int | tuple[int, ...] | None = None) -> np.ndarray:
    """Share of actuals < q plus half the share equal to q (randomised-PIT coverage for counts)."""
    y = np.asarray(y, dtype=float)
    q = np.asarray(q, dtype=float)
    below = y < q - EPS
    tie = np.abs(y - q) <= EPS
    return np.mean(below + 0.5 * tie, axis=axis)


def fva_pct(loss_model: np.ndarray | float, loss_naive: np.ndarray | float) -> np.ndarray:
    """Forecast value added (%) of a model over the naive benchmark; NaN when the naive loss is 0."""
    lm = np.asarray(loss_model, dtype=float)
    ln = np.asarray(loss_naive, dtype=float)
    safe = np.where(ln > 0, ln, 1.0)
    return np.where(ln > 0, 100.0 * (1.0 - lm / safe), np.nan)


def conformal_offset(scores: np.ndarray, tau: float, min_n: int = 1) -> float:
    """One-sided split-conformal offset: adding it to the base tau-quantile targets coverage tau."""
    s = np.asarray(scores, dtype=float).ravel()
    s = np.sort(s[np.isfinite(s)])
    n = s.size
    if n < max(1, min_n):
        return 0.0
    k = math.ceil((n + 1) * tau) if tau >= 0.5 else math.floor((n + 1) * tau)
    k = min(max(k, 1), n)
    return float(s[k - 1])


def quantile_scores(y: np.ndarray, p10: np.ndarray, p50: np.ndarray, p90: np.ndarray,
                    axis: int | tuple[int, ...] | None = None) -> dict[str, np.ndarray]:
    """Pinball losses at P10/P50/P90, their mean, the CRPS approximation and coverages, averaged over axis."""
    y = np.asarray(y, dtype=float)
    l10 = pinball(y, p10, 0.1).mean(axis=axis)
    l50 = pinball(y, p50, 0.5).mean(axis=axis)
    l90 = pinball(y, p90, 0.9).mean(axis=axis)
    return {
        "pinball_p10": l10, "pinball_p50": l50, "pinball_p90": l90,
        "pinball_mean": (l10 + l50 + l90) / 3.0,
        "crps": crps_from_quantiles(y, p10, p50, p90).mean(axis=axis),
        "coverage_p10": coverage(y, p10, axis), "coverage_p50": coverage(y, p50, axis),
        "coverage_p90": coverage(y, p90, axis),
        "mid_p10": mid_coverage(y, p10, axis), "mid_p50": mid_coverage(y, p50, axis),
        "mid_p90": mid_coverage(y, p90, axis),
    }


def diebold_mariano(d: np.ndarray, h: int) -> tuple[np.ndarray, np.ndarray]:
    """One-sided Diebold-Mariano test per row of d (S, n), H1: mean(d) > 0 (the model beats the benchmark).

    d = loss_benchmark - loss_model per period (chronological). Returns (statistic, p-value) arrays; rows with
    zero variance get statistic 0 and p-value 0.5 (no evidence either way).
    """
    d = np.atleast_2d(np.asarray(d, dtype=float))
    S, n = d.shape
    if n < 3:
        return np.zeros(S), np.full(S, 0.5)
    lag = max(0, min(int(h) - 1, n - 2))
    mean = d.mean(axis=1)
    u = d - mean[:, None]
    var = (u * u).sum(axis=1) / n
    for k in range(1, lag + 1):
        var = var + 2.0 * (1.0 - k / (lag + 1)) * (u[:, k:] * u[:, :-k]).sum(axis=1) / n
    ok = var > 1e-12
    stat = np.where(ok, mean / np.sqrt(np.where(ok, var, 1.0) / n), 0.0)
    hh = lag + 1
    stat = stat * np.sqrt(max((n + 1 - 2 * hh + hh * (hh - 1) / n) / n, 1e-12))
    p = np.where(ok, t_sf(stat, n - 1), 0.5)
    return stat, p


def t_sf(t: np.ndarray | float, df: int) -> np.ndarray:
    """Student-t survival function P(T > t) via Wallace's (1959) normal approximation (pure numpy)."""
    t = np.asarray(t, dtype=float)
    z = np.sign(t) * np.sqrt(df * np.log1p(t * t / df)) * (8.0 * df + 1.0) / (8.0 * df + 3.0)
    return 0.5 * np.vectorize(math.erfc, otypes=[float])(z / math.sqrt(2.0))
