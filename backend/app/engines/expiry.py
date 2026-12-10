"""Pipeline step "expiry": FEFO expiry projection per batch.

Per facility x medicine the daily forecast P50 is projected (beyond the forecast horizon it continues
at the mean of the last 28 forecast days) and consumed by batches in expiry order (first expiry, first
out). A batch is usable on days k < days_to_expiry (k = 0 is today), so

    consumed_i = clip(D(t_i) - sum(consumed of earlier-expiring batches), 0, qty_i)

where D(t) is the cumulative P50 demand of the first t days. units_at_risk = qty - consumed.
Action rules: WRITE_OFF (expired, or at risk with fewer days left than the medicine's minimum remaining
shelf days) > TRANSFER (another non-warehouse facility would use the units before expiry, per its
forecast) > USE_FIRST (local demand before expiry could absorb the whole batch if it is dispensed
ahead of other stock) > RETURN (more than 90 days left: supplier return window) > NONE.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import date
from typing import TYPE_CHECKING, Any

import numpy as np
from sqlalchemy import insert, select

from app.db.models import Batch, ExpiryRisk, Facility, Medicine
from app.engines.forecast import ensure_forecasts

if TYPE_CHECKING:
    from app.engines.pipeline import PipelineContext

PROJECTION_DAYS = 365
RETURN_WINDOW_DAYS = 90
TRANSIT_DAYS = 1


def cumulative_demand(p50: np.ndarray, days: int = PROJECTION_DAYS) -> np.ndarray:
    """cum[t] = expected demand over days 0..t-1 (cum[0] = 0), length days + 1."""
    p50 = np.maximum(np.asarray(p50, dtype=float), 0.0)
    tail = float(p50[-28:].mean()) if len(p50) else 0.0
    ext = np.concatenate([p50[:days], np.full(max(0, days - len(p50)), tail)])
    return np.concatenate([[0.0], np.cumsum(ext)])


def fefo_projection(batches: list[dict[str, Any]], cum: np.ndarray) -> list[dict[str, Any]]:
    """batches: [{id, qty, days_to_expiry}] (any order). Returns the same dicts (FEFO order) with
    expected_consumed_before_expiry and units_at_risk."""
    out = []
    used = 0.0
    horizon = len(cum) - 1
    for b in sorted(batches, key=lambda x: (x["days_to_expiry"], x["id"])):
        qty = max(0.0, float(b["qty"]))
        t = int(b["days_to_expiry"])
        if t <= 0 or qty <= 0:
            consumed = 0.0
        else:
            consumed = min(max(float(cum[min(t, horizon)]) - used, 0.0), qty)
            used += consumed
        at_risk = int(round(qty - consumed))
        at_risk = min(max(at_risk, 0), int(qty))
        out.append({**b, "expected_consumed_before_expiry": consumed, "units_at_risk": at_risk})
    return out


def decide_action(
    days_to_expiry: int, units_at_risk: int, qty: float, min_shelf_days: int, own_cum: np.ndarray, can_transfer: bool
) -> str:
    if days_to_expiry <= 0:
        return "WRITE_OFF"
    if units_at_risk <= 0:
        return "NONE"
    if days_to_expiry < min_shelf_days:
        return "WRITE_OFF"
    if can_transfer:
        return "TRANSFER"
    if float(own_cum[min(days_to_expiry, len(own_cum) - 1)]) >= qty:
        return "USE_FIRST"
    if days_to_expiry > RETURN_WINDOW_DAYS:
        return "RETURN"
    return "NONE"


def _batches_by_series(
    rows: Sequence[Any], sim_date: date
) -> tuple[dict[tuple[int, int], list[dict[str, Any]]], dict[tuple[int, int], float]]:
    """Batch dicts per (facility, medicine), and the units per series that have not expired yet."""
    by_key: dict[tuple[int, int], list[dict[str, Any]]] = {}
    usable_on_hand: dict[tuple[int, int], float] = {}
    for bid, f, m, exp, qty in rows:
        key = (int(f), int(m))
        t = (exp - sim_date).days
        if t > 0:
            usable_on_hand[key] = usable_on_hand.get(key, 0.0) + float(qty)
        by_key.setdefault(key, []).append({"id": int(bid), "qty": float(qty), "days_to_expiry": t, "expiry_date": exp})
    return by_key, usable_on_hand


def _receivers_by_medicine(
    series_keys: Iterable[tuple[int, int]], facilities: dict[int, Facility]
) -> dict[int, list[int]]:
    """Non-warehouse facilities with a forecast, per medicine id: the possible receivers of a transfer."""
    receivers_by_med: dict[int, list[int]] = {}
    for f, m in series_keys:
        if f in facilities and facilities[f].type != "WAREHOUSE":
            receivers_by_med.setdefault(m, []).append(f)
    return receivers_by_med


def run_step(ctx: PipelineContext) -> dict[str, Any]:
    """Pipeline step "expiry": expected units lost to expiry, per batch.

    Reads this run's P50 forecasts and every batch with stock, consumes each series' batches in expiry order
    (FEFO) and writes one expiry_risk row per batch expiring within PROJECTION_DAYS: units and INR value at
    risk and the recommended action. A transfer is suggested only when another non-warehouse facility can use
    the units before they expire (transit and minimum shelf life on arrival, cold chain respected). The
    projection is kept in ctx.cache["expiry"] for the surplus step. Returns the totals and actions.
    """
    s = ctx.session
    sim_date: date = ctx.sim_date
    bundle = ensure_forecasts(ctx)
    facilities = {f.id: f for f in s.scalars(select(Facility))}
    medicines = {m.id: m for m in s.scalars(select(Medicine))}
    rows = s.execute(
        select(Batch.id, Batch.facility_id, Batch.medicine_id, Batch.expiry_date, Batch.qty_on_hand).where(
            Batch.qty_on_hand > 0
        )
    ).all()
    by_key, usable_on_hand = _batches_by_series(rows, sim_date)
    cum_cache: dict[tuple[int, int], np.ndarray] = {}

    def cum_for(key: tuple[int, int]) -> np.ndarray:
        c = cum_cache.get(key)
        if c is None:
            fc = bundle.series.get(key)
            c = cumulative_demand(fc["p50"] if fc else np.zeros(1))
            cum_cache[key] = c
        return c

    receivers_by_med = _receivers_by_medicine(bundle.series, facilities)

    def can_transfer(fid: int, med: Medicine, t: int, units: int) -> bool:
        if facilities[fid].type == "WAREHOUSE":
            return False  # the warehouse replenishes, it is not a redistribution donor (D5)
        min_shelf = int(med.min_remaining_shelf_days or ctx.params.min_remaining_shelf_days)
        usable_days = t - TRANSIT_DAYS - min_shelf
        if usable_days <= 0 or units <= 0:
            return False
        for g in receivers_by_med.get(med.id, []):
            if g == fid or (med.cold_chain and not facilities[g].has_cold_chain):
                continue
            c = cum_for((g, med.id))
            spare_need = float(c[min(usable_days, len(c) - 1)]) - usable_on_hand.get((g, med.id), 0.0)
            if spare_need >= 1.0:
                return True
        return False

    out_rows: list[dict[str, Any]] = []
    cache: dict[tuple[int, int], list[dict[str, Any]]] = {}
    actions: dict[str, int] = {}
    for key, blist in by_key.items():
        fid, mid = key
        med = medicines.get(mid)
        if med is None or fid not in facilities:
            continue
        cum = cum_for(key)
        projected = fefo_projection(blist, cum)
        min_shelf = int(med.min_remaining_shelf_days or ctx.params.min_remaining_shelf_days)
        for b in projected:
            t = int(b["days_to_expiry"])
            if t > PROJECTION_DAYS:
                continue
            action = decide_action(
                t,
                b["units_at_risk"],
                b["qty"],
                min_shelf,
                cum,
                b["units_at_risk"] > 0 and t > 0 and can_transfer(fid, med, t, b["units_at_risk"]),
            )
            b["action"] = action
            actions[action] = actions.get(action, 0) + 1
            value = round(b["units_at_risk"] * float(med.unit_cost_inr), 2)
            out_rows.append(
                {
                    "run_id": ctx.run_id,
                    "batch_id": b["id"],
                    "facility_id": fid,
                    "medicine_id": mid,
                    "expiry_date": b["expiry_date"],
                    "days_to_expiry": t,
                    "qty_on_hand": int(b["qty"]),
                    "expected_consumed_before_expiry": round(b["expected_consumed_before_expiry"], 2),
                    "units_at_risk": int(b["units_at_risk"]),
                    "value_at_risk_inr": value,
                    "action": action,
                }
            )
            cache.setdefault(key, []).append(
                {
                    "batch_id": b["id"],
                    "days_to_expiry": t,
                    "qty": int(b["qty"]),
                    "expiry_date": b["expiry_date"],
                    "expected_consumed_before_expiry": b["expected_consumed_before_expiry"],
                    "units_at_risk": int(b["units_at_risk"]),
                    "action": action,
                    "value_at_risk_inr": value,
                }
            )
    if out_rows:
        s.execute(insert(ExpiryRisk), out_rows)
    ctx.cache["expiry"] = cache
    at_risk = [r for r in out_rows if r["units_at_risk"] > 0]
    v30 = sum(r["value_at_risk_inr"] for r in at_risk if r["days_to_expiry"] <= 30)
    return {
        "batches": len(out_rows),
        "batches_at_risk": len(at_risk),
        "units_at_risk": int(sum(r["units_at_risk"] for r in at_risk)),
        "value_at_risk_inr": round(sum(r["value_at_risk_inr"] for r in at_risk), 2),
        "value_at_risk_30d_inr": round(v30, 2),
        "actions": actions,
        "projection_days": PROJECTION_DAYS,
        "horizon_tail_rule": "mean of last 28 forecast days",
        "transit_days_assumed": TRANSIT_DAYS,
        "min_shelf_default": int(ctx.params.min_remaining_shelf_days),
        "return_window_days": RETURN_WINDOW_DAYS,
    }
