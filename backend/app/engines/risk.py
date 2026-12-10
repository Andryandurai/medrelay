"""Pipeline step "risk": Monte-Carlo stockout risk per facility x medicine.

For every series: params.mc_paths demand paths over the forecast horizon. Daily demand is negative
binomial with mean = forecast P50 and the variance implied by the P10-P90 spread (Poisson when that
variance <= mean), sampled by inverse CDF from common uniforms (so more demand never lowers the risk
on any path). Stock is consumed FEFO: usable batches stop counting from their expiry date; PENDING
incoming shipments are added at the start of their expected day (overdue ones tomorrow). Units of
APPROVED (not yet dispatched) transfers out of a facility are not available to it, so on_hand and
days_of_cover are net of them.
Stockout day = first day k (0 = today) on which demand cannot be met, i.e. cumulative demand
exceeds the available stock. stockout date = sim_date + k.
"""

from __future__ import annotations

import math
from datetime import date
from typing import TYPE_CHECKING, Any

import numpy as np
from scipy import stats
from sqlalchemy import insert, select

from app.db.models import Batch, Facility, IncomingShipment, Medicine, StockoutRisk, TransferProposal
from app.engines.common import lead_time_days, rng_for
from app.engines.forecast import Z90, ensure_forecasts
from app.engines.params import LEVEL_SEVERITY, VED_WEIGHT

if TYPE_CHECKING:
    from app.engines.pipeline import PipelineContext

LEVEL_RANK = LEVEL_SEVERITY  # severity weight (higher = worse); the what-if router reads this name
COVER_WINDOW_DAYS = 14  # daily_p50 = mean forecast P50 over the next 14 days


