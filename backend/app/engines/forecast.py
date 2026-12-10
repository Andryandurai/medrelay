"""Pipeline step "forecast": demand classification, candidate models, probabilistic backtest.

In-house numpy implementations (DECISIONS D2), vectorised over all series and all grid points:
  * classification by ADI / CV^2 (Syntetos-Boylan cut-offs 1.32 / 0.49)
  * six candidate models per series: Holt-Winters weekly ETS(A,N,A), simple exponential smoothing,
    28-day moving average, seasonal naive, Croston-SBA and TSB
  * dense rolling origins (every 7 days) give each candidate's out-of-sample h-step errors; the
    quantile bands of a forecast made at origin o are the point forecast plus the empirical 10 % / 90 %
    error quantiles of the last 90 days of forecasts whose windows ended before o (no leakage)
  * conformal-style calibration: one-sided split-conformal offsets of those bands per demand class
    and model, learned from earlier origins only (cross-fitted in time for the backtest folds)
  * selection per series by mean pinball loss over the rolling-origin backtest folds (tie-break MASE),
    among the candidates allowed for the series' demand class (POOLS); the production forecast uses
    the selected model. Scores: pinball loss, CRPS, coverage, FVA vs seasonal naive (app.engines.evaluation)
  * nested (honest) evaluation of the selection policy: fold k is scored with the model chosen on folds < k
Smoothing parameters come from a small grid, picked per series by in-sample one-step SSE
(computed online, so every origin only uses data before it - no leakage).
Demand input = qty_issued + unmet_qty (DECISIONS D7). Day k of the horizon (k = 0..H-1) is the
simulated date sim_date + k; history ends the day before sim_date. The P50 column is the selected
model's point forecast (downstream engines treat it as the central daily demand path).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

import numpy as np
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.db.models import Batch, ConsumptionDaily, Facility, Forecast, ForecastEval, ForecastMetric, IncomingShipment
from app.engines.evaluation import conformal_offset, diebold_mariano, fva_pct, pinball, quantile_scores
from app.engines.params import EngineParams

if TYPE_CHECKING:
    from app.engines.pipeline import PipelineContext

HIST_DAYS = 365  # loaded history (seasonal factor needs a year)
FIT_DAYS = 180  # fitting window
STATS_DAYS = 90  # mean_daily / sd_daily window
SEASON = 7
ADI_CUT = 1.32
CV2_CUT = 0.49
Z90 = 1.2815515655446004  # standard-normal 90 % quantile

ETS_ALPHAS = (0.02, 0.05, 0.1, 0.2, 0.35)
ETS_GAMMAS = (0.0, 0.05, 0.15)
CROSTON_ALPHAS = (0.05, 0.1, 0.2, 0.3)
TSB_ALPHAS = (0.05, 0.1, 0.2)
TSB_BETAS = (0.02, 0.05, 0.1, 0.2)
SES_ALPHAS = (0.02, 0.05, 0.1, 0.2, 0.3, 0.5)
MA_DAYS = 28

MODEL_NAMES = {
    "ets": "Holt-Winters weekly",
    "ses": "Simple exp. smoothing",
    "ma": "Moving average 28d",
    "naive": "Seasonal naive",
    "croston": "Croston-SBA",
    "tsb": "TSB",
    "zero": "Zero demand",
}
CANDIDATES = ("ets", "ses", "ma", "naive", "croston", "tsb")
# Candidates allowed per demand class (Syntetos-Boylan-Croston prior): intermittent / lumpy series are
# restricted to the intermittent-demand methods; smooth series to the level / seasonal methods.
POOLS: dict[str, tuple[str, ...]] = {
    "SMOOTH": ("ets", "ses", "ma", "naive"),
    "ERRATIC": ("ets", "ses", "ma", "naive", "croston", "tsb"),
    "INTERMITTENT": ("croston", "tsb"),
    "LUMPY": ("croston", "tsb"),
}
EVAL_STEP = 7  # dense rolling origins every 7 days (error pools and conformal scores)
ERR_WINDOW = 90  # band = empirical error quantiles of the last 90 days of h-step forecasts
WARMUP = 28  # first possible origin (intermittent methods initialise on 28 days)
MIN_CAL_SCORES = 30  # fewer conformal scores in a (class, model) group -> no adjustment
MIN_ERR_ORIGINS = 6  # an origin feeds the conformal scores only if its band used >= 6 earlier windows
QLO, QHI = 0.1, 0.9
# A pooled candidate replaces the class default (ETS for smooth / erratic, Croston-SBA for intermittent / lumpy)
# only if its backtest pinball loss is at least SELECT_MARGIN lower (guards against selection noise: 4 folds x
# 14 days per series; TSB must clear the margin against Croston-SBA too).
SELECT_MARGIN = 0.05
# Error scaling for the bands: "sqrt" pools standardised errors e / sqrt(max(yhat, BAND_FLOOR)) (count data: variance
# grows with the mean, so a weekday with low forecast demand gets a narrower band); "none" pools raw errors.
BAND_SCALING = "sqrt"
BAND_FLOOR = 1.0
POLICIES = ("class_gated", "class_gated_no_margin", "unconstrained", "class_rule_v1", "seasonal_naive")


# ------------------------------------------------------------------ history


@dataclass
class History:
    """Daily demand history as (series x day) arrays, one row per facility x medicine, in units per day."""

    keys: list[tuple[int, int]]  # (facility_id, medicine_id)
    index: dict[tuple[int, int], int]
    start: date
    end: date  # last history day (= sim_date - 1)
    demand: np.ndarray  # (S, T) recorded demand = issued + unmet; trailing data gaps imputed
    issued: np.ndarray  # (S, T)
    observed: np.ndarray  # (S, T) bool: a consumption row existed
    aggregated: set[tuple[int, int]] = field(default_factory=set)  # warehouse keys using network demand

    @property
    def n_days(self) -> int:
        return int(self.demand.shape[1])

    def date_at(self, t: int) -> date:
        return self.start + timedelta(days=t)


def _pairs(rows: Any) -> set[tuple[int, int]]:
    return {(int(a), int(b)) for a, b in rows}


def load_history(session: Session, sim_date: date, days: int = HIST_DAYS) -> History:
    """Demand matrix for every active facility x medicine series.

    Active = has consumption in the window, stock on hand or a pending shipment; plus the warehouse
    for every medicine with network demand. A warehouse without its own consumption rows gets the
    summed demand of the facilities it replenishes (DECISIONS D5).
    """
    end = sim_date - timedelta(days=1)
    start = end - timedelta(days=days - 1)
    cd = ConsumptionDaily
    rows = session.execute(
        select(cd.facility_id, cd.medicine_id, cd.date, cd.qty_issued, cd.unmet_qty).where(
            cd.date >= start, cd.date <= end
        )
    ).all()
    facilities = list(session.scalars(select(Facility)))
    wh_ids = {f.id for f in facilities if f.type == "WAREHOUSE"}
    row_keys = {(int(r[0]), int(r[1])) for r in rows}
    stock_keys = _pairs(
        session.execute(select(Batch.facility_id, Batch.medicine_id).where(Batch.qty_on_hand > 0).distinct()).all()
    )
    inc_keys = _pairs(
        session.execute(
            select(IncomingShipment.facility_id, IncomingShipment.medicine_id)
            .where(IncomingShipment.status == "PENDING")
            .distinct()
        ).all()
    )
    meds_with_demand = {m for (f, m) in row_keys if f not in wh_ids}
    wh_keys = {(w, m) for w in wh_ids for m in meds_with_demand}
    keys = sorted(row_keys | stock_keys | inc_keys | wh_keys)
    index = {k: i for i, k in enumerate(keys)}
    S = len(keys)
    issued = np.zeros((S, days))
    unmet = np.zeros((S, days))
    observed = np.zeros((S, days), dtype=bool)
    fac_last: dict[int, int] = {}
    if rows:
        arr = np.array(
            [(index[(int(f), int(m))], (d - start).days, qi or 0, um or 0) for f, m, d, qi, um in rows], dtype=np.int64
        )
        si, ti = arr[:, 0], arr[:, 1]
        issued[si, ti] = arr[:, 2]
        unmet[si, ti] = arr[:, 3]
        observed[si, ti] = True
        for (f, _m), i in index.items():
            obs = np.flatnonzero(observed[i])
            if obs.size:
                fac_last[f] = max(fac_last.get(f, -1), int(obs[-1]))
    demand = issued + unmet
    # Trailing data gap (facility stopped reporting): impute the facility's recent mean instead of zeros.
    for (f, _m), i in index.items():
        last = fac_last.get(f)
        if last is not None and last < days - 1:
            lo = max(0, last - 27)
            demand[i, last + 1 :] = demand[i, lo : last + 1].mean()
    aggregated: set[tuple[int, int]] = set()
    for w, m in sorted(wh_keys):
        i = index[(w, m)]
        if observed[i].any():
            continue
        members = [index[k] for k in keys if k[1] == m and k[0] not in wh_ids]
        if members:
            demand[i] = demand[members].sum(axis=0)
            aggregated.add((w, m))
    return History(
        keys=keys,
        index=index,
        start=start,
        end=end,
        demand=demand,
        issued=issued,
        observed=observed,
        aggregated=aggregated,
    )


# ------------------------------------------------------------------ models (vectorised)


def classify(Y: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(demand_class, adi, cv2) per row of Y (S, T)."""
    _, T = Y.shape
    nz = Y > 0
    n = nz.sum(axis=1)
    nn = np.maximum(n, 1)
    adi = np.where(n > 0, T / nn, float(T))
    mean_nz = np.where(nz, Y, 0.0).sum(axis=1) / nn
    var_nz = np.maximum(np.where(nz, Y * Y, 0.0).sum(axis=1) / nn - mean_nz**2, 0.0)
    cv2 = np.where((n >= 2) & (mean_nz > 0), var_nz / np.maximum(mean_nz, 1e-12) ** 2, 0.0)
    cls = np.where(
        adi < ADI_CUT,
        np.where(cv2 < CV2_CUT, "SMOOTH", "ERRATIC"),
        np.where(cv2 < CV2_CUT, "INTERMITTENT", "LUMPY"),
    )
    return cls, adi, cv2


