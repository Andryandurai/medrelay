"""What-if stockout risk for one facility x medicine (docs/engines/impact.md).

GET /api/v1/whatif/risk?facility_id=&medicine_id=&demand_mult=1.0&lead_time_days=&on_hand_delta=0&incoming_delta=0

Re-runs the risk engine's Monte Carlo (app.engines.risk: sample_demand, simulate_stock, risk_level) for ONE
series with the latest run's forecast quantiles and the CURRENT stock, once as the baseline and once with
the modified inputs. Both runs use the SAME demand paths (the risk step's RNG key
rng_for(sim_date, "risk", facility, medicine), so the baseline reproduces the risk engine): the scenario
differs only by its inputs (common random numbers), which makes the deltas exact paired differences and
the response monotone by construction:
- demand_mult m scales every simulated demand path with unbiased stochastic rounding D' = floor(m * D + U),
  U ~ U(0, 1) drawn once per path and day (after the risk step's draws) and shared by every multiplier:
  E[D'] = m * D, and D' is nondecreasing in m on every path, so more demand never lowers P(stockout). (Round
  half-up, floor(m * D + 0.5), was biased for the small daily counts of most series: x1.2 was realised as
  x0.94 of the request on the median series and as x1.0, i.e. no change, on some; review finding.);
- on_hand_delta > 0 adds a lot that does not expire within the horizon; < 0 removes units FEFO;
- incoming_delta > 0 adds one delivery arriving after the (scenario) lead time; < 0 removes pending units,
  latest arrivals first;
- lead_time_days replaces the lead time used by the CRITICAL rule (stock + incoming within the lead time
  must cover the expected lead-time demand).
Also returns the smallest extra stock that brings P(stockout within 14 days) to <= 5% (bisection, valid
because P(stockout) is nonincreasing in extra stock on common paths).

Read-only (nothing is written). Pharmacists may only query their own facility. Simulated data; decision
support for stock planning only, no clinical advice.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import IdQuery, run_sim_date, scoped_facility
from app.core.rbac import get_current_user
from app.db.models import Facility, Forecast, Medicine, StockoutRisk, User
from app.db.session import get_db
from app.engines import risk
from app.engines.common import lead_time_days as lead_time_for
from app.engines.common import rng_for
from app.engines.params import load_params
from app.engines.pipeline import latest_run_id
from app.engines.refs import facility_ref, medicine_ref

router = APIRouter(prefix="/whatif", tags=["whatif"])

LABEL = "What-if on simulated data (stock planning support, not a prediction and not clinical advice)"
TARGET_P14 = 0.05  # target used by units_for_target: P(stockout within 14 days) <= 5%
TARGET_DAYS = 14
MAX_DELTA = 1_000_000
METHOD = (
    "Risk-engine Monte Carlo re-run for one series: baseline and scenario share the same demand paths "
    "(common random numbers, the risk step's RNG key), so every delta is a paired difference; "
    "demand_mult scales each path with unbiased stochastic rounding floor(m x D + U) (U shared by every "
    "multiplier), stock changes are applied FEFO / as a non-expiring lot."
)


@dataclass
class SeriesInputs:
    """Inputs of one facility x medicine series: forecast quantiles, FEFO batches, incoming stock, lead time."""

    dates: list[date]
    p10: np.ndarray
    p50: np.ndarray
    p90: np.ndarray
    batches: list[tuple[int, float]]  # [(expiry day, qty)] FEFO order
    incoming: np.ndarray  # (H,) units arriving at the start of each day
    lead_time: float


# ---------------------------------------------------------------- pure functions (unit-tested)


def apply_on_hand_delta(batches: list[tuple[int, float]], delta: float, horizon: int) -> list[tuple[int, float]]:
    """delta > 0: add a lot that does not expire within the horizon; delta < 0: remove units FEFO."""
    out = [(int(e), float(q)) for e, q in batches if q > 0]
    if delta > 0:
        out.append((int(horizon) + 1, float(delta)))
    elif delta < 0:
        left = -float(delta)
        kept: list[tuple[int, float]] = []
        for e, q in out:
            take = min(q, left)
            left -= take
            if q - take > 0:
                kept.append((e, q - take))
        out = kept
    return out


def apply_incoming_delta(incoming: np.ndarray, delta: float, arrival_day: int) -> np.ndarray:
    """delta > 0: one extra delivery on arrival_day; delta < 0: remove pending units, latest arrivals first."""
    inc = np.asarray(incoming, dtype=float).copy()
    if not inc.size:
        return inc
    if delta > 0:
        inc[min(max(0, int(arrival_day)), inc.size - 1)] += float(delta)
    elif delta < 0:
        left = -float(delta)
        for k in range(inc.size - 1, -1, -1):
            if left <= 0:
                break
            take = min(inc[k], left)
            inc[k] -= take
            left -= take
    return inc


def scale_paths(paths: np.ndarray, mult: float, u: np.ndarray | float = 0.5) -> np.ndarray:
    """Demand paths x mult, rounded floor(mult x D + u) (nondecreasing in mult on every path for a fixed u;
    mult = 1 is the identity for integer paths). The endpoint passes u ~ U(0, 1), one per path and day, shared
    by every multiplier: unbiased stochastic rounding, E = mult x D. u = 0.5 is round half-up (biased for the
    small daily counts of most series)."""
    if mult == 1.0:
        return paths
    return np.floor(np.asarray(paths, dtype=float) * float(mult) + u)


def evaluate(
    paths: np.ndarray, mean: np.ndarray, batches: list[tuple[int, float]], incoming: np.ndarray, lead_time: float
) -> dict[str, Any]:
    """The risk engine's per-series numbers (same formulas as app.engines.risk.assess) for given demand paths."""
    H = int(mean.size)
    stockout, level = risk.simulate_stock(paths, batches, incoming)
    on_hand = float(sum(q for e, q in batches if e > 0))
    w = min(risk.COVER_WINDOW_DAYS, H)
    daily = float(mean[:w].mean()) if w else 0.0
    lt_days = max(1, int(math.ceil(lead_time)))
    demand_lt = float(mean[: min(lt_days, H)].mean()) * lead_time if H else 0.0
    inc_lt = float(incoming[: min(int(math.floor(lead_time)) + 1, H)].sum())
    p7, p14, p30 = (float(np.mean(stockout < d)) for d in (7, 14, 30))
    return {
        "on_hand": on_hand,
        "incoming_qty": float(np.sum(incoming)),
        "daily_p50": daily,
        "days_of_cover": (on_hand / daily) if daily > 0 else None,
        "lead_time_days": float(lead_time),
        "p7": p7,
        "p14": p14,
        "p30": p30,
        "days_p10": risk._quantile_day(stockout, 0.10),
        "days_p50": risk._quantile_day(stockout, 0.50),
        "days_p90": risk._quantile_day(stockout, 0.90),
        "level": risk.risk_level(p7, p14, p30, on_hand, inc_lt, demand_lt),
        "projected": np.percentile(level, [10, 50, 90], axis=0),
    }


