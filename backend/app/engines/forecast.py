"""Pipeline step "forecast": demand classification, forecasts and rolling-origin backtests (plan 6.1).

In-house numpy implementations (DECISIONS D2), vectorised over all series and all grid points:
  * classification by ADI / CV^2 (Syntetos-Boylan cut-offs 1.32 / 0.49)
  * SMOOTH / ERRATIC        -> Holt-Winters additive with weekly seasonality, ETS(A,N,A)
  * INTERMITTENT / LUMPY    -> Croston-SBA or TSB, whichever has the lower backtest MAE
  * a weekly seasonal-naive baseline is always computed (MASE scale and "beats naive")
Smoothing parameters come from a small grid, picked per series by in-sample one-step SSE
(computed online, so every backtest origin only uses data before it - no leakage).
Demand input = qty_issued + unmet_qty (DECISIONS D7). Day k of the horizon (k = 0..H-1) is the
simulated date sim_date + k; history ends the day before sim_date.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

import numpy as np
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.db.models import Batch, ConsumptionDaily, Facility, Forecast, ForecastMetric, IncomingShipment
from app.engines.params import EngineParams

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

MODEL_NAMES = {
    "ets": "Holt-Winters weekly",
    "croston": "Croston-SBA",
    "tsb": "TSB",
    "naive": "Seasonal naive",
    "zero": "Zero demand",
}


# ------------------------------------------------------------------ history


@dataclass
class History:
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
        arr = np.array([(index[(int(f), int(m))], (d - start).days, qi or 0, um or 0) for f, m, d, qi, um in rows],
                       dtype=np.int64)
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
            demand[i, last + 1:] = demand[i, lo:last + 1].mean()
    aggregated: set[tuple[int, int]] = set()
    for w, m in sorted(wh_keys):
        i = index[(w, m)]
        if observed[i].any():
            continue
        members = [index[k] for k in keys if k[1] == m and k[0] not in wh_ids]
        if members:
            demand[i] = demand[members].sum(axis=0)
            aggregated.add((w, m))
    return History(keys=keys, index=index, start=start, end=end, demand=demand, issued=issued,
                   observed=observed, aggregated=aggregated)


# ------------------------------------------------------------------ models (vectorised)


def classify(Y: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(demand_class, adi, cv2) per row of Y (S, T)."""
    S, T = Y.shape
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
        e = Y[:, t:t + 1] - (L + SS[:, :, j])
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
        y = Y[:, t:t + 1]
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
        y = Y[:, t:t + 1]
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


def _naive_forecast(Y: np.ndarray, origin: int, h: int) -> np.ndarray:
    idx = origin - SEASON + (np.arange(h) % SEASON)
    return Y[:, idx].astype(float)


def _nan_none(x: float) -> float | None:
    return None if x is None or not np.isfinite(x) else float(x)


@dataclass
class FitResult:
    demand_class: np.ndarray
    adi: np.ndarray
    cv2: np.ndarray
    family: np.ndarray  # ets / croston / tsb / zero
    p10: np.ndarray  # (S, H)
    p50: np.ndarray
    p90: np.ndarray
    mase: np.ndarray  # NaN = undefined
    wape: np.ndarray
    p90_coverage: np.ndarray
    naive_mase: np.ndarray
    beats_naive: np.ndarray