def _grid(a: tuple[float, ...], b: tuple[float, ...]) -> tuple[np.ndarray, np.ndarray]:
    aa, bb = np.meshgrid(np.array(a), np.array(b), indexing="ij")
    return aa.ravel()[None, :], bb.ravel()[None, :]


def _ets_pass(Y: np.ndarray, origins: list[int]) -> dict[int, tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """ETS(A,N,A) with period 7 for all series x grid points; snapshots of (level, season, sse) at origins."""
    S, T = Y.shape
    a, g = _grid(ETS_ALPHAS, ETS_GAMMAS)
    G = a.shape[1]
    n0 = min(2 * SEASON, T)
    init = Y[:, :n0]
    lvl0 = init.mean(axis=1)
    season0 = np.zeros((S, SEASON))
    for j in range(SEASON):
        cols = init[:, j::SEASON]
        if cols.shape[1]:
            season0[:, j] = cols.mean(axis=1) - lvl0
    L = np.repeat(lvl0[:, None], G, axis=1)
    SS = np.repeat(season0[:, None, :], G, axis=1)
    sse = np.zeros((S, G))
    want = set(origins)
    snaps: dict[int, tuple[np.ndarray, np.ndarray, np.ndarray]] = {}
    for t in range(T):
        if t in want:
            snaps[t] = (L.copy(), SS.copy(), sse.copy())
        j = t % SEASON
        e = Y[:, t : t + 1] - (L + SS[:, :, j])
        if t >= n0:
            sse += e * e
        L = L + a * e
        SS[:, :, j] += g * e
    snaps[T] = (L, SS, sse)
    return snaps


def _ets_forecast(snap: tuple[np.ndarray, np.ndarray, np.ndarray], origin: int, h: int) -> np.ndarray:
    L, SS, sse = snap
    idx = np.arange(L.shape[0])
    best = sse.argmin(axis=1)
    pos = (origin + np.arange(h)) % SEASON
    return np.maximum(L[idx, best][:, None] + SS[idx, best][:, pos], 0.0)


def _intermittent_init(Y: np.ndarray) -> tuple[int, np.ndarray, np.ndarray, np.ndarray]:
    n0 = min(28, Y.shape[1])
    first = Y[:, :n0]
    k = (first > 0).sum(axis=1)
    z0 = np.where(k > 0, first.sum(axis=1) / np.maximum(k, 1), 1.0)
    p0 = np.where(k > 0, n0 / np.maximum(k, 1), float(n0))
    return n0, z0, p0, k / n0


def _croston_pass(Y: np.ndarray, origins: list[int]) -> dict[int, tuple[np.ndarray, np.ndarray]]:
    """Croston with the Syntetos-Boylan bias correction; snapshots of (forecast level, sse)."""
    S, T = Y.shape
    a = np.array(CROSTON_ALPHAS)[None, :]
    G = a.shape[1]
    n0, z0, p0, _ = _intermittent_init(Y)
    z = np.repeat(z0[:, None], G, axis=1)
    p = np.repeat(p0[:, None], G, axis=1)
    q = np.ones((S, G))
    sse = np.zeros((S, G))
    want = set(origins)
    snaps: dict[int, tuple[np.ndarray, np.ndarray]] = {}
    for t in range(T):
        f = (1.0 - a / 2.0) * z / p
        if t in want:
            snaps[t] = (f.copy(), sse.copy())
        y = Y[:, t : t + 1]
        e = y - f
        if t >= n0:
            sse += e * e
        nz = y > 0
        z = np.where(nz, z + a * (y - z), z)
        p = np.where(nz, p + a * (q - p), p)
        q = np.where(nz, 1.0, q + 1.0)
    snaps[T] = ((1.0 - a / 2.0) * z / p, sse)
    return snaps


def _tsb_pass(Y: np.ndarray, origins: list[int]) -> dict[int, tuple[np.ndarray, np.ndarray]]:
    """Teunter-Syntetos-Babai: demand probability x size; snapshots of (forecast level, sse)."""
    S, T = Y.shape
    a, b = _grid(TSB_ALPHAS, TSB_BETAS)
    G = a.shape[1]
    n0, z0, _p0, pi0 = _intermittent_init(Y)
    z = np.repeat(z0[:, None], G, axis=1)
    pi = np.repeat(pi0[:, None], G, axis=1)
    sse = np.zeros((S, G))
    want = set(origins)
    snaps: dict[int, tuple[np.ndarray, np.ndarray]] = {}
    for t in range(T):
        f = pi * z
        if t in want:
            snaps[t] = (f.copy(), sse.copy())
        y = Y[:, t : t + 1]
        e = y - f
        if t >= n0:
            sse += e * e
        nz = y > 0
        pi = pi + b * (nz - pi)
        z = np.where(nz, z + a * (y - z), z)
    snaps[T] = (pi * z, sse)
    return snaps


def _flat_forecast(snap: tuple[np.ndarray, np.ndarray], h: int) -> np.ndarray:
    f, sse = snap
    best = sse.argmin(axis=1)
    lvl = np.maximum(f[np.arange(f.shape[0]), best], 0.0)
    return np.repeat(lvl[:, None], h, axis=1)


def _ses_pass(Y: np.ndarray, origins: list[int]) -> dict[int, tuple[np.ndarray, np.ndarray]]:
    """Simple exponential smoothing (level only); snapshots of (forecast level, sse)."""
    S, T = Y.shape
    a = np.array(SES_ALPHAS)[None, :]
    G = a.shape[1]
    n0 = min(SEASON, T)
    L = np.repeat(Y[:, :n0].mean(axis=1)[:, None], G, axis=1) if n0 else np.zeros((S, G))
    sse = np.zeros((S, G))
    want = set(origins)
    snaps: dict[int, tuple[np.ndarray, np.ndarray]] = {}
    for t in range(T):
        if t in want:
            snaps[t] = (L.copy(), sse.copy())
        e = Y[:, t : t + 1] - L
        if t >= n0:
            sse += e * e
        L = L + a * e
    snaps[T] = (L, sse)
    return snaps


def _ma_forecast(Y: np.ndarray, origin: int, h: int) -> np.ndarray:
    w = min(MA_DAYS, origin)
    lvl = Y[:, origin - w : origin].mean(axis=1) if w > 0 else np.zeros(Y.shape[0])
    return np.repeat(np.maximum(lvl, 0.0)[:, None], h, axis=1)


def _naive_forecast(Y: np.ndarray, origin: int, h: int) -> np.ndarray:
    idx = origin - SEASON + (np.arange(h) % SEASON)
    return np.maximum(Y[:, idx].astype(float), 0.0)


def _point(model: str, snaps: dict[str, Any], Y: np.ndarray, origin: int, h: int) -> np.ndarray:
    """Point forecast (S, h) of a candidate made at `origin` (uses Y[:, :origin] only)."""
    if model == "ets":
        return _ets_forecast(snaps["ets"][origin], origin, h)
    if model in ("croston", "tsb", "ses"):
        return _flat_forecast(snaps[model][origin], h)
    if model == "ma":
        return _ma_forecast(Y, origin, h)
    return _naive_forecast(Y, origin, h)


def _nan_none(x: float) -> float | None:
    return None if x is None or not np.isfinite(x) else float(x)


def _scale(Yp: np.ndarray) -> np.ndarray:
    """MASE denominator: in-sample seasonal-naive MAE; mean |y| when that is 0; NaN for an all-zero window."""
    S = Yp.shape[0]
    sc = np.abs(Yp[:, SEASON:] - Yp[:, :-SEASON]).mean(axis=1) if Yp.shape[1] > SEASON else np.zeros(S)
    fb = np.abs(Yp).mean(axis=1) if Yp.shape[1] else np.zeros(S)
    return np.where(sc > 0, sc, np.where(fb > 0, fb, np.nan))


def _pool_mask(cls: np.ndarray) -> np.ndarray:
    """(M, S) bool: candidate allowed for the series' demand class."""
    return np.array([[m in POOLS.get(str(c), CANDIDATES) for c in cls] for m in CANDIDATES], dtype=bool).reshape(
        len(CANDIDATES), len(cls)
    )


def _choose(cost: np.ndarray, tie: np.ndarray, allowed: np.ndarray) -> np.ndarray:
    """Per column: argmin of cost among allowed rows, ties broken by `tie` (then candidate order)."""
    c = np.where(allowed & np.isfinite(cost), np.round(cost, 9), np.inf)
    t = np.where(np.isfinite(tie), tie, np.inf)
    return np.lexsort((t, c), axis=0)[0]


def _select(cost: np.ndarray, tie: np.ndarray, cls: np.ndarray, margin: float) -> np.ndarray:
    """Production policy: best allowed candidate, unless it is not `margin` better than the class default.

    The default is fixed per class (ETS for smooth / erratic, Croston-SBA for intermittent / lumpy), so TSB has
    to clear the margin too. An argmin default ("the better of Croston / TSB") would bypass the margin: on the
    seed it made 27-30 % of the series switch model at every 14-day refit (73 % of the switches
    Croston <-> TSB) with no accuracy gain; see docs/engines/forecast.md section 6.
    """
    S = cost.shape[1]
    ar = np.arange(S)
    ets_i, cro_i = (CANDIDATES.index(m) for m in ("ets", "croston"))
    smooth = np.isin(cls, ["SMOOTH", "ERRATIC"])
    default = np.where(smooth, ets_i, cro_i)
    best = _choose(cost, tie, _pool_mask(cls))
    cb, cd = cost[best, ar], cost[default, ar]
    better = np.isfinite(cb) & (~np.isfinite(cd) | (cb < (1.0 - margin) * cd))
    return np.where(better, best, default)


def _clamp_lo(x: np.ndarray, mid: np.ndarray) -> np.ndarray:
    return np.minimum(np.maximum(x, 0.0), mid)


def _clamp_hi(x: np.ndarray, mid: np.ndarray) -> np.ndarray:
    return np.maximum(x, mid)


@dataclass
class FitResult:
    """Per-series fit: demand class, selected model, P10 / P50 / P90 forecasts (units/day) and backtest scores."""

    demand_class: np.ndarray
    adi: np.ndarray
    cv2: np.ndarray
    family: np.ndarray  # selected candidate (ets / ses / ma / naive / croston / tsb) or zero
    p10: np.ndarray  # (S, H)
    p50: np.ndarray
    p90: np.ndarray
    mase: np.ndarray  # NaN = undefined
    wape: np.ndarray
    p90_coverage: np.ndarray  # calibrated P90 coverage on the backtest folds
    naive_mase: np.ndarray
    beats_naive: np.ndarray
    ev: dict[str, Any] = field(default_factory=dict)  # probabilistic evaluation (see fit_and_forecast)


def fit_and_forecast(Y: np.ndarray, horizon: int, folds: int = 4, bt_h: int = 14) -> FitResult:
    """Classify, backtest every candidate (rolling origin), calibrate, select and forecast every row of Y (S, T).

    Origins: `dense` = every EVAL_STEP days back from T - h (plus the fold origins); the backtest folds
    are the last `folds` non-overlapping windows of h days. A forecast made at origin o only uses
    Y[:, :o]; its bands use errors of forecasts whose whole window ended before o, and its conformal
    offsets use scores of those earlier forecasts only.
    """
    Y = np.asarray(Y, dtype=float)
    h = max(1, int(bt_h))
    horizon = max(1, int(horizon))
    min_t = 2 * SEASON + 14 + h  # at least one backtest origin after the warm-up
    if Y.shape[1] < min_t:  # very short history: no data before it means zero recorded demand
        Y = np.concatenate([np.zeros((Y.shape[0], min_t - Y.shape[1])), Y], axis=1)
    S, T = Y.shape
    folds = max(1, min(int(folds), (T - 2 * SEASON - 14) // h))
    fold_origins = [T - h * (folds - k) for k in range(folds)]
    dense = sorted(set(range(T - h, WARMUP - 1, -EVAL_STEP)) | set(fold_origins))
    M, nO, F = len(CANDIDATES), len(dense), len(fold_origins)
    ar = np.arange(S)
    cls, adi, cv2 = classify(Y)
    o0 = fold_origins[0]
    cls_bt = classify(Y[:, :o0])[0]  # calibration groups: known before the first fold (no leakage)
    scale_bt = _scale(Y[:, :o0])
    scale_full = _scale(Y)

    snap_at = dense + [T]
    snaps = {
        "ets": _ets_pass(Y, snap_at),
        "croston": _croston_pass(Y, snap_at),
        "tsb": _tsb_pass(Y, snap_at),
        "ses": _ses_pass(Y, snap_at),
    }
    Fc = np.stack([np.stack([_point(m, snaps, Y, o, h) for o in dense], axis=1) for m in CANDIDATES])  # (M,S,nO,h)
    A = np.stack([Y[:, o : o + h] for o in dense], axis=1)  # (S, nO, h)
    sqrt_mode = BAND_SCALING == "sqrt"

    def unit(x: np.ndarray) -> np.ndarray:
        """Per-day error scale: sqrt of the point forecast (floored) in "sqrt" mode, else 1."""
        return np.sqrt(np.maximum(x, BAND_FLOOR)) if sqrt_mode else np.ones_like(x)

    SQ = unit(Fc)  # (M, S, nO, h)
    Z = (A[None] - Fc) / SQ  # standardised h-step errors

    def base_offsets(o: int) -> tuple[np.ndarray, bool]:
        """(2, M, S) empirical 10 % / 90 % quantiles of standardised h-step errors for forecasts made at origin o."""
        elig = [i for i, o2 in enumerate(dense) if o2 + h <= o and o2 >= o - ERR_WINDOW]
        if elig:
            return np.quantile(Z[:, :, elig, :].reshape(M, S, -1), (QLO, QHI), axis=2), len(elig) >= MIN_ERR_ORIGINS
        s0 = max(SEASON, o - ERR_WINDOW)  # no model errors yet: seasonal differences as a proxy
        if o > s0:
            d = (Y[:, s0:o] - Y[:, s0 - SEASON : o - SEASON]) / unit(Y[:, s0 - SEASON : o - SEASON])
            return np.repeat(np.quantile(d, (QLO, QHI), axis=1)[:, None, :], M, axis=1), False
        return np.zeros((2, M, S)), False

    base = [base_offsets(o) for o in dense]
    B = np.stack([b for b, _ in base], axis=3)  # (2, M, S, nO) standardised
    has_err = np.array([ok for _, ok in base])  # band estimated from enough earlier windows
    R = A[None, None] - (Fc[None] + B[..., None] * SQ[None])  # conformity scores vs unclamped base quantiles

    def deltas(o: int, groups: np.ndarray, sc: np.ndarray) -> tuple[np.ndarray, dict[str, dict[str, list[float]]]]:
        """Conformal offsets in units (2, M, S) for forecasts made at origin o, plus the scaled table."""
        idx = [i for i in range(nO) if has_err[i] and dense[i] + h <= o]
        out = np.zeros((2, M, S))
        table: dict[str, dict[str, list[float]]] = {}
        if not idx:
            return out, table
        sc_safe = np.where(np.isfinite(sc) & (sc > 0), sc, np.nan)
        Rs = R[:, :, :, idx, :] / sc_safe[None, None, :, None, None]
        for c in np.unique(groups):
            ms = groups == c
            table[str(c)] = {}
            for mi, m in enumerate(CANDIDATES):
                d = [conformal_offset(Rs[j, mi, ms], tau, MIN_CAL_SCORES) for j, tau in enumerate((QLO, QHI))]
                out[0, mi, ms], out[1, mi, ms] = d
                table[str(c)][m] = [round(d[0], 4), round(d[1], 4)]
        return np.nan_to_num(out * sc_safe[None, None, :], nan=0.0), table

    # ---- backtest folds: every candidate, base (uncalibrated) and calibrated bands
    fidx = [dense.index(o) for o in fold_origins]
    AF = A[:, fidx, :]  # (S, F, h)
    MID = np.maximum(Fc[:, :, fidx, :], 0.0)  # (M, S, F, h)
    Bf = B[:, :, :, fidx]  # (2, M, S, F)
    SQf = SQ[:, :, fidx, :]  # (M, S, F, h)
    D = np.stack([deltas(o, cls_bt, scale_bt)[0] for o in fold_origins], axis=3)  # (2, M, S, F)
    LOb, HIb = _clamp_lo(MID + Bf[0][..., None] * SQf, MID), _clamp_hi(MID + Bf[1][..., None] * SQf, MID)
    LO = _clamp_lo(MID + Bf[0][..., None] * SQf + D[0][..., None], MID)
    HI = _clamp_hi(MID + Bf[1][..., None] * SQf + D[1][..., None], MID)
    # score exactly what is stored and shown (3 decimals, like the forecasts table); rounding keeps the order
    LOb, HIb, LO, HI, MID = (np.round(x, 3) for x in (LOb, HIb, LO, HI, MID))
    cand = quantile_scores(AF[None], LO, MID, HI, axis=(2, 3))  # each (M, S)
    pin_fold = (pinball(AF[None], LO, QLO) + pinball(AF[None], MID, 0.5) + pinball(AF[None], HI, QHI)).mean(axis=3) / 3
    mae_fold = np.abs(AF[None] - MID).mean(axis=3)  # (M, S, F)
    cand_mase = mae_fold.mean(axis=2) / scale_bt

    # ---- selection (production policy: class-gated pinball, tie-break MASE)
    allowed = _pool_mask(cls)
    sel = _select(cand["pinball_mean"], cand_mase, cls, SELECT_MARGIN)
    best_any = _choose(cand["pinball_mean"], cand_mase, np.ones_like(allowed))
    zero = np.asarray(~(Y > 0).any(axis=1))
    family = np.array([CANDIDATES[i] for i in sel], dtype=object)
    family[zero] = "zero"

    zf = zero[:, None, None]
    lo_s, mid_s, hi_s = (np.where(zf, 0.0, X[sel, ar]) for X in (LO, MID, HI))
    lob_s, hib_s = (np.where(zf, 0.0, X[sel, ar]) for X in (LOb, HIb))
    after = quantile_scores(AF, lo_s, mid_s, hi_s, axis=(1, 2))
    before = quantile_scores(AF, lob_s, mid_s, hib_s, axis=(1, 2))
    naive_i = CANDIDATES.index("naive")
    naive_pin = cand["pinball_mean"][naive_i]
    fva = fva_pct(after["pinball_mean"], naive_pin)

    # significance of the FVA: Diebold-Mariano on the daily mean-pinball differential over the 4 x h contiguous days
    def day_loss(lo: np.ndarray, mid: np.ndarray, hi: np.ndarray) -> np.ndarray:
        return (pinball(AF, lo, QLO) + pinball(AF, mid, 0.5) + pinball(AF, hi, QHI)) / 3.0

    d_naive = day_loss(LO[naive_i], MID[naive_i], HI[naive_i]) - day_loss(lo_s, mid_s, hi_s)
    dm_stat, dm_p = diebold_mariano(d_naive.reshape(S, -1), h)
    res = AF - mid_s
    mase = np.abs(res).mean(axis=(1, 2)) / scale_bt
    naive_mase = cand_mase[naive_i]
    tot = AF.sum(axis=(1, 2))
    wape = np.where(tot > 0, np.abs(res).sum(axis=(1, 2)) / np.where(tot > 0, tot, 1.0), np.nan)
    beats = np.where(np.isfinite(mase) & np.isfinite(naive_mase), mase < naive_mase, False)

    # ---- production forecast at origin T with the selected model
    PT = np.stack([np.maximum(_point(m, snaps, Y, T, horizon), 0.0) for m in CANDIDATES])  # (M, S, H)
    BT, _ = base_offsets(T)
    DT, offset_table = deltas(T, cls, scale_full)
    p50 = PT[sel, ar]
    widen = np.maximum(1.0, np.sqrt((np.arange(horizon) + 1) / h))[None, :]  # beyond h: sqrt(h) widening
    SQT = unit(PT)[sel, ar]  # (S, H)
    off_lo = BT[0][sel, ar][:, None] * SQT + DT[0][sel, ar][:, None]
    off_hi = BT[1][sel, ar][:, None] * SQT + DT[1][sel, ar][:, None]
    p10 = _clamp_lo(p50 + off_lo * widen, p50)
    p90 = _clamp_hi(p50 + off_hi * widen, p50)
    p10[zero] = p50[zero] = p90[zero] = 0.0

    # ---- nested (honest) evaluation of selection policies: fold k scored with the choice made on folds < k
    nested: dict[str, np.ndarray] = {}
    if F >= 2:
        ets_i, cro_i, tsb_i = (CANDIDATES.index(m) for m in ("ets", "croston", "tsb"))
        acc: dict[str, list[np.ndarray]] = {p: [] for p in POLICIES}
        for k in range(1, F):
            cls_k = classify(Y[:, : fold_origins[k]])[0]
            cum = pin_fold[:, :, :k].mean(axis=2)
            cum_mae = mae_fold[:, :, :k].mean(axis=2)
            smooth_k = np.isin(cls_k, ["SMOOTH", "ERRATIC"])
            choices = {
                "class_gated": _select(cum, cum_mae, cls_k, SELECT_MARGIN),
                "class_gated_no_margin": _choose(cum, cum_mae, _pool_mask(cls_k)),
                "unconstrained": _choose(cum, cum_mae, np.ones_like(allowed)),
                "class_rule_v1": np.where(smooth_k, ets_i, np.where(cum_mae[cro_i] <= cum_mae[tsb_i], cro_i, tsb_i)),
                "seasonal_naive": np.full(S, naive_i),
            }
            for p, ch in choices.items():
                acc[p].append(pin_fold[ch, ar, k] / scale_bt)
        nested = {p: np.stack(v, axis=1).mean(axis=1) for p, v in acc.items()}

    ev: dict[str, Any] = {
        "h": h,
        "fold_offsets": [o - T for o in fold_origins],
        "class_bt": cls_bt,
        "scale": scale_bt,
        "allowed": allowed,
        "cand": cand,
        "cand_mase": cand_mase,
        "best_any": best_any,
        "after": after,
        "before": before,
        "fva": fva,
        "naive_pinball": naive_pin,
        "dm_stat": dm_stat,
        "dm_p": dm_p,
        "scaled_pinball": after["pinball_mean"] / scale_bt,
        "nested": nested,
        "actual": AF,
        "lo": lo_s,
        "mid": mid_s,
        "hi": hi_s,
        "naive_point": MID[naive_i],
        "fold_origins": fold_origins,
        "cand_lo": LO,
        "cand_mid": MID,
        "cand_hi": HI,  # (M, S, F, h), in memory only
        "offsets": {
            "base_p10": BT[0][sel, ar] * SQT[:, 0],
            "base_p90": BT[1][sel, ar] * SQT[:, 0],
            "conformal_p10": DT[0][sel, ar],
            "conformal_p90": DT[1][sel, ar],
        },
        "offset_table": offset_table,
    }
    return FitResult(
        demand_class=cls,
        adi=adi,
        cv2=cv2,
        family=family,
        p10=p10,
        p50=p50,
        p90=p90,
        mase=mase,
        wape=wape,
        p90_coverage=after["coverage_p90"],
        naive_mase=naive_mase,
        beats_naive=beats,
        ev=ev,
    )


# ------------------------------------------------------------------ step


@dataclass
class ForecastBundle:
    """What later steps read from the forecast step: history, fit, forecast dates and per-series dicts."""

    history: History
    fit: FitResult
    dates: list[date]
    series: dict[tuple[int, int], dict[str, Any]]


def stale_set(ctx: PipelineContext) -> set[int]:
    """Facility ids with stale data: the validate step's result, or computed here when it did not run."""
    if "stale_facilities" not in ctx.cache:
        from app.engines.validate import freshness

        _, stale = freshness(ctx.session, ctx.sim_date, ctx.params)
        ctx.cache["stale_facilities"] = stale
    return set(ctx.cache["stale_facilities"])


def compute(session: Session, sim_date: date, params: EngineParams, stale: set[int]) -> ForecastBundle:
    """Fit every series as of sim_date (no DB writes): history, model selection, P10 / P50 / P90 per day."""
    hist = load_history(session, sim_date)
    H = max(1, int(params.forecast_horizon_days))  # guard against a zero/negative setting
    dates = [sim_date + timedelta(days=k) for k in range(H)]
    S = len(hist.keys)
    if S == 0:
        empty = np.zeros((0, H))
        fit = FitResult(*(np.zeros(0),) * 4, empty, empty, empty, *(np.zeros(0),) * 5)
        return ForecastBundle(hist, fit, dates, {})
    Y = hist.demand[:, -FIT_DAYS:]
    fit = fit_and_forecast(Y, H, folds=int(params.backtest_folds), bt_h=int(params.backtest_horizon_days))
    D = hist.demand
    recent = D[:, -STATS_DAYS:]
    mean_daily = recent.mean(axis=1)
    sd_daily = recent.std(axis=1, ddof=1) if recent.shape[1] > 1 else np.zeros(S)
    last14 = D[:, -14:].mean(axis=1)
    prev28 = D[:, -42:-14].mean(axis=1)
    trend = np.where(prev28 > 0, (last14 / np.where(prev28 > 0, prev28, 1.0) - 1.0) * 100.0, 0.0)
    year = D.mean(axis=1)
    seasonal = np.where(year > 0, D[:, -28:].mean(axis=1) / np.where(year > 0, year, 1.0), 1.0)
    observed_days = hist.observed[:, -FIT_DAYS:].sum(axis=1)
    series: dict[tuple[int, int], dict[str, Any]] = {}
    for i, key in enumerate(hist.keys):
        fam = str(fit.family[i])
        low = key[0] in stale or (key not in hist.aggregated and observed_days[i] < 4 * SEASON)
        series[key] = {
            "p10": fit.p10[i],
            "p50": fit.p50[i],
            "p90": fit.p90[i],
            "family": fam,
            "model": MODEL_NAMES[fam],
            "demand_class": str(fit.demand_class[i]),
            "adi": float(fit.adi[i]),
            "cv2": float(fit.cv2[i]),
            "mean_daily": float(mean_daily[i]),
            "sd_daily": float(sd_daily[i]),
            "trend_pct": float(trend[i]),
            "seasonal_factor": float(seasonal[i]),
            "mase": _nan_none(fit.mase[i]),
            "wape": _nan_none(fit.wape[i]),
            "p90_coverage": _nan_none(fit.p90_coverage[i]),
            "naive_mase": _nan_none(fit.naive_mase[i]),
            "beats_naive": bool(fit.beats_naive[i]) if np.isfinite(fit.mase[i]) else None,
            "low_confidence": bool(low),
        }
    return ForecastBundle(hist, fit, dates, series)


def ensure_forecasts(ctx: PipelineContext) -> ForecastBundle:
    """Forecasts of this run (computed in memory if the forecast step did not run in this pipeline)."""
    bundle = ctx.cache.get("forecast_bundle")
    if bundle is None:
        bundle = compute(ctx.session, ctx.sim_date, ctx.params, stale_set(ctx))
        _publish(ctx, bundle)
    return bundle


def _publish(ctx: PipelineContext, bundle: ForecastBundle) -> None:
    ctx.cache["forecast_bundle"] = bundle


def _r(x: float | None, nd: int = 4) -> float | None:
    return None if x is None or not np.isfinite(x) else round(float(x), nd)


def _arr(a: np.ndarray, nd: int = 3) -> list[float]:
    return [round(float(v), nd) for v in a]


def _mean_live(a: np.ndarray, live: np.ndarray) -> float | None:
    v = np.asarray(a, dtype=float)[live]
    v = v[np.isfinite(v)]
    return round(float(v.mean()), 4) if v.size else None


def calibration_table(
    before: dict[str, np.ndarray], after: dict[str, np.ndarray], live: np.ndarray
) -> list[dict[str, Any]]:
    """Coverage of P10/P50/P90 before and after the conformal adjustment, averaged over `live` series.

    Every series contributes the same number of backtest points, so the mean of per-series coverage
    equals the pooled coverage. P50 is the point forecast and is not adjusted.
    """
    out = []
    for q, key in ((0.1, "p10"), (0.5, "p50"), (0.9, "p90")):
        out.append(
            {
                "q": q,
                "nominal": q,
                "adjusted": key != "p50",
                "observed_before": _mean_live(before["coverage_" + key], live),
                "observed_after": _mean_live(after["coverage_" + key], live),
                "mid_before": _mean_live(before["mid_" + key], live),
                "mid_after": _mean_live(after["mid_" + key], live),
            }
        )
    return out


def coverage_by_lead(actual: np.ndarray, lo: np.ndarray, hi: np.ndarray) -> list[dict[str, Any]]:
    """Calibrated P10 / P90 coverage per lead day 1..h, pooled over series and folds (arrays (S, F, h))."""
    if actual.size == 0:
        return []
    c10 = (actual <= lo + 1e-9).mean(axis=(0, 1))
    c90 = (actual <= hi + 1e-9).mean(axis=(0, 1))
    return [{"lead": j + 1, "p10": round(float(c10[j]), 4), "p90": round(float(c90[j]), 4)} for j in range(c10.size)]


def eval_summary(fit: FitResult) -> dict[str, Any]:
    """Network-level probabilistic evaluation of one run (step summary; the API recomputes it per scope)."""
    ev = fit.ev
    if not ev:
        return {}
    live = np.asarray(fit.family != "zero", dtype=bool)
    fva = np.asarray(ev["fva"], dtype=float)[live]
    fva = fva[np.isfinite(fva)]
    by_class = {}
    for c in sorted({str(x) for x in fit.demand_class[live]}):
        m = live & (fit.demand_class == c)
        by_class[c] = calibration_table(ev["before"], ev["after"], m)
    nested = {p: _mean_live(v, live) for p, v in ev["nested"].items()}
    sel = [str(f) for f in fit.family[live]]
    best_any = [CANDIDATES[i] for i in np.asarray(ev["best_any"])[live]]
    return {
        "mean_pinball": _mean_live(ev["after"]["pinball_mean"], live),
        "mean_pinball_before": _mean_live(ev["before"]["pinball_mean"], live),
        "mean_scaled_pinball": _mean_live(ev["scaled_pinball"], live),
        "mean_crps": _mean_live(ev["after"]["crps"], live),
        "fva": {
            "median": round(float(np.median(fva)), 2) if fva.size else None,
            "share_positive": round(float((fva > 0).mean()), 4) if fva.size else None,
            "n": int(fva.size),
            "share_significant": round(float((np.asarray(ev["dm_p"])[live] < 0.05).mean()), 4) if live.any() else None,
            "share_naive_significant": round(float((np.asarray(ev["dm_p"])[live] > 0.95).mean()), 4)
            if live.any()
            else None,
        },
        "calibration": calibration_table(ev["before"], ev["after"], live),
        "calibration_by_class": by_class,
        "coverage_by_lead": coverage_by_lead(ev["actual"][live], ev["lo"][live], ev["hi"][live]),
        "model_selection": {m: sel.count(m) for m in CANDIDATES if m in sel},
        "share_unconstrained_differs": round(sum(a != b for a, b in zip(sel, best_any, strict=True)) / len(sel), 4)
        if sel
        else None,
        "nested_scaled_pinball": nested,
        "conformal_offsets": ev["offset_table"],
    }


def eval_rows(run_id: str, bundle: ForecastBundle) -> list[dict[str, Any]]:
    """One ForecastEval row per series: selected model scores, candidate scoreboard, folds, calibration."""
    fit, ev = bundle.fit, bundle.fit.ev
    if not ev or not bundle.dates:
        return []
    sim_date = bundle.dates[0]
    cand, after, before, allowed = ev["cand"], ev["after"], ev["before"], ev["allowed"]
    M = len(CANDIDATES)
    rows: list[dict[str, Any]] = []
    for i, (fid, mid) in enumerate(bundle.history.keys):
        fam = str(fit.family[i])
        pm = [float(cand["pinball_mean"][mi, i]) for mi in range(M)]
        order = sorted(
            range(M),
            key=lambda mi: (
                pm[mi] if np.isfinite(pm[mi]) else np.inf,
                float(np.nan_to_num(ev["cand_mase"][mi, i], nan=np.inf)),
            ),
        )
        rank = {mi: r + 1 for r, mi in enumerate(order)}
        candidates = [
            {
                "model": m,
                "name": MODEL_NAMES[m],
                "eligible": bool(allowed[mi, i]),
                "selected": m == fam,
                "rank": rank[mi],
                "pinball_mean": _r(pm[mi]),
                "crps": _r(cand["crps"][mi, i]),
                "mase": _r(ev["cand_mase"][mi, i]),
                "coverage_p10": _r(cand["coverage_p10"][mi, i]),
                "coverage_p90": _r(cand["coverage_p90"][mi, i]),
            }
            for mi, m in enumerate(CANDIDATES)
        ]
        folds = [
            {
                "origin": (sim_date + timedelta(days=int(off))).isoformat(),
                "actual": _arr(ev["actual"][i, k]),
                "p10": _arr(ev["lo"][i, k]),
                "p50": _arr(ev["mid"][i, k]),
                "p90": _arr(ev["hi"][i, k]),
                "naive": _arr(ev["naive_point"][i, k]),
            }
            for k, off in enumerate(ev["fold_offsets"])
        ]
        details = {
            "demand_class": str(fit.demand_class[i]),
            "calibration_class": str(ev["class_bt"][i]),
            "selected_model_name": MODEL_NAMES[fam],
            "h": int(ev["h"]),
            "n_points": int(ev["actual"][i].size),
            "pinball_mean": _r(after["pinball_mean"][i]),
            "scaled_pinball": _r(ev["scaled_pinball"][i]),
            "scale": _r(ev["scale"][i]),
            "naive_pinball": _r(ev["naive_pinball"][i]),
            "mase": _r(fit.mase[i]),
            "wape": _r(fit.wape[i]),
            "before": {
                "pinball_p10": _r(before["pinball_p10"][i]),
                "pinball_p90": _r(before["pinball_p90"][i]),
                "pinball_mean": _r(before["pinball_mean"][i]),
                "crps": _r(before["crps"][i]),
                "coverage_p10": _r(before["coverage_p10"][i]),
                "coverage_p90": _r(before["coverage_p90"][i]),
            },
            "mid_coverage": {
                "p10": _r(after["mid_p10"][i]),
                "p50": _r(after["mid_p50"][i]),
                "p90": _r(after["mid_p90"][i]),
            },
            "mid_coverage_before": {"p10": _r(before["mid_p10"][i]), "p90": _r(before["mid_p90"][i])},
            "best_unconstrained": CANDIDATES[int(ev["best_any"][i])],
            "dm_vs_naive": {"stat": _r(ev["dm_stat"][i], 3), "p_value": _r(ev["dm_p"][i], 4)},
            "nested_scaled_pinball": {p: _r(v[i]) for p, v in ev["nested"].items()},
            "band_offsets": {k: _r(v[i], 3) for k, v in ev["offsets"].items()},
            "folds": folds,
        }
        rows.append(
            {
                "run_id": run_id,
                "facility_id": fid,
                "medicine_id": mid,
                "selected_model": fam,
                "pinball_p10": _r(after["pinball_p10"][i]),
                "pinball_p50": _r(after["pinball_p50"][i]),
                "pinball_p90": _r(after["pinball_p90"][i]),
                "crps": _r(after["crps"][i]),
                "coverage_p10": _r(after["coverage_p10"][i]),
                "coverage_p50": _r(after["coverage_p50"][i]),
                "coverage_p90": _r(after["coverage_p90"][i]),
                "fva_pct": _r(ev["fva"][i], 2),
                "candidates": candidates,
                "details": details,
            }
        )
    return rows


def run_step(ctx: PipelineContext) -> dict[str, Any]:
    """Pipeline step "forecast": fit the demand models and store P10 / P50 / P90 forecasts.

    Reads the consumption history and the stale facilities flagged by the validate step, fits the candidate
    models with a rolling-origin backtest and publishes the bundle in ctx.cache for the risk, expiry, surplus
    and spikes steps. Writes this run's forecasts (one row per series and day over params.forecast_horizon_days,
    units/day), forecast_metrics (demand class, selected model, MASE / WAPE / P90 coverage) and forecast_eval
    rows. Returns the series counts by class and model and the backtest summary.
    """
    t0 = time.perf_counter()
    bundle = compute(ctx.session, ctx.sim_date, ctx.params, stale_set(ctx))
    _publish(ctx, bundle)
    fit_ms = int((time.perf_counter() - t0) * 1000)
    fc_rows: list[dict[str, Any]] = []
    metric_rows: list[dict[str, Any]] = []
    for (fid, mid), s in bundle.series.items():
        p10 = np.round(s["p10"], 3)
        p50 = np.round(s["p50"], 3)
        p90 = np.round(s["p90"], 3)
        for k, d in enumerate(bundle.dates):
            fc_rows.append(
                {
                    "run_id": ctx.run_id,
                    "facility_id": fid,
                    "medicine_id": mid,
                    "date": d,
                    "p10": float(p10[k]),
                    "p50": float(p50[k]),
                    "p90": float(p90[k]),
                    "model": s["model"],
                }
            )
        metric_rows.append(
            {
                "run_id": ctx.run_id,
                "facility_id": fid,
                "medicine_id": mid,
                "demand_class": s["demand_class"],
                "adi": round(s["adi"], 4),
                "cv2": round(s["cv2"], 4),
                "model": s["model"],
                "mean_daily": round(s["mean_daily"], 4),
                "sd_daily": round(s["sd_daily"], 4),
                "trend_pct": round(s["trend_pct"], 2),
                "seasonal_factor": round(s["seasonal_factor"], 4),
                "mase": _r(s["mase"]),
                "wape": _r(s["wape"]),
                "p90_coverage": _r(s["p90_coverage"]),
                "naive_mase": _r(s["naive_mase"]),
                "beats_naive": s["beats_naive"],
                "low_confidence": s["low_confidence"],
            }
        )
    if fc_rows:
        ctx.session.execute(insert(Forecast), fc_rows)
    if metric_rows:
        ctx.session.execute(insert(ForecastMetric), metric_rows)
    ev_rows = eval_rows(ctx.run_id, bundle)
    if ev_rows:
        ctx.session.execute(insert(ForecastEval), ev_rows)
    series = list(bundle.series.values())
    scored = [s for s in series if s["mase"] is not None]
    by_class: dict[str, int] = {}
    by_model: dict[str, int] = {}
    for s in series:
        by_class[s["demand_class"]] = by_class.get(s["demand_class"], 0) + 1
        by_model[s["model"]] = by_model.get(s["model"], 0) + 1
    return {
        "series": len(series),
        "horizon_days": len(bundle.dates),
        "by_class": by_class,
        "by_model": by_model,
        "median_mase": round(float(np.median([s["mase"] for s in scored])), 4) if scored else None,
        "share_beating_naive": round(sum(1 for s in scored if s["beats_naive"]) / len(scored), 4) if scored else None,
        "low_confidence": sum(1 for s in series if s["low_confidence"]),
        "warehouse_aggregated": len(bundle.history.aggregated),
        "fit_ms": fit_ms,
        "eval": eval_summary(bundle.fit),
        "eval_rows": len(ev_rows),
    }