def units_for_target(
    paths: np.ndarray,
    batches: list[tuple[int, float]],
    incoming: np.ndarray,
    days: int = TARGET_DAYS,
    target: float = TARGET_P14,
) -> int:
    """Smallest extra non-expiring stock x with P(stockout within `days`) <= target on these paths (bisection;
    valid because adding stock never makes a path stock out earlier)."""
    d = min(int(days), paths.shape[1])
    if d <= 0:
        return 0
    sub, inc = paths[:, :d], np.asarray(incoming, dtype=float)[:d]

    def p_at(x: int) -> float:
        so, _lvl = risk.simulate_stock(sub, apply_on_hand_delta(batches, x, d), inc)
        return float(np.mean(so < d))

    if p_at(0) <= target:
        return 0
    hi = int(math.ceil(float(sub.sum(axis=1).max()))) + 1  # covers every path's whole-window demand
    lo = 0  # p_at(lo) > target, p_at(hi) <= target
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if p_at(mid) <= target:
            hi = mid
        else:
            lo = mid
    return hi


def _row(r: dict[str, Any], sim_date: date, dates: list[date], ved: str) -> dict[str, Any]:
    days_p50 = r["days_p50"]
    proj = r["projected"]
    return {
        "on_hand": int(round(r["on_hand"])),
        "incoming_qty": int(round(r["incoming_qty"])),
        "daily_p50": round(r["daily_p50"], 4),
        "days_of_cover": None if r["days_of_cover"] is None else round(r["days_of_cover"], 2),
        "lead_time_days": round(r["lead_time_days"], 2),
        "p_stockout_7d": round(r["p7"], 4),
        "p_stockout_14d": round(r["p14"], 4),
        "p_stockout_30d": round(r["p30"], 4),
        "days_p10": r["days_p10"],
        "days_p50": days_p50,
        "days_p90": r["days_p90"],
        "stockout_date_p50": (sim_date + timedelta(days=int(days_p50))).isoformat() if days_p50 is not None else None,
        "level": r["level"],
        "sort_score": round(risk.sort_score(r["level"], r["p7"], r["p14"], r["p30"], ved), 4),
        "projected_stock": [
            {
                "date": d.isoformat(),
                "p10": round(float(proj[0, k]), 1),
                "p50": round(float(proj[1, k]), 1),
                "p90": round(float(proj[2, k]), 1),
            }
            for k, d in enumerate(dates)
        ],
    }


