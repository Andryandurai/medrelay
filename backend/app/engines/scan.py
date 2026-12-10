"""Outbreak detection: baseline, space-time scan, CUSUM / EWMA, evaluation.

All detectors work on facility x therapeutic-group daily demand (summed over the group's medicines)
and share one prospective baseline, so the comparison between methods is about the detector only.

Baseline (per row, day t; uses data strictly before t - GUARD_DAYS, so a 7-day window under test
never contaminates its own expectation):
    w_d(t)  weekday factor = mean demand on weekday d / mean of the 7 weekday means (expanding window)
    L(t)    level = mean over the LEVEL_DAYS days before t - GUARD_DAYS of x_u / w_{dow u}(t)
    g(t)    pooled seasonal trend = median over the group's facilities of ln(L(t) / L_prev(t)), where
            L_prev is the level of the 28 days before the level window; projected 21.5 days ahead:
            trend = exp(g * 21.5 / 28), clipped to [0.7, 1.5] (pooling keeps a local outbreak out)
    B(t)    = L(t) * w_{dow t}(t) * trend(t)                        (expected count)
    phi(t)  overdispersion = median over DISP_DAYS of the Pearson residuals (x_u - B_u)^2 / B_u,
            divided by 0.4549 (median of chi2_1), clipped to [1, 100]. The median keeps past
            outbreaks from inflating phi; using our own one-step residuals makes phi include the
            baseline's estimation error and seasonal drift, not just sampling noise. A cell is valid
            only once phi has >= PHI_MIN_RESIDUALS past residuals (no later estimate is back-filled
            into earlier days), so detection starts WARMUP_DAYS + GUARD_DAYS + 14 = 84 days in.
    gaps    with an `observed` mask, unreported days (internal reporting gaps) are missing, not zero:
            left out of the weekday means, level and trend, never tested; a cell needs >= 14 reported
            days in its level window. With every day reported this is exactly the plain computation.

Space-time scan (Kulldorff 2001 prospective scan with expected counts, i.e. the expectation-based
Poisson form of Neill et al. 2005), per group and day t:
    zones   circles centred on each non-warehouse facility, growing by nearest neighbour while the
            radius stays <= RADIUS_KM (single facilities included);
    windows the last w days ending on t, w = 2..7;
    C, E    quasi-Poisson scaled sums: sum x/phi and sum B/phi over the zone's cells;
    LLR     = C ln(C/E) - (C - E) if C > E else 0;  lambda(t) = max over zones and windows.
Significance: R = 199 Monte Carlo replications of the whole history under the null
x ~ NegBin(mean B, variance phi * B) (gamma-Poisson), scanned exactly like the data.
The null replicates also re-estimate the baseline from the simulated counts (same estimator), so
the baseline's own, day-to-day correlated estimation error is part of the null.
p_mc = (1 + #{lambda_r >= lambda}) / (R + 1) (resolution 1/200); p_gumbel fits a Gumbel law to the
R null maxima (reported; it was anti-conservative on null data, ~0.15 at alpha 0.05);
p_pooled pools the null maxima of the trailing days [t - POOL_DAYS, t] (31 x 199 draws, resolution
~1/6000). Only past and current days are pooled: a later day's null depends on data after t, so a
centred pool would leak the future into the historical evaluation (and differ from the live run).
A day alarms when p_pooled < 1 / RECURRENCE_DAYS and the cluster's relative risk >= MIN_RR.
Alarms are merged into signals (same group, overlapping facilities, gap <= 7 days). Syndrome
attribution: a group-g signal is dropped when the other outbreak group is at least as elevated
(O/E, same facilities, same 7-day window) and >= MIN_RR (e.g. ORS rising inside a fever outbreak).

CUSUM / EWMA (per facility x group) on standardised residuals z = (x - B) / sqrt(phi B):
    (thresholds: see calibrate_h; the Gaussian formulas below are the starting point of the search)
    CUSUM  S_t = max(0, S_{t-1} + z_t - k), alarm S_t > h, reset; h from Siegmund's approximation
           ARL0 = (exp(2k h') - 2k h' - 1) / (2k^2), h' = h + 1.166, for a target ARL0.
    EWMA   E_t = max(0, (1 - lam) E_{t-1} + lam z_t), alarm E_t > h; h solved for the same ARL0
           with the Brook-Evans Markov-chain approximation (N(0,1) residuals).
Residuals of small negative-binomial counts are right-skewed, so the Gaussian thresholds alarm far
too often; h is therefore calibrated by parametric bootstrap: simulate the fitted NB null, run the
detector over a grid of h and keep the smallest h whose network-wide false-alarm rate is
<= TARGET_FA_PER_30D alarms per 30 days.

Evaluation (all methods, full loaded history after warm-up) against outbreak_events: a signal
matches an event with the same group, a shared facility and a first-alarm date within
[start, end + MATCH_GRACE_DAYS]. precision = matched signals / signals, recall = detected events
/ events, F1, median detection lag (first matching signal date - event start), false alarms per
30 evaluated days.
"""

