"""Pipeline step "surplus": units a facility can safely share.

    shareable = on_hand - P90 demand over (lead time + review period) - safety_stock - reserved   (>= 0)
    safety_stock = z * sigma_daily * sqrt(L)
    reserved = units of APPROVED transfer proposals out of this facility for the medicine
               (units reserved from a specific near-expiry batch are also taken off that batch's offer)

Near-expiry units that the FEFO projection says will expire unused are fully shareable (reason
NEAR_EXPIRY, one row per batch, offered first), but never beyond on_hand - safety_stock - reserved:
a donor never gives away its own safety stock. P90 over the cover period is the 90 % quantile of the
summed daily demand (normal approximation from the forecast P50 and P10-P90 spread).
The district warehouse is excluded (DECISIONS D5).

Cold-chain failure: a facility whose fridge is offline cannot keep cold-chain stock, so
every unit of a cold-chain medicine there that is not already committed is shareable (reason
COLD_CHAIN, one row per batch with enough shelf life to move); it keeps no safety stock of it.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

import numpy as np
from sqlalchemy import func, insert, select

from app.db.models import Batch, Facility, Medicine, Surplus, TransferProposal
from app.engines.common import lead_time_days
from app.engines.expiry import cumulative_demand, fefo_projection
from app.engines.forecast import Z90, ensure_forecasts

if TYPE_CHECKING:
    from app.engines.pipeline import PipelineContext

COLD_CHAIN = "COLD_CHAIN"  # surplus.reason for stock evacuated from a facility whose fridge is offline


def _floor(x: float) -> int:
    return int(math.floor(x + 1e-9))


def shareable_split(
    on_hand: float, near_expiry: list[tuple[int, int]], p90_cover: float, safety_stock: float, reserved: float
) -> tuple[list[tuple[int, int]], int]:
    """Pure rule. near_expiry = [(batch_id, units expiring unused)] in FEFO order.

    Returns ([(batch_id, shareable units)], excess units). Invariant:
    sum(near-expiry shares) + excess <= max(0, on_hand - safety_stock - reserved).
    """
    cap = max(0, _floor(on_hand - safety_stock - reserved))
    left = cap
    shares: list[tuple[int, int]] = []
    for bid, units in near_expiry:
        u = min(max(int(units), 0), left)
        if u > 0:
            shares.append((bid, u))
            left -= u
    ne_total = cap - left
    excess = max(0, _floor(on_hand - ne_total - p90_cover - safety_stock - reserved))
    return shares, min(excess, left)


def p90_over(p10: np.ndarray, p50: np.ndarray, p90: np.ndarray, days: float) -> float:
    """90 % quantile of total demand over `days` (fractional days pro-rated)."""
    if days <= 0 or len(p50) == 0:
        return 0.0
    c = min(max(1, int(math.ceil(days))), len(p50))
    frac = days / c
    mean = float(np.sum(np.maximum(p50[:c], 0.0))) * frac
    sigma = np.maximum(np.asarray(p90[:c]) - np.asarray(p10[:c]), 0.0) / (2.0 * Z90)
    sd = math.sqrt(float(np.sum(sigma**2)) * frac)
    return mean + Z90 * sd


def _near_expiry_fallback(ctx: PipelineContext, bundle: Any) -> dict[tuple[int, int], list[dict[str, Any]]]:
    """FEFO at-risk units when the expiry step did not run in this pipeline."""
    rows = ctx.session.execute(
        select(Batch.id, Batch.facility_id, Batch.medicine_id, Batch.expiry_date, Batch.qty_on_hand).where(
            Batch.qty_on_hand > 0
        )
    ).all()
    by_key: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for bid, f, m, exp, qty in rows:
        by_key.setdefault((int(f), int(m)), []).append(
            {"id": int(bid), "qty": float(qty), "days_to_expiry": (exp - ctx.sim_date).days}
        )
    out: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for key, bl in by_key.items():
        fc = bundle.series.get(key)
        cum = cumulative_demand(fc["p50"] if fc else np.zeros(1))
        out[key] = [
            {
                "batch_id": b["id"],
                "days_to_expiry": b["days_to_expiry"],
                "units_at_risk": b["units_at_risk"],
                "action": None,
            }
            for b in fefo_projection(bl, cum)
        ]
    return out


def _cold_chain_evacuation(
    ctx: PipelineContext,
    fac: Facility,
    med: Medicine,
    oh: float,
    res: float,
    reserved_batch: dict[int, int],
    rows: list[dict[str, Any]],
    cache: dict[tuple[int, int], dict[str, Any]],
) -> int:
    """Fridge offline: all uncommitted cold-chain stock with enough shelf life to move is shareable."""
    min_shelf = int(med.min_remaining_shelf_days or ctx.params.min_remaining_shelf_days)
    batches = ctx.session.execute(
        select(Batch.id, Batch.expiry_date, Batch.qty_on_hand)
        .where(
            Batch.facility_id == fac.id,
            Batch.medicine_id == med.id,
            Batch.qty_on_hand > 0,
            Batch.expiry_date > ctx.sim_date,
        )
        .order_by(Batch.expiry_date, Batch.id)
    ).all()
    left = max(0, _floor(oh - res))
    shares: list[tuple[int, int]] = []
    for bid, exp, qty in batches:
        if (exp - ctx.sim_date).days <= min_shelf:
            continue  # cannot reach anyone with enough shelf life: written off, not moved
        u = min(max(0, int(qty) - reserved_batch.get(int(bid), 0)), left)
        if u > 0:
            shares.append((int(bid), u))
            left -= u
    for bid, u in shares:
        rows.append(
            {
                "run_id": ctx.run_id,
                "facility_id": fac.id,
                "medicine_id": med.id,
                "batch_id": bid,
                "shareable_units": int(u),
                "reason": COLD_CHAIN,
                "idle_days": None,
            }
        )
    total = sum(u for _, u in shares)
    cache[(fac.id, med.id)] = {
        "on_hand": oh,
        "safety_stock": 0.0,
        "p90_cover_demand": 0.0,
        "cover_days": 0.0,
        "lead_time_days": 0.0,
        "reserved": res,
        "near_expiry": [],
        "excess": 0,
        "cold_chain": shares,
        "shareable_units": total,
        "idle_days": None,
    }
    return total


def run_step(ctx: PipelineContext) -> dict[str, Any]:
    """Pipeline step "surplus": units each facility can share without risking its own demand.

    Reads this run's forecasts, the expiry projection (recomputed when the expiry step did not run), usable
    stock and APPROVED transfers out. Writes surplus rows: NEAR_EXPIRY units per batch that would expire
    unused, EXCESS units above P90 demand over lead time + review period plus safety stock, and COLD_CHAIN
    units at a facility whose fridge is offline. A donor never shares its safety stock and the district
    warehouse is never a donor. Returns the units by reason.
    """
    s = ctx.session
    p = ctx.params
    bundle = ensure_forecasts(ctx)
    hist = bundle.history
    facilities = {f.id: f for f in s.scalars(select(Facility))}
    medicines = {m.id: m for m in s.scalars(select(Medicine))}
    expiry = ctx.cache.get("expiry")
    if expiry is None:
        expiry = _near_expiry_fallback(ctx, bundle)
    on_hand: dict[tuple[int, int], float] = {}
    for f, m, qty in s.execute(
        select(Batch.facility_id, Batch.medicine_id, func.sum(Batch.qty_on_hand))
        .where(Batch.qty_on_hand > 0, Batch.expiry_date > ctx.sim_date)
        .group_by(Batch.facility_id, Batch.medicine_id)
    ).all():
        on_hand[(int(f), int(m))] = float(qty or 0)
    reserved: dict[tuple[int, int], float] = {}
    reserved_batch: dict[int, int] = {}  # APPROVED units already leaving a specific batch
    for f, m, bid, qty in s.execute(
        select(
            TransferProposal.from_facility_id,
            TransferProposal.medicine_id,
            TransferProposal.batch_id,
            TransferProposal.qty,
        ).where(TransferProposal.status == "APPROVED")
    ).all():
        reserved[(int(f), int(m))] = reserved.get((int(f), int(m)), 0.0) + float(qty or 0)
        if bid is not None:
            reserved_batch[int(bid)] = reserved_batch.get(int(bid), 0) + int(qty or 0)

    rows: list[dict[str, Any]] = []
    cache: dict[tuple[int, int], dict[str, Any]] = {}
    totals = {"near_expiry_units": 0, "excess_units": 0, "cold_chain_units": 0}
    for key, oh in on_hand.items():
        fid, mid = key
        fac, med = facilities.get(fid), medicines.get(mid)
        if fac is None or med is None or fac.type == "WAREHOUSE" or oh <= 0:
            continue
        if med.cold_chain and not fac.fridge_online:
            totals["cold_chain_units"] += _cold_chain_evacuation(
                ctx, fac, med, oh, reserved.get(key, 0.0), reserved_batch, rows, cache
            )
            continue
        fc = bundle.series.get(key)
        if fc is None:
            continue
        lt = float(lead_time_days(s, fac, mid, p)[0])
        cover_days = lt + float(p.review_period_days)
        p90_cover = p90_over(fc["p10"], fc["p50"], fc["p90"], cover_days)
        ss = float(p.z) * float(fc["sd_daily"]) * math.sqrt(max(lt, 0.0))
        res = reserved.get(key, 0.0)
        min_shelf = int(med.min_remaining_shelf_days or p.min_remaining_shelf_days)
        # units an APPROVED transfer already takes out of a near-expiry batch are not offered again
        ne = [
            (int(b["batch_id"]), int(b["units_at_risk"]) - reserved_batch.get(int(b["batch_id"]), 0))
            for b in sorted(expiry.get(key, []), key=lambda b: (b["days_to_expiry"], b["batch_id"]))
            if b["units_at_risk"] > 0 and b["days_to_expiry"] > min_shelf and b.get("action") != "WRITE_OFF"
        ]
        ne = [(bid, u) for bid, u in ne if u > 0]
        shares, excess = shareable_split(oh, ne, p90_cover, ss, res)
        issued_idx = np.flatnonzero(hist.issued[hist.index[key]] > 0) if key in hist.index else np.array([])
        idle = (ctx.sim_date - hist.date_at(int(issued_idx[-1]))).days if issued_idx.size else None
        for bid, u in shares:
            rows.append(
                {
                    "run_id": ctx.run_id,
                    "facility_id": fid,
                    "medicine_id": mid,
                    "batch_id": bid,
                    "shareable_units": int(u),
                    "reason": "NEAR_EXPIRY",
                    "idle_days": idle,
                }
            )
        if excess > 0:
            rows.append(
                {
                    "run_id": ctx.run_id,
                    "facility_id": fid,
                    "medicine_id": mid,
                    "batch_id": None,
                    "shareable_units": int(excess),
                    "reason": "EXCESS",
                    "idle_days": idle,
                }
            )
        ne_total = sum(u for _, u in shares)
        totals["near_expiry_units"] += ne_total
        totals["excess_units"] += excess
        cache[key] = {
            "on_hand": oh,
            "safety_stock": ss,
            "p90_cover_demand": p90_cover,
            "cover_days": cover_days,
            "lead_time_days": lt,
            "reserved": res,
            "near_expiry": shares,
            "excess": excess,
            "shareable_units": ne_total + excess,
            "idle_days": idle,
        }
    if rows:
        s.execute(insert(Surplus), rows)
    return {
        "series": len(cache),
        "rows": len(rows),
        "donor_series": sum(1 for v in cache.values() if v["shareable_units"] > 0),
        **totals,
        "z": p.z,
        "review_period_days": p.review_period_days,
    }