def _diff(a: float | None, b: float | None, nd: int = 4) -> float | None:
    return None if a is None or b is None else round(float(b) - float(a), nd)


def compute_whatif(
    inp: SeriesInputs,
    sim_date: date,
    rng: np.random.Generator,
    paths: int,
    ved: str,
    *,
    demand_mult: float = 1.0,
    lead_time_days: float | None = None,
    on_hand_delta: float = 0.0,
    incoming_delta: float = 0.0,
) -> dict[str, Any]:
    """Baseline vs scenario on common demand paths (pure; used by the endpoint and the tests)."""
    H = len(inp.dates)
    mean, var = risk.demand_moments(inp.p10, inp.p50, inp.p90)
    base_paths = risk.sample_demand(rng, mean, var, paths)
    # rounding uniforms for demand_mult, drawn AFTER the risk step's draws (the baseline paths stay the engine's)
    # and independent of the scenario inputs, so every multiplier of a series shares them (monotone in m)
    u = rng.random(base_paths.shape)
    lt_s = float(lead_time_days) if lead_time_days is not None else inp.lead_time
    arrival = min(max(1, int(math.ceil(lt_s))), max(0, H - 1))
    b_batches, b_inc = inp.batches, inp.incoming
    s_batches = apply_on_hand_delta(inp.batches, on_hand_delta, H)
    s_inc = apply_incoming_delta(inp.incoming, incoming_delta, arrival)
    s_paths = scale_paths(base_paths, demand_mult, u)
    base = evaluate(base_paths, mean, b_batches, b_inc, inp.lead_time)
    scen = evaluate(s_paths, mean * float(demand_mult), s_batches, s_inc, lt_s)
    b_row, s_row = _row(base, sim_date, inp.dates, ved), _row(scen, sim_date, inp.dates, ved)
    delta = {
        k: _diff(b_row[k], s_row[k])
        for k in (
            "on_hand",
            "incoming_qty",
            "daily_p50",
            "days_of_cover",
            "lead_time_days",
            "p_stockout_7d",
            "p_stockout_14d",
            "p_stockout_30d",
            "days_p10",
            "days_p50",
            "days_p90",
            "sort_score",
        )
    }
    delta["level_from"], delta["level_to"] = b_row["level"], s_row["level"]
    delta["level_rank_change"] = risk.LEVEL_RANK[s_row["level"]] - risk.LEVEL_RANK[b_row["level"]]
    return {
        "inputs": {
            "demand_mult": float(demand_mult),
            "lead_time_days": round(lt_s, 2),
            "baseline_lead_time_days": round(inp.lead_time, 2),
            "on_hand_delta": on_hand_delta,
            "incoming_delta": incoming_delta,
            "incoming_delta_date": (sim_date + timedelta(days=arrival)).isoformat() if incoming_delta > 0 else None,
            "paths": int(paths),
            "horizon_days": H,
        },
        "baseline": b_row,
        "scenario": s_row,
        "delta": delta,
        "units_for_target": {
            "target": f"P(stockout within {TARGET_DAYS} days) <= {TARGET_P14:g}",
            "baseline_extra_units": units_for_target(base_paths, b_batches, b_inc),
            "scenario_extra_units": units_for_target(s_paths, s_batches, s_inc),
        },
    }