from __future__ import annotations

import math
import warnings
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import lru_cache
from typing import Any

import numpy as np

from app.engines.geo import haversine_km

GUARD_DAYS = 7
LEVEL_DAYS = 28
DISP_DAYS = 84
WARMUP_DAYS = GUARD_DAYS + 56  # weekday factors and the trend need >= 8 weeks of history
TREND_SPAN = GUARD_DAYS + LEVEL_DAYS / 2 + 0.5  # level-window centre -> evaluated day
CHI2_1_MEDIAN = 0.45493642311957283
PHI_MAX = 100.0
RADIUS_KM = 15.0
WINDOWS = (2, 3, 4, 5, 6, 7)
N_REPLICATIONS = 199
ALPHA = 0.05
RECURRENCE_DAYS = 365.0  # one false alarm per group-year when the null holds (a-priori choice)
MERGE_GAP_DAYS = 7
POOL_DAYS = 30  # alarm p-value pools the null maxima of the trailing days [t-30, t] (prospective)
PHI_MIN_RESIDUALS = 14  # phi needs >= 14 past one-step residuals before a cell is tested
MIN_RR = 1.5  # high-rate clusters must have relative risk >= 1.5 (as SaTScan's RR restriction)
MATCH_GRACE_DAYS = 5
CUSUM_K = 0.5
EWMA_LAMBDA = 0.2
TARGET_FA_PER_30D = 0.5
EULER_GAMMA = 0.5772156649015329


# ------------------------------------------------------------------ baseline


@dataclass
class Baseline:
    """Prospective expected counts (N x T) with overdispersion and validity masks, shared by the detectors."""

    expected: np.ndarray  # (N, T) B
    phi: np.ndarray  # (N, T) overdispersion
    valid: np.ndarray  # (N, T) bool: enough history for a prospective baseline
    observed: np.ndarray | None = None  # (N, T) bool: reported days (None = every day), as used for B


def _pooled_trend(
    lr: np.ndarray, level: np.ndarray, pools: list[list[int]] | None, N: int, rep: np.ndarray | None
) -> np.ndarray:
    """Trend factor per row and day: exp of the pool's median log level ratio, clipped to [0.7, 1.5]."""
    trend = np.ones_like(level)
    for rows in pools if pools is not None else [list(range(N))]:
        if rows:
            if rep is None:
                g = np.median(lr[rows], axis=0) * (TREND_SPAN / LEVEL_DAYS)
            else:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", RuntimeWarning)
                    g = np.nan_to_num(np.nanmedian(lr[rows], axis=0), nan=0.0) * (TREND_SPAN / LEVEL_DAYS)
            trend[rows] = np.exp(np.clip(g, math.log(0.7), math.log(1.5)))[None, :]
    return trend