def demand_moments(p10: np.ndarray, p50: np.ndarray, p90: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Daily demand mean and variance from the forecast band: mean = P50, sd = (P90 - P10) / (2 x z90)."""
    mean = np.maximum(np.asarray(p50, dtype=float), 0.0)
    sigma = np.maximum(np.asarray(p90, dtype=float) - np.asarray(p10, dtype=float), 0.0) / (2.0 * Z90)
    return mean, sigma**2


def sample_demand(rng: np.random.Generator, mean: np.ndarray, var: np.ndarray, paths: int) -> np.ndarray:
    """(paths, H) integer demand by inverse CDF: NB(mean, var) when var > mean, else Poisson(mean)."""
    H = len(mean)
    U = rng.random((paths, H))
    out = np.zeros((paths, H))
    active = mean > 0
    if not active.any():
        return out
    nb = active & (var > mean * (1.0 + 1e-9))
    sd = np.sqrt(np.maximum(var, mean))
    K = int(math.ceil(float(np.max(mean + 12.0 * sd)) + 10))
    grid = np.arange(K + 1)[None, :]
    cdf = np.ones((H, K + 1))
    pois = active & ~nb
    if pois.any():
        cdf[pois] = stats.poisson.cdf(grid, mean[pois][:, None])
    if nb.any():
        m = mean[nb]
        n = m * m / (var[nb] - m)
        cdf[nb] = stats.nbinom.cdf(grid, n[:, None], (n / (n + m))[:, None])
    cdf[:, -1] = 1.0
    for k in np.flatnonzero(active):
        out[:, k] = np.searchsorted(cdf[k], U[:, k], side="left")
    return out


def simulate_stock(
    demand: np.ndarray, batches: list[tuple[int, float]], incoming: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """FEFO stock simulation for all paths.

    demand (P, H); batches = [(expiry_day, qty)] sorted by expiry, usable while day < expiry_day;
    incoming (H,) units arriving at the start of each day. Returns (stockout_day (P,) with inf = none,
    end-of-day stock level (P, H)).
    """
    P, H = demand.shape
    exp_day = [int(e) for e, _ in batches]
    stock = np.tile(np.array([float(q) for _, q in batches]), (P, 1)) if batches else np.zeros((P, 0))
    pool = np.zeros(P)
    stockout = np.full(P, np.inf)
    level = np.empty((P, H))
    for k in range(H):
        rem = demand[:, k].copy()
        if incoming[k]:
            pool += incoming[k]
        for b, e in enumerate(exp_day):
            if e <= k:
                stock[:, b] = 0.0
                continue
            take = np.minimum(stock[:, b], rem)
            stock[:, b] -= take
            rem -= take
        take = np.minimum(pool, rem)
        pool -= take
        rem -= take
        hit = (rem > 1e-9) & np.isinf(stockout)
        stockout[hit] = k
        level[:, k] = stock.sum(axis=1) + pool
    return stockout, level


def _quantile_day(days: np.ndarray, q: float) -> float | None:
    """Inverted-CDF percentile of the stockout day; None when it is beyond the horizon (infinite)."""
    s = np.sort(days)
    v = s[max(0, int(math.ceil(q * len(s))) - 1)]
    return None if not np.isfinite(v) else float(v)


def risk_level(
    p7: float, p14: float, p30: float, on_hand: float, incoming_within_lt: float, demand_over_lt: float
) -> str:
    """CRITICAL when P(stockout in 7 days) >= 0.5 or stock + incoming within the lead time is below its demand;
    HIGH / MEDIUM when the 14 / 30-day probability is >= 0.5; LOW otherwise.
    """
    if p7 >= 0.5 or (on_hand + incoming_within_lt) < demand_over_lt:
        return "CRITICAL"
    if p14 >= 0.5:
        return "HIGH"
    if p30 >= 0.5:
        return "MEDIUM"
    return "LOW"


def assess(
    p10: np.ndarray,
    p50: np.ndarray,
    p90: np.ndarray,
    batches: list[tuple[int, float]],
    incoming: np.ndarray,
    lead_time: float,
    paths: int,
    rng: np.random.Generator,
) -> dict[str, Any]:
    """Risk numbers for one series (pure function; used by the step and by tests)."""
    H = len(p50)
    mean, var = demand_moments(p10, p50, p90)
    demand = sample_demand(rng, mean, var, paths)
    stockout, level = simulate_stock(demand, batches, incoming)
    on_hand = float(sum(q for e, q in batches if e > 0))
    w = min(COVER_WINDOW_DAYS, H)
    daily = float(mean[:w].mean()) if w else 0.0
    lt_days = max(1, int(math.ceil(lead_time)))
    demand_lt = float(mean[: min(lt_days, H)].mean()) * lead_time if H else 0.0
    inc_lt = float(incoming[: min(int(math.floor(lead_time)) + 1, H)].sum())
    p7, p14, p30 = (float(np.mean(stockout < d)) for d in (7, 14, 30))
    lvl_q = np.percentile(level, [10, 50, 90], axis=0)
    return {
        "on_hand": on_hand,
        "daily_p50": daily,
        "days_of_cover": (on_hand / daily) if daily > 0 else None,
        "p7": p7,
        "p14": p14,
        "p30": p30,
        "days_p10": _quantile_day(stockout, 0.10),
        "days_p50": _quantile_day(stockout, 0.50),
        "days_p90": _quantile_day(stockout, 0.90),
        "level": risk_level(p7, p14, p30, on_hand, inc_lt, demand_lt),
        "projected": lvl_q,
    }


def sort_score(level: str, p7: float, p14: float, p30: float, ved_class: str) -> float:
    """Priority of a risk: (level severity + mean of the 7 / 14 / 30-day probabilities) x VED weight."""
    urgency = LEVEL_SEVERITY[level] + (p7 + p14 + p30) / 3.0
    return VED_WEIGHT.get(ved_class, 1.0) * urgency


def load_stock(
    session: Any, sim_date: date, horizon: int
) -> tuple[dict[tuple[int, int], list[tuple[int, float]]], dict[tuple[int, int], np.ndarray]]:
    """Usable batches [(expiry_day, qty)] sorted FEFO, and pending incoming per day (overdue -> tomorrow).

    Units of APPROVED transfers out of a facility (not dispatched yet) are no longer available to it:
    they are taken off the proposal's batch first, then FEFO (the receiver already counts them as a
    PENDING incoming shipment).
    """
    with_ids: dict[tuple[int, int], list[list[float]]] = {}
    rows = session.execute(
        select(Batch.facility_id, Batch.medicine_id, Batch.expiry_date, Batch.qty_on_hand, Batch.id)
        .where(Batch.qty_on_hand > 0, Batch.expiry_date > sim_date)
        .order_by(Batch.expiry_date, Batch.id)
    ).all()
    for f, m, exp, qty, bid in rows:
        with_ids.setdefault((int(f), int(m)), []).append([float((exp - sim_date).days), float(qty), int(bid)])
    for f, m, bid, qty in session.execute(
        select(
            TransferProposal.from_facility_id,
            TransferProposal.medicine_id,
            TransferProposal.batch_id,
            TransferProposal.qty,
        ).where(TransferProposal.status == "APPROVED")
    ).all():
        bl = with_ids.get((int(f), int(m)), [])
        left = float(qty or 0)
        for b in sorted(bl, key=lambda b: (b[2] != bid, b[0], b[2])):  # the proposal's batch first, then FEFO
            take = min(b[1], left)
            b[1] -= take
            left -= take
            if left <= 0:
                break
    batches: dict[tuple[int, int], list[tuple[int, float]]] = {
        key: [(int(e), q) for e, q, _bid in bl if q > 0] for key, bl in with_ids.items()
    }
    incoming: dict[tuple[int, int], np.ndarray] = {}
    for f, m, exp_date, qty in session.execute(
        select(
            IncomingShipment.facility_id,
            IncomingShipment.medicine_id,
            IncomingShipment.expected_date,
            IncomingShipment.qty,
        ).where(IncomingShipment.status == "PENDING")
    ).all():
        k = (exp_date - sim_date).days
        k = 1 if k < 0 else k
        if k >= horizon or not qty or qty <= 0:
            continue
        arr = incoming.setdefault((int(f), int(m)), np.zeros(horizon))
        arr[k] += float(qty)
    return batches, incoming


def run_step(ctx: PipelineContext) -> dict[str, Any]:
    """Pipeline step "risk": Monte-Carlo stockout probability for every facility x medicine.

    Reads this run's forecasts, usable batches (nothing counts after its expiry date), PENDING incoming
    shipments and APPROVED transfers out, simulates params.mc_paths demand paths over the forecast horizon
    and writes one stockout_risks row per series: stockout probability at 7, 14 and 30 days, days of cover,
    risk level and the projected stock band. Returns the number of series per level.
    """
    s = ctx.session
    bundle = ensure_forecasts(ctx)
    H = len(bundle.dates)
    paths = max(1, int(ctx.params.mc_paths))  # guard against a zero/negative setting
    facilities = {f.id: f for f in s.scalars(select(Facility))}
    medicines = {m.id: m for m in s.scalars(select(Medicine))}
    batches, incoming = load_stock(s, ctx.sim_date, H)
    lt_cache: dict[tuple[int, int], float] = {}
    rows: list[dict[str, Any]] = []
    out: dict[tuple[int, int], dict[str, Any]] = {}
    counts = dict.fromkeys(LEVEL_SEVERITY, 0)
    for key, fc in bundle.series.items():
        fid, mid = key
        fac, med = facilities.get(fid), medicines.get(mid)
        if fac is None or med is None:
            continue
        b = batches.get(key, [])
        inc = incoming.get(key, np.zeros(H))
        if not b and not inc.any() and float(np.sum(fc["p50"])) <= 0:
            continue  # nothing stocked, nothing expected, no demand
        lt = lt_cache.get(key)
        if lt is None:
            lt = float(lead_time_days(s, fac, mid, ctx.params)[0])
            lt_cache[key] = lt
        r = assess(fc["p10"], fc["p50"], fc["p90"], b, inc, lt, paths, rng_for(ctx.sim_date, "risk", fid, mid))
        score = sort_score(r["level"], r["p7"], r["p14"], r["p30"], med.ved_class)
        counts[r["level"]] += 1
        proj = r["projected"]
        projected = [
            {
                "date": d.isoformat(),
                "p10": round(float(proj[0, k]), 1),
                "p50": round(float(proj[1, k]), 1),
                "p90": round(float(proj[2, k]), 1),
            }
            for k, d in enumerate(bundle.dates)
        ]
        row = {
            "run_id": ctx.run_id,
            "facility_id": fid,
            "medicine_id": mid,
            "on_hand": int(round(r["on_hand"])),
            "incoming_qty": int(round(float(inc.sum()))),
            "daily_p50": round(r["daily_p50"], 4),
            "days_of_cover": None if r["days_of_cover"] is None else round(r["days_of_cover"], 2),
            "lead_time_days": round(lt, 2),
            "p_stockout_7d": round(r["p7"], 4),
            "p_stockout_14d": round(r["p14"], 4),
            "p_stockout_30d": round(r["p30"], 4),
            "days_p10": r["days_p10"],
            "days_p50": r["days_p50"],
            "days_p90": r["days_p90"],
            "level": r["level"],
            "sort_score": round(score, 4),
            "projected_stock": projected,
        }
        rows.append(row)
        out[key] = {k: v for k, v in row.items() if k not in ("run_id", "projected_stock")}
    if rows:
        s.execute(insert(StockoutRisk), rows)
    return {
        "series": len(rows),
        "levels": counts,
        "paths": paths,
        "horizon_days": H,
        "warehouse_series": sum(1 for (f, _m) in out if facilities[f].type == "WAREHOUSE"),
    }