def fit_and_forecast(Y: np.ndarray, horizon: int, folds: int = 4, bt_h: int = 14) -> FitResult:
    """Classify, backtest (rolling origin) and forecast every row of Y (S, T) in one vectorised pass."""
    Y = np.asarray(Y, dtype=float)
    bt_h = max(1, int(bt_h))
    min_t = 2 * SEASON + 14 + bt_h  # at least one backtest origin after the warm-up
    if Y.shape[1] < min_t:  # very short history: no data before it means zero recorded demand
        Y = np.concatenate([np.zeros((Y.shape[0], min_t - Y.shape[1])), Y], axis=1)
    S, T = Y.shape
    folds = max(1, min(folds, (T - 2 * SEASON - 14) // bt_h))
    origins = [T - bt_h * (folds - k) for k in range(folds)]
    cls, adi, cv2 = classify(Y)
    ets = _ets_pass(Y, origins)
    cro = _croston_pass(Y, origins)
    tsb = _tsb_pass(Y, origins)

    actual = np.stack([Y[:, o:o + bt_h] for o in origins], axis=1)  # (S, F, h)
    bt = {
        "ets": np.stack([_ets_forecast(ets[o], o, bt_h) for o in origins], axis=1),
        "croston": np.stack([_flat_forecast(cro[o], bt_h) for o in origins], axis=1),
        "tsb": np.stack([_flat_forecast(tsb[o], bt_h) for o in origins], axis=1),
        "naive": np.stack([_naive_forecast(Y, o, bt_h) for o in origins], axis=1),
    }
    mae = {k: np.abs(actual - v).mean(axis=(1, 2)) for k, v in bt.items()}
    smooth = np.isin(cls, ["SMOOTH", "ERRATIC"])
    zero = ~(Y > 0).any(axis=1)
    family = np.where(smooth, "ets", np.where(mae["croston"] <= mae["tsb"], "croston", "tsb"))
    family = np.where(zero, "zero", family).astype(object)

    chosen_bt = np.zeros_like(actual)
    finals = {
        "ets": _ets_forecast(ets[T], T, horizon),
        "croston": _flat_forecast(cro[T], horizon),
        "tsb": _flat_forecast(tsb[T], horizon),
    }
    point = np.zeros((S, horizon))
    for fam in ("ets", "croston", "tsb"):
        m = family == fam
        chosen_bt[m] = bt[fam][m]
        point[m] = finals[fam][m]
    res = actual - chosen_bt  # (S, F, h)

    o0 = origins[0]
    scale = np.abs(Y[:, SEASON:o0] - Y[:, :o0 - SEASON]).mean(axis=1)
    fallback = np.abs(Y[:, :o0]).mean(axis=1)
    scale = np.where(scale > 0, scale, np.where(fallback > 0, fallback, np.nan))
    mase = np.abs(res).mean(axis=(1, 2)) / scale
    naive_mase = mae["naive"] / scale
    tot = actual.sum(axis=(1, 2))
    wape = np.where(tot > 0, np.abs(res).sum(axis=(1, 2)) / np.where(tot > 0, tot, 1.0), np.nan)
    beats = np.where(np.isfinite(mase) & np.isfinite(naive_mase), mase < naive_mase, False)

    # P90 coverage, out of sample: fold k is judged with the residual quantile of folds < k.
    if folds >= 2:
        hits = []
        for k in range(1, folds):
            q90k = np.quantile(res[:, :k, :].reshape(S, -1), 0.9, axis=1)
            band = np.maximum(chosen_bt[:, k, :] + q90k[:, None], 0.0)
            hits.append(actual[:, k, :] <= band + 1e-9)
        coverage = np.concatenate(hits, axis=1).mean(axis=1)
    else:
        coverage = np.full(S, np.nan)

    flat = res.reshape(S, -1)
    q10 = np.quantile(flat, 0.1, axis=1)
    q90 = np.quantile(flat, 0.9, axis=1)
    # Pooled residuals describe the first backtest window; beyond it the band widens with sqrt(h).
    widen = np.maximum(1.0, np.sqrt((np.arange(horizon) + 1) / bt_h))[None, :]
    p50 = np.maximum(point, 0.0)
    p10 = np.minimum(np.maximum(p50 + q10[:, None] * widen, 0.0), p50)
    p90 = np.maximum(p50 + q90[:, None] * widen, p50)
    zero_m = family == "zero"
    p10[zero_m] = p50[zero_m] = p90[zero_m] = 0.0
    return FitResult(demand_class=cls, adi=adi, cv2=cv2, family=family, p10=p10, p50=p50, p90=p90, mase=mase,
                     wape=wape, p90_coverage=coverage, naive_mase=naive_mase, beats_naive=beats)


# ------------------------------------------------------------------ step


@dataclass
class ForecastBundle:
    history: History
    fit: FitResult
    dates: list[date]
    series: dict[tuple[int, int], dict[str, Any]]


def stale_set(ctx: Any) -> set[int]:
    if "stale_facilities" not in ctx.cache:
        from app.engines.validate import freshness

        _, stale = freshness(ctx.session, ctx.sim_date, ctx.params)
        ctx.cache["stale_facilities"] = stale
    return set(ctx.cache["stale_facilities"])


def compute(session: Session, sim_date: date, params: EngineParams, stale: set[int]) -> ForecastBundle:
    hist = load_history(session, sim_date)
    H = max(1, int(params.forecast_horizon_days))  # guard against a zero/negative setting
    dates = [sim_date + timedelta(days=k) for k in range(H)]
    S = len(hist.keys)
    if S == 0:
        empty = np.zeros((0, H))
        fit = FitResult(*(np.zeros(0),) * 4, empty, empty, empty, *(np.zeros(0),) * 5)  # type: ignore[arg-type]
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
            "p10": fit.p10[i], "p50": fit.p50[i], "p90": fit.p90[i],
            "family": fam, "model": MODEL_NAMES[fam], "demand_class": str(fit.demand_class[i]),
            "adi": float(fit.adi[i]), "cv2": float(fit.cv2[i]),
            "mean_daily": float(mean_daily[i]), "sd_daily": float(sd_daily[i]),
            "trend_pct": float(trend[i]), "seasonal_factor": float(seasonal[i]),
            "mase": _nan_none(fit.mase[i]), "wape": _nan_none(fit.wape[i]),
            "p90_coverage": _nan_none(fit.p90_coverage[i]), "naive_mase": _nan_none(fit.naive_mase[i]),
            "beats_naive": bool(fit.beats_naive[i]) if np.isfinite(fit.mase[i]) else None,
            "low_confidence": bool(low),
        }
    return ForecastBundle(hist, fit, dates, series)


def ensure_forecasts(ctx: Any) -> ForecastBundle:
    """Forecasts of this run (computed in memory if the forecast step did not run in this pipeline)."""
    bundle = ctx.cache.get("forecast_bundle")
    if bundle is None:
        bundle = compute(ctx.session, ctx.sim_date, ctx.params, stale_set(ctx))
        _publish(ctx, bundle)
    return bundle


def _publish(ctx: Any, bundle: ForecastBundle) -> None:
    ctx.cache["forecast_bundle"] = bundle
    ctx.cache["forecast"] = bundle.series
    ctx.cache["forecast_dates"] = bundle.dates
    ctx.cache["history"] = bundle.history


def _r(x: float | None, nd: int = 4) -> float | None:
    return None if x is None else round(float(x), nd)


def run_step(ctx: Any) -> dict[str, Any]:
    t0 = time.perf_counter()
    bundle = compute(ctx.session, ctx.sim_date, ctx.params, stale_set(ctx))
    _publish(ctx, bundle)
    fc_rows: list[dict[str, Any]] = []
    metric_rows: list[dict[str, Any]] = []
    for (fid, mid), s in bundle.series.items():
        p10 = np.round(s["p10"], 3)
        p50 = np.round(s["p50"], 3)
        p90 = np.round(s["p90"], 3)
        for k, d in enumerate(bundle.dates):
            fc_rows.append({"run_id": ctx.run_id, "facility_id": fid, "medicine_id": mid, "date": d,
                            "p10": float(p10[k]), "p50": float(p50[k]), "p90": float(p90[k]), "model": s["model"]})
        metric_rows.append({
            "run_id": ctx.run_id, "facility_id": fid, "medicine_id": mid, "demand_class": s["demand_class"],
            "adi": round(s["adi"], 4), "cv2": round(s["cv2"], 4), "model": s["model"],
            "mean_daily": round(s["mean_daily"], 4), "sd_daily": round(s["sd_daily"], 4),
            "trend_pct": round(s["trend_pct"], 2), "seasonal_factor": round(s["seasonal_factor"], 4),
            "mase": _r(s["mase"]), "wape": _r(s["wape"]), "p90_coverage": _r(s["p90_coverage"]),
            "naive_mase": _r(s["naive_mase"]), "beats_naive": s["beats_naive"],
            "low_confidence": s["low_confidence"],
        })
    if fc_rows:
        ctx.session.execute(insert(Forecast), fc_rows)
    if metric_rows:
        ctx.session.execute(insert(ForecastMetric), metric_rows)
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
        "fit_ms": int((time.perf_counter() - t0) * 1000),
    }