def baseline(
    X: np.ndarray,
    start: date,
    first_obs: np.ndarray | None = None,
    phi_from: int = 0,
    pools: list[list[int]] | None = None,
    with_phi: bool = True,
    observed: np.ndarray | None = None,
) -> Baseline:
    """Prospective baseline for every row of X (N, T); see the module docstring. phi is estimated for
    columns >= phi_from only (earlier columns reuse the first estimate) to save time.

    observed (N, T) bool marks reported days. An unreported day inside a series (an internal reporting
    gap) is missing, not zero demand: it is left out of the weekday means, the level and the trend, it is
    never tested, and a cell needs >= LEVEL_DAYS / 2 reported days in its level window (and in the
    previous window for the trend). Days before a row's first_obs keep the old treatment. When every day
    is reported the computation is exactly the observed=None one."""
    X = np.asarray(X, dtype=float)
    N, T = X.shape
    B = np.zeros((N, T))
    phi = np.ones((N, T))
    valid = np.zeros((N, T), dtype=bool)
    rep = None if observed is None else np.asarray(observed, dtype=bool)
    if rep is not None and first_obs is not None:
        rep = rep | (np.arange(T)[None, :] < np.asarray(first_obs)[:, None])
    if rep is not None and rep.all():
        rep = None
    if N == 0 or T <= WARMUP_DAYS:
        return Baseline(B, phi, valid, rep)
    dow = (np.arange(T) + start.weekday()) % 7
    M = np.stack([(dow == d).astype(float) for d in range(7)])  # (7, T)
    zero = np.zeros((N, 1))
    Xo = X if rep is None else np.where(rep, X, 0.0)
    cs = np.stack([np.concatenate([zero, np.cumsum(Xo * M[d], axis=1)], axis=1) for d in range(7)])  # (7, N, T+1)
    if rep is None:
        cn = np.stack([np.concatenate([[0.0], np.cumsum(M[d])]) for d in range(7)])[:, None, :]  # (7, 1, T+1)
    else:  # per-row counts of reported days
        cn = np.stack([np.concatenate([zero, np.cumsum(rep * M[d], axis=1)], axis=1) for d in range(7)])
    t = np.arange(WARMUP_DAYS, T)
    e = t - GUARD_DAYS  # history used: columns [0, e)
    wk_mean = cs[:, :, e] / np.maximum(cn[:, :, e], 1.0)  # (7, N, Tv)
    avg = wk_mean.mean(axis=0)  # (N, Tv)
    w = np.where(avg > 0, wk_mean / np.where(avg > 0, avg, 1.0), 1.0)  # (7, N, Tv)
    w = np.maximum(w, 0.05)
    win = cs[:, :, e] - cs[:, :, e - LEVEL_DAYS]  # per-weekday sums in the level window (7, N, Tv)
    prev_win = cs[:, :, e - LEVEL_DAYS] - cs[:, :, e - 2 * LEVEL_DAYS]
    if rep is None:
        n_lv = n_pv = np.full((N, t.size), float(LEVEL_DAYS))
    else:
        n_lv = (cn[:, :, e] - cn[:, :, e - LEVEL_DAYS]).sum(axis=0)
        n_pv = (cn[:, :, e - LEVEL_DAYS] - cn[:, :, e - 2 * LEVEL_DAYS]).sum(axis=0)
    level = (win / w).sum(axis=0) / (LEVEL_DAYS if rep is None else np.maximum(n_lv, 1.0))  # (N, Tv)
    w_today = w[dow[t], :, np.arange(t.size)].T  # (N, Tv)
    # pooled seasonal trend: median over the pool's rows of ln(level / level of the 28 days before),
    # projected from the level window's centre to t (TREND_SPAN days), clipped to [0.7, 1.5]
    prev = (prev_win / w).sum(axis=0) / (LEVEL_DAYS if rep is None else np.maximum(n_pv, 1.0))
    lr = np.log((level + 0.5) / (prev + 0.5))
    if rep is not None:
        lr = np.where((n_lv >= LEVEL_DAYS / 2) & (n_pv >= LEVEL_DAYS / 2), lr, np.nan)
    trend = _pooled_trend(lr, level, pools, N, rep)
    B[:, t] = level * w_today * trend
    valid[:, t] = True if rep is None else (rep[:, t] & (n_lv >= LEVEL_DAYS / 2))
    if first_obs is not None:
        valid &= (np.arange(T)[None, :] - WARMUP_DAYS) >= np.asarray(first_obs)[:, None]
    B = np.where(valid, B, 0.0)
    if not with_phi:
        return Baseline(B, phi, valid, rep)
    # overdispersion from our own one-step Pearson residuals (median, robust to past outbreaks):
    # phi(t) uses the residuals of days [t - GUARD - DISP, t - GUARD)
    pr = np.where(valid, (X - B) ** 2 / np.maximum(B, 0.5), np.nan)
    cols = np.arange(max(WARMUP_DAYS, phi_from), T)
    P = np.concatenate([np.full((N, DISP_DAYS), np.nan), pr], axis=1)
    win = np.lib.stride_tricks.sliding_window_view(P, DISP_DAYS, axis=1)[:, cols - GUARD_DAYS]  # (N, C, DISP)
    enough = (~np.isnan(win)).sum(axis=-1) >= PHI_MIN_RESIDUALS
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        med = np.nanmedian(np.where(enough[..., None], win, np.nan), axis=-1)
    est = np.clip(med / CHI2_1_MEDIAN, 1.0, PHI_MAX)
    for i in range(N):
        ok = np.flatnonzero(~np.isnan(est[i]))
        if ok.size:
            row = est[i].copy()
            row[: ok[0]] = row[ok[0]]  # placeholder only: these cells are made invalid below
            for j in range(ok[0] + 1, row.size):  # carry forward over gaps
                if np.isnan(row[j]):
                    row[j] = row[j - 1]
            phi[i, cols] = row
            phi[i, : cols[0]] = row[0]
            valid[i, cols[: ok[0]]] = False  # no past phi estimate yet: a later one would leak the future
        else:
            valid[i, cols] = False
    B = np.where(valid, B, 0.0)
    return Baseline(B, phi, valid, rep)


# ------------------------------------------------------------------ space-time scan