# ---------------------------------------------------------------- DB loading + endpoint


def load_series(db: Session, run_id: str, sim_date: date, fac: Facility, medicine_id: int) -> SeriesInputs | None:
    """The what-if inputs of one series from a run, or None when the run has no forecast for it."""
    rows = db.execute(
        select(Forecast.date, Forecast.p10, Forecast.p50, Forecast.p90)
        .where(Forecast.run_id == run_id, Forecast.facility_id == fac.id, Forecast.medicine_id == medicine_id)
        .order_by(Forecast.date)
    ).all()
    if not rows:
        return None
    H = len(rows)
    batches, incoming = risk.load_stock(db, sim_date, H)
    key = (fac.id, medicine_id)
    params = load_params(db)
    return SeriesInputs(
        dates=[r[0] for r in rows],
        p10=np.array([float(r[1]) for r in rows]),
        p50=np.array([float(r[2]) for r in rows]),
        p90=np.array([float(r[3]) for r in rows]),
        batches=batches.get(key, []),
        incoming=incoming.get(key, np.zeros(H)),
        lead_time=float(lead_time_for(db, fac, medicine_id, params)[0]),
    )


@router.get("/risk")
def whatif_risk(
    facility_id: IdQuery,
    medicine_id: IdQuery,
    demand_mult: float = Query(1.0, ge=0.0, le=5.0, description="Multiplier on every simulated demand path"),
    lead_time_days: float | None = Query(None, gt=0.0, le=180.0, description="Replenishment lead time override"),
    on_hand_delta: int = Query(0, ge=-MAX_DELTA, le=MAX_DELTA, description="+ adds a lot, - removes units FEFO"),
    incoming_delta: int = Query(
        0,
        ge=-MAX_DELTA,
        le=MAX_DELTA,
        description="+ extra delivery after the lead time, - removes pending units (latest first)",
    ),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Stockout risk of one series under changed demand or stock (pharmacists: 403 for another facility; 404/409)."""
    scoped_facility(user, facility_id)  # 403 for a pharmacist asking about another facility
    fac, med = db.get(Facility, facility_id), db.get(Medicine, medicine_id)
    if fac is None or med is None:
        raise HTTPException(404, "Unknown facility or medicine")
    run_id = latest_run_id(db)
    if run_id is None:
        raise HTTPException(409, "No engine run yet")
    sim_date = run_sim_date(db, run_id)
    inp = load_series(db, run_id, sim_date, fac, medicine_id)
    if inp is None:
        raise HTTPException(404, "No forecast for this facility and medicine in the latest run")
    params = load_params(db)
    paths = max(1, int(params.mc_paths))
    out = compute_whatif(
        inp,
        sim_date,
        rng_for(sim_date, "risk", facility_id, medicine_id),
        paths,
        med.ved_class or "E",
        demand_mult=demand_mult,
        lead_time_days=lead_time_days,
        on_hand_delta=on_hand_delta,
        incoming_delta=incoming_delta,
    )
    stored = db.scalars(
        select(StockoutRisk).where(
            StockoutRisk.run_id == run_id,
            StockoutRisk.facility_id == facility_id,
            StockoutRisk.medicine_id == medicine_id,
        )
    ).first()
    out_stored = (
        None
        if stored is None
        else {
            "level": stored.level,
            "p_stockout_7d": stored.p_stockout_7d,
            "p_stockout_14d": stored.p_stockout_14d,
            "p_stockout_30d": stored.p_stockout_30d,
            "days_p50": stored.days_p50,
            "on_hand": stored.on_hand,
        }
    )
    return {
        "label": LABEL,
        "run_id": run_id,
        "sim_date": sim_date.isoformat(),
        "facility": facility_ref(fac),
        "medicine": medicine_ref(med),
        **out,
        "stored": out_stored,
        "method": METHOD,
    }