def build_zones(
    fac_ids: list[int], coords: dict[int, tuple[float, float]], radius_km: float = RADIUS_KM
) -> tuple[np.ndarray, list[tuple[int, float]]]:
    """Zone matrix (nz, F) and per zone (centre facility id, radius km). Circles centred on each
    facility, adding nearest neighbours while within radius_km; duplicate sets removed."""
    F = len(fac_ids)
    rows: list[np.ndarray] = []
    meta: list[tuple[int, float]] = []
    seen: set[frozenset[int]] = set()
    for c in range(F):
        lat, lon = coords[fac_ids[c]]
        d = [(haversine_km(lat, lon, *coords[fac_ids[j]]), fac_ids[j], j) for j in range(F)]
        d.sort()
        members: list[int] = []
        for dist, _fid, j in d:
            if dist > radius_km:
                break
            members.append(j)
            key = frozenset(members)
            if key in seen:
                continue
            seen.add(key)
            z = np.zeros(F)
            z[members] = 1.0
            rows.append(z)
            meta.append((fac_ids[c], round(dist, 2)))
    return (np.vstack(rows) if rows else np.zeros((0, F))), meta


def _window_sums(A: np.ndarray, w: int) -> np.ndarray:
    cs = np.cumsum(A, axis=-1)
    out = cs.copy()
    out[..., w:] = cs[..., w:] - cs[..., :-w]
    return out


def ebp_llr(C: np.ndarray, E: np.ndarray) -> np.ndarray:
    """Expectation-based Poisson log-likelihood ratio (0 when C <= E)."""
    Ep = np.maximum(E, 1e-9)
    Cp = np.maximum(C, 1e-12)
    return np.where(C > E, C * np.log(Cp / Ep) - (C - E), 0.0)


def scan_max(
    Xs: np.ndarray, Es: np.ndarray, Z: np.ndarray, windows: tuple[int, ...] = WINDOWS, track: bool = False
) -> tuple[np.ndarray, np.ndarray | None, np.ndarray | None]:
    """Max LLR over zones and windows for each day. Xs / Es: (..., F, T) scaled counts / expectations.
    Returns (lambda (..., T), argmax zone, argmax window) (argmax only when track)."""
    best: np.ndarray | None = None
    bz: Any = None
    bw: Any = None
    for w in windows:
        cx = _window_sums(Xs, w)
        ce = _window_sums(Es, w)
        llr = ebp_llr(Z @ cx, Z @ ce)  # (..., nz, T)
        m = llr.max(axis=-2)
        if best is None:
            best = m
            if track:
                bz = llr.argmax(axis=-2)
                bw = np.full(m.shape, w)
        else:
            better = m > best
            best = np.where(better, m, best)
            if track:
                bz = np.where(better, llr.argmax(axis=-2), bz)
                bw = np.where(better, w, bw)
    if best is None:  # windows is never empty (WINDOWS); explicit instead of assert (stripped under -O)
        raise ValueError("scan_max needs at least one window")
    return best, bz, bw


def null_replicates(rng: np.random.Generator, B: np.ndarray, phi: np.ndarray, R: int) -> np.ndarray:
    """R replicate count matrices under x ~ NegBin(mean B, var phi*B) (gamma-Poisson; Poisson when phi ~ 1)."""
    shape = np.where(phi > 1.01, B / np.maximum(phi - 1.0, 1e-9), 1.0)
    scale = np.where(phi > 1.01, phi - 1.0, 0.0)
    lam = np.where(
        phi > 1.01,
        rng.gamma(np.broadcast_to(shape, (R, *B.shape)), np.broadcast_to(scale, (R, *B.shape))),
        np.broadcast_to(B, (R, *B.shape)),
    )
    return rng.poisson(np.maximum(lam, 0.0)).astype(float)


def null_world(
    rng: np.random.Generator,
    X: np.ndarray,
    base: Baseline,
    R: int,
    start: date | None = None,
    pools: list[list[int]] | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """R null histories Y ~ NegBin(B, phi) AND their re-estimated baselines (same estimator as the
    data, including the same trend pools: rows of X, default all rows), so the null includes the
    baseline's own estimation error (auto-correlated over days).
    Returns (Y (R, N, T), B_Y (R, N, T)), both 0 where the data baseline is not valid."""
    N, T = X.shape
    Y = null_replicates(rng, base.expected, base.phi, R)
    Y = np.where(base.valid[None], Y, np.asarray(X, dtype=float)[None])  # warm-up days: the real data
    flat = Y.reshape(R * N, T)
    groups = pools if pools is not None else [list(range(N))]
    rpools = [[r * N + i for i in rows] for r in range(R) for rows in groups if rows]
    obs = None if base.observed is None else np.tile(base.observed, (R, 1))
    by = baseline(flat, start or date(2000, 1, 3), pools=rpools, with_phi=False, observed=obs).expected.reshape(R, N, T)
    by = np.where(base.valid[None], by, 0.0)
    return np.where(base.valid[None], Y, 0.0), by


def pooled_p_values(lam: np.ndarray, null_max: np.ndarray, days: int = POOL_DAYS) -> np.ndarray:
    """Prospective pooled Monte Carlo p-value: lam[j] (T,) against the null maxima (R, T) of the
    trailing days [j - days, j] only; later days are never pooled (their null depends on data after j)."""
    out = np.ones(lam.shape)
    for j in range(lam.size):
        pool = null_max[:, max(0, j - days) : j + 1]
        out[j] = (1.0 + float((pool >= lam[j] - 1e-12).sum())) / (pool.size + 1.0)
    return out


def gumbel_p(lam: np.ndarray, null_max: np.ndarray) -> np.ndarray:
    """Upper-tail p-value of lam under a Gumbel law fitted (moments) to null maxima (R, ...)."""
    mu_s = null_max.mean(axis=0)
    sd = null_max.std(axis=0, ddof=1)
    beta = sd * math.sqrt(6.0) / math.pi
    loc = mu_s - EULER_GAMMA * beta
    with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
        p = -np.expm1(-np.exp(-(lam - loc) / np.where(beta > 1e-12, beta, 1.0)))
    return np.where(beta > 1e-12, np.clip(p, 0.0, 1.0), np.where(lam > mu_s, 0.0, 1.0))


@dataclass
class ScanResult:
    """Daily space-time scan output: max log-likelihood ratio, p-values and the most likely cluster."""

    lam: np.ndarray  # (T,) observed max LLR (0 on non-evaluated days)
    p_mc: np.ndarray  # (T,)
    p_gumbel: np.ndarray  # (T,)
    zone: np.ndarray  # (T,) MLC zone index
    window: np.ndarray  # (T,) MLC window length
    observed: np.ndarray  # (T,) raw observed count in the MLC
    expected: np.ndarray  # (T,) raw expected count in the MLC
    evaluated: np.ndarray  # (T,) bool
    fac_ids: list[int] = field(default_factory=list)
    zones: np.ndarray = field(default_factory=lambda: np.zeros((0, 0)))
    zone_meta: list[tuple[int, float]] = field(default_factory=list)
    p_pooled: np.ndarray = field(default_factory=lambda: np.ones(0))  # (T,) alarm p-value


def space_time_scan(
    X: np.ndarray,
    base: Baseline,
    fac_ids: list[int],
    coords: dict[int, tuple[float, float]],
    rng: np.random.Generator,
    R: int = N_REPLICATIONS,
    radius_km: float = RADIUS_KM,
    t_from: int = 0,
    start: date | None = None,
) -> ScanResult:
    """Prospective scan of one group. X (F, T) counts of the group per facility (rows = fac_ids)."""
    F, T = X.shape
    Z, meta = build_zones(fac_ids, coords, radius_km)
    evaluated = np.asarray(base.valid.any(axis=0))
    evaluated[: max(t_from, 0)] = False
    zeros = np.zeros(T)
    if F == 0 or Z.shape[0] == 0 or not evaluated.any():
        return ScanResult(
            zeros,
            np.ones(T),
            np.ones(T),
            np.zeros(T, int),
            np.zeros(T, int),
            zeros,
            zeros,
            evaluated,
            fac_ids,
            Z,
            meta,
            np.ones(T),
        )
    t0 = int(np.flatnonzero(evaluated)[0])
    lo = max(0, t0 - max(WINDOWS))  # windows may reach back before t0
    Xv = np.where(base.valid, X, 0.0)[:, lo:]
    Bv = base.expected[:, lo:]
    ph = base.phi[:, lo:]
    lam, bz, bw = scan_max(Xv / ph, Bv / ph, Z, track=True)
    Yr, Br = null_world(rng, X, base, R, start)
    Yr, Br = Yr[:, :, lo:], Br[:, :, lo:]
    lam_r, _, _ = scan_max(Yr / ph[None], Br / ph[None], Z)
    sl = slice(t0 - lo, None)
    lam_e, lam_re = lam[sl], lam_r[:, sl]
    p_mc = (1.0 + (lam_re >= lam_e[None, :] - 1e-12).sum(axis=0)) / (R + 1.0)
    p_g = np.minimum(gumbel_p(lam_e, lam_re), 1.0)
    # pooled Monte Carlo p-value: null maxima of the trailing POOL_DAYS + 1 days (R x 31 draws) give a
    # resolution of ~1 / 6000 without a parametric tail assumption; this is the p-value we alarm on
    p_pool = pooled_p_values(lam_e, lam_re, POOL_DAYS)
    out_l, out_pm, out_pg, out_pp = zeros.copy(), np.ones(T), np.ones(T), np.ones(T)
    out_l[t0:], out_pm[t0:], out_pg[t0:], out_pp[t0:] = lam_e, p_mc, p_g, p_pool
    zone = np.zeros(T, int)
    win = np.zeros(T, int)
    if bz is None or bw is None:  # scan_max(track=True) always returns them
        raise ValueError("scan_max did not return the argmax zone / window")
    zone[t0:], win[t0:] = bz[sl], bw[sl]
    obs = np.zeros(T)
    exp_ = np.zeros(T)
    csx = np.concatenate([np.zeros((F, 1)), np.cumsum(np.where(base.valid, X, 0.0), axis=1)], axis=1)
    csb = np.concatenate([np.zeros((F, 1)), np.cumsum(base.expected, axis=1)], axis=1)
    for t in range(t0, T):
        m = Z[zone[t]] > 0
        a = max(0, t + 1 - win[t])
        obs[t] = float((csx[m, t + 1] - csx[m, a]).sum())
        exp_[t] = float((csb[m, t + 1] - csb[m, a]).sum())
    return ScanResult(out_l, out_pm, out_pg, zone, win, obs, exp_, evaluated, fac_ids, Z, meta, out_pp)


def scan_signals(res: ScanResult, group: str, start: date, p_alarm: float) -> list[dict[str, Any]]:
    """Merge alarm days (p_pooled < p_alarm and RR >= MIN_RR) into signals (same group, overlapping
    facilities, gap <= 7)."""
    out: list[dict[str, Any]] = []
    rr_ok = res.observed >= MIN_RR * np.maximum(res.expected, 1e-9)
    for t_alarm in np.flatnonzero(res.evaluated & (res.p_pooled < p_alarm) & rr_ok):
        t = int(t_alarm)
        members = sorted(res.fac_ids[j] for j in np.flatnonzero(res.zones[res.zone[t]] > 0))
        cur = next(
            (s for s in reversed(out) if set(s["facility_ids"]) & set(members) and t - s["_last"] <= MERGE_GAP_DAYS),
            None,
        )
        rr = res.observed[t] / res.expected[t] if res.expected[t] > 0 else None
        peak = {
            "facility_ids": members,
            "llr": float(res.lam[t]),
            "p_value": float(res.p_pooled[t]),
            "p_value_mc": float(res.p_mc[t]),
            "p_value_gumbel": float(res.p_gumbel[t]),
            "observed": float(res.observed[t]),
            "expected": float(res.expected[t]),
            "relative_risk": rr,
            "window_days": int(res.window[t]),
            "window_start": (start + timedelta(days=t - int(res.window[t]) + 1)).isoformat(),
            "window_end": (start + timedelta(days=t)).isoformat(),
            "centre_facility_id": res.zone_meta[res.zone[t]][0],
            "radius_km": res.zone_meta[res.zone[t]][1],
        }
        if cur is None:
            out.append(
                {
                    "group": group,
                    "date": start + timedelta(days=t),
                    "_first": t,
                    "_last": t,
                    "alarm_days": 1,
                    "facility_ids": members,
                    "first": peak,
                    "peak": peak,
                }
            )
        else:
            cur["_last"] = t
            cur["alarm_days"] += 1
            cur["facility_ids"] = sorted(set(cur["facility_ids"]) | set(members))
            if peak["llr"] > cur["peak"]["llr"]:
                cur["peak"] = peak
    for s in out:
        s["last_date"] = start + timedelta(days=s["_last"])
    return out


def attribute_groups(
    signals: list[dict[str, Any]], X: np.ndarray, B: np.ndarray, keys: list[tuple[int, str]], start: date
) -> list[dict[str, Any]]:
    """Syndrome attribution: drop a group-g signal when the OTHER outbreak group is at least as
    elevated (observed / expected) at the same facilities over the same onset window, e.g. ORS
    (diarrhoea group) rising inside a fever outbreak. The kept signal lists co-elevated groups. Only
    what is known on the first alarm day is used: the onset cluster's facilities (not the union with
    facilities from later merged alarm days)."""
    row = {k: r for r, k in enumerate(keys)}
    out: list[dict[str, Any]] = []
    for s in signals:
        t = (s["date"] - start).days
        a = max(0, t - WINDOWS[-1] + 1)
        facs = (s.get("first") or {}).get("facility_ids") or s["facility_ids"]
        own = [row[(f, s["group"])] for f in facs if (f, s["group"]) in row]
        e_own = float(B[own, a : t + 1].sum()) if own else 0.0
        rr_own = (
            float(X[own, a : t + 1].sum()) / e_own
            if e_own > 0
            else float(s.get("first", {}).get("relative_risk") or 0.0)
        )
        explained = None
        for other in {g for _f, g in keys} - {s["group"]}:
            rows = [row[(f, other)] for f in facs if (f, other) in row]
            if not rows:
                continue
            e = float(B[rows, a : t + 1].sum())
            rr_other = float(X[rows, a : t + 1].sum()) / e if e > 0 else 0.0
            if rr_other >= max(rr_own, MIN_RR):
                explained = other
            elif rr_other >= MIN_RR:
                s.setdefault("co_elevated_groups", []).append(other)
        if explained is None:
            out.append(s)
    return out


# ------------------------------------------------------------------ CUSUM / EWMA


def siegmund_arl(h: float, k: float = CUSUM_K) -> float:
    """Siegmund's approximation of the in-control average run length of a CUSUM with threshold h and slack k."""
    x = 2.0 * k * (h + 1.166)
    return (math.exp(x) - x - 1.0) / (2.0 * k * k)


@lru_cache(maxsize=64)
def cusum_h(arl0: float, k: float = CUSUM_K) -> float:
    """Decision interval h giving the target in-control ARL0 (Siegmund's approximation; bisection)."""
    lo, hi = 0.01, 50.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if siegmund_arl(mid, k) < arl0:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def ewma_arl(h: float, lam: float = EWMA_LAMBDA, m: int = 80) -> float:
    """In-control ARL of the one-sided EWMA max(0, (1-lam)E + lam z) > h with z ~ N(0, 1)
    (Brook-Evans Markov chain: an atom at 0 plus m cells on (0, h])."""
    from scipy.special import ndtr

    width = h / m
    centres = np.concatenate([[0.0], (np.arange(m) + 0.5) * width])
    edges = np.arange(m + 1) * width
    mean = (1.0 - lam) * centres[:, None]
    cdf = ndtr((edges[None, :] - mean) / lam)  # P(E' <= edge)
    Q = np.zeros((m + 1, m + 1))
    Q[:, 0] = cdf[:, 0]
    Q[:, 1:] = np.diff(cdf, axis=1)
    arl = np.linalg.solve(np.eye(m + 1) - Q, np.ones(m + 1))
    return float(arl[0])


@lru_cache(maxsize=64)
def ewma_h(arl0: float, lam: float = EWMA_LAMBDA) -> float:
    """EWMA threshold h giving the in-control average run length arl0 (bisection on ewma_arl)."""
    lo, hi = 0.01, 5.0
    for _ in range(30):
        mid = (lo + hi) / 2
        if ewma_arl(mid, lam) < arl0:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def calibrate_h(
    kind: str,
    X: np.ndarray,
    base: Baseline,
    rng: np.random.Generator,
    fa_per_30d: float,
    reps: int = 6,
    lam: float = EWMA_LAMBDA,
    k: float = CUSUM_K,
    start: date | None = None,
    pools: list[list[int]] | None = None,
) -> float:
    """Smallest threshold h whose network-wide false-alarm rate, measured by parametric bootstrap
    under the fitted negative-binomial null (B, phi), is <= fa_per_30d alarms per 30 days. pools: the
    trend pools the data baseline used (passed on to the null's baseline re-estimation)."""
    N, T = base.expected.shape
    days = base.valid.sum()
    if N == 0 or days == 0:
        return cusum_h(1440.0) if kind == "cusum" else ewma_h(1440.0)
    Y, BY = null_world(rng, X, base, reps, start, pools)  # (R, N, T); warm-up days keep the real data
    zr = np.where(base.valid[None], (Y - BY) / np.sqrt(np.maximum(base.phi[None] * BY, 0.25)), 0.0)
    zr = zr.reshape(reps * N, T)
    ref = cusum_h(30.0 * N / fa_per_30d) if kind == "cusum" else ewma_h(30.0 * N / fa_per_30d)
    grid = ref * np.linspace(0.8, 6.0, 27)
    zz = np.tile(zr, (grid.size, 1))
    hh = np.repeat(grid, reps * N)
    alarm, _ = cusum(zz, hh, k) if kind == "cusum" else ewma(zz, hh, lam)
    valid = np.tile(np.broadcast_to(base.valid[None], (reps, N, T)).reshape(reps * N, T), (grid.size, 1))
    per_h = (alarm & valid).reshape(grid.size, reps, N, T).sum(axis=(2, 3)).mean(axis=1)  # alarms per replicate
    rate = per_h * 30.0 / days * N  # network alarms per 30 days
    ok = np.flatnonzero(rate <= fa_per_30d)
    return float(grid[ok[0]]) if ok.size else float(grid[-1])


def standardised_residuals(X: np.ndarray, base: Baseline) -> np.ndarray:
    """(observed - expected) / sqrt(phi x expected) on valid cells, 0 elsewhere."""
    z = (X - base.expected) / np.sqrt(np.maximum(base.phi * base.expected, 0.25))
    return np.where(base.valid, z, 0.0)


def cusum(z: np.ndarray, h: float | np.ndarray, k: float = CUSUM_K) -> tuple[np.ndarray, np.ndarray]:
    """One-sided upper CUSUM per row with reset after an alarm. Returns (alarm (N, T) bool, S (N, T))."""
    N, T = z.shape
    S = np.zeros((N, T))
    alarm = np.zeros((N, T), dtype=bool)
    s = np.zeros(N)
    for t in range(T):
        s = np.maximum(0.0, s + z[:, t] - k)
        hit = s > h
        alarm[:, t] = hit
        S[:, t] = s
        s = np.where(hit, 0.0, s)
    return alarm, S


def ewma(z: np.ndarray, h: float | np.ndarray, lam: float = EWMA_LAMBDA) -> tuple[np.ndarray, np.ndarray]:
    """EWMA of the residuals per row with its alarms (statistic above h); returns (alarms, statistic)."""
    N, T = z.shape
    E = np.zeros((N, T))
    alarm = np.zeros((N, T), dtype=bool)
    e = np.zeros(N)
    for t in range(T):
        e = np.maximum(0.0, (1.0 - lam) * e + lam * z[:, t])
        hit = e > h
        alarm[:, t] = hit
        E[:, t] = e
        e = np.where(hit, 0.0, e)
    return alarm, E


def series_signals(
    alarm: np.ndarray,
    stat: np.ndarray,
    keys: list[tuple[int, str]],
    start: date,
    evaluated_from: int,
    method: str,
    X: np.ndarray | None = None,
    B: np.ndarray | None = None,
) -> list[dict[str, Any]]:
    """Per-row alarm episodes (gap <= MERGE_GAP_DAYS) as single-facility outbreak signals."""
    out: list[dict[str, Any]] = []
    for r, (fid, group) in enumerate(keys):
        cols = [int(c) for c in np.flatnonzero(alarm[r]) if c >= evaluated_from]
        cur: dict[str, Any] | None = None
        for c in cols:
            if cur is not None and c - cur["_last"] <= MERGE_GAP_DAYS:
                cur["_last"] = c
                cur["alarm_days"] += 1
                continue
            rr = None
            if X is not None and B is not None:
                a = max(0, c - 6)
                eb = float(B[r, a : c + 1].sum())
                rr = float(X[r, a : c + 1].sum()) / eb if eb > 0 else None
            cur = {
                "group": group,
                "date": start + timedelta(days=c),
                "_first": c,
                "_last": c,
                "alarm_days": 1,
                "facility_ids": [fid],
                "method": method,
                "statistic": round(float(stat[r, c]), 3),
                "first": {"relative_risk": rr},
            }
            out.append(cur)
    for s in out:
        s["last_date"] = start + timedelta(days=s["_last"])
    return out


# ------------------------------------------------------------------ evaluation


def evaluate_signals(
    signals: list[dict[str, Any]], events: list[Any], eval_start: date, eval_end: date
) -> dict[str, Any]:
    """precision / recall / F1 / median detection lag / false alarms per 30 days (see module doc)."""
    sigs = [s for s in signals if eval_start <= s["date"] <= eval_end]
    rel = [e for e in events if e.end_date >= eval_start and e.start_date <= eval_end]

    def match(s: dict[str, Any], e: Any) -> bool:
        return (
            s["group"] == e.therapeutic_group
            and e.start_date <= s["date"] <= e.end_date + timedelta(days=MATCH_GRACE_DAYS)
            and bool(set(s["facility_ids"]) & {int(x) for x in (e.facility_ids or [])})
        )

    tp = [s for s in sigs if any(match(s, e) for e in rel)]
    lags: list[int] = []
    per_event: list[dict[str, Any]] = []
    for e in rel:
        hits = [s for s in sigs if match(s, e)]
        lag = min((s["date"] - e.start_date).days for s in hits) if hits else None
        if lag is not None:
            lags.append(lag)
        per_event.append(
            {
                "event_id": getattr(e, "id", None),
                "group": e.therapeutic_group,
                "start": e.start_date.isoformat(),
                "detected": lag is not None,
                "lag_days": lag,
            }
        )
    n_days = (eval_end - eval_start).days + 1
    prec = len(tp) / len(sigs) if sigs else None
    rec = len(lags) / len(rel) if rel else None
    f1 = (2 * prec * rec / (prec + rec)) if prec and rec else (0.0 if (sigs or rel) else None)
    return {
        "precision": None if prec is None else round(prec, 4),
        "recall": None if rec is None else round(rec, 4),
        "f1": None if f1 is None else round(f1, 4),
        "detection_lag_days": float(np.median(lags)) if lags else None,
        "false_alarms": len(sigs) - len(tp),
        "false_alarms_per_30d": round((len(sigs) - len(tp)) * 30.0 / n_days, 4) if n_days > 0 else None,
        "n_signals": len(sigs),
        "n_events": len(rel),
        "events": per_event,
    }


METHOD_PRIORITY = {"scan": 0, "cusum": 1, "ewma": 2, "rule": 3}


def select_method(methods: list[dict[str, Any]]) -> str:
    """Best F1, then precision, then shorter lag, then the fixed priority scan > cusum > ewma > rule."""

    def key(m: dict[str, Any]) -> tuple[float, float, float, int]:
        lag = m.get("detection_lag_days")
        return (
            -(m.get("f1") or 0.0),
            -(m.get("precision") or 0.0),
            lag if lag is not None else 1e9,
            METHOD_PRIORITY.get(m["method"], 9),
        )

    return sorted(methods, key=key)[0]["method"] if methods else "rule"
