"""Pipeline step "spikes": demand-spike and outbreak signals (plan 6.8, SHOULD).

Spike (per facility x medicine, last EVAL_DAYS days): observed recorded demand above the expected P90
on 2 consecutive days, or a z-score above 3, versus the trailing 28 days (sd floored at sqrt(mean),
Poisson). Outbreak: >= 3 facilities within 15 km of one another spiking on the same therapeutic group
within a 5-day window. Evaluated against the simulator's outbreak_events (precision / recall).
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any

import numpy as np
from sqlalchemy import insert, select

from app.db.models import Facility, Medicine, OutbreakEvent, Signal
from app.engines.forecast import Z90, ensure_forecasts

EVAL_DAYS = 60
TRAIL_DAYS = 28
Z_SPIKE = 3.0
MIN_EXCESS_UNITS = 2.0  # ignore "spikes" of one or two units on near-zero series
RADIUS_KM = 15.0
WINDOW_DAYS = 5
MIN_FACILITIES = 3
MATCH_GRACE_DAYS = 5


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(min(1.0, a)))


def detect_spikes(D: np.ndarray, eval_days: int = EVAL_DAYS) -> tuple[np.ndarray, np.ndarray, int]:
    """Vectorised spike flags for the last eval_days columns of D (S, T).

    Returns (spike (S, E) bool, z (S, E), first evaluated column index)."""
    S, T = D.shape
    E = max(0, min(eval_days, T - TRAIL_DAYS - 1))
    if E == 0 or S == 0:
        return np.zeros((S, 0), bool), np.zeros((S, 0)), T
    cs = np.concatenate([np.zeros((S, 1)), np.cumsum(D, axis=1)], axis=1)
    cs2 = np.concatenate([np.zeros((S, 1)), np.cumsum(D * D, axis=1)], axis=1)
    t = np.arange(T - E - 1, T)  # one extra day for the "2 consecutive days" rule
    mean = (cs[:, t] - cs[:, t - TRAIL_DAYS]) / TRAIL_DAYS
    var = np.maximum((cs2[:, t] - cs2[:, t - TRAIL_DAYS]) / TRAIL_DAYS - mean**2, 0.0)
    sd = np.sqrt(np.maximum(var, mean))
    obs = D[:, t]
    big = obs - mean >= MIN_EXCESS_UNITS
    over = (obs > mean + Z90 * sd + 1e-9) & big
    z = np.where(sd > 0, (obs - mean) / np.where(sd > 0, sd, 1.0), 0.0)
    spike = (over[:, 1:] & over[:, :-1]) | ((z[:, 1:] > Z_SPIKE) & big[:, 1:])
    return spike, z[:, 1:], T - E


def evaluate(signals: list[dict[str, Any]], events: list[OutbreakEvent], eval_start: date, eval_end: date
             ) -> dict[str, Any]:
    outbreaks = [s for s in signals if s["kind"] == "OUTBREAK"]
    relevant = [e for e in events if e.end_date >= eval_start and e.start_date <= eval_end]

    def match(s: dict[str, Any], e: OutbreakEvent) -> bool:
        if s["therapeutic_group"] != e.therapeutic_group:
            return False
        if not (e.start_date <= s["date"] <= e.end_date + timedelta(days=MATCH_GRACE_DAYS)):
            return False
        return bool(set(s["details"].get("facility_ids", [])) & {int(x) for x in (e.facility_ids or [])})

    tp_signals = sum(1 for s in outbreaks if any(match(s, e) for e in relevant))
    detected = sum(1 for e in relevant if any(match(s, e) for s in outbreaks))
    return {
        "precision": round(tp_signals / len(outbreaks), 4) if outbreaks else None,
        "recall": round(detected / len(relevant), 4) if relevant else None,
        "n_events": len(relevant),
        "n_signals": len(outbreaks),
    }


def run_step(ctx: Any) -> dict[str, Any]:
    s = ctx.session
    bundle = ensure_forecasts(ctx)
    hist = bundle.history
    facilities = {f.id: f for f in s.scalars(select(Facility))}
    medicines = {m.id: m for m in s.scalars(select(Medicine))}
    keep = [i for i, (f, m) in enumerate(hist.keys)
            if f in facilities and m in medicines and facilities[f].type != "WAREHOUSE"]
    D = hist.demand[keep] if keep else np.zeros((0, hist.n_days))
    spike, z, first = detect_spikes(D)
    signals: list[dict[str, Any]] = []
    # facility -> group -> spike day offsets (column index)
    group_days: dict[str, dict[int, set[int]]] = {}
    for r, i in enumerate(keep):
        fid, mid = hist.keys[i]
        group = medicines[mid].therapeutic_group or "general"
        cols = np.flatnonzero(spike[r])
        if cols.size == 0:
            continue
        group_days.setdefault(group, {}).setdefault(fid, set()).update(int(c) for c in cols)
        # one SPIKE signal per episode of consecutive spike days
        start = prev = int(cols[0])
        for c in [*cols[1:].tolist(), None]:
            if c is not None and c == prev + 1:
                prev = c
                continue
            seg = z[r, start:prev + 1]
            signals.append({
                "kind": "SPIKE", "facility_id": fid, "medicine_id": mid, "therapeutic_group": group,
                "date": hist.date_at(first + start), "score": round(float(seg.max()), 3),
                "details": {"days": prev - start + 1, "last_date": hist.date_at(first + prev).isoformat(),
                            "max_z": round(float(seg.max()), 3)},
            })
            if c is not None:
                start = prev = c
    E = spike.shape[1]
    for group, fac_days in group_days.items():
        last_emit = -10**9
        for c in range(E):
            if c - last_emit < WINDOW_DAYS:
                continue
            active = [f for f, days in fac_days.items() if any(c - WINDOW_DAYS < d <= c for d in days)]
            if len(active) < MIN_FACILITIES:
                continue
            best: list[int] = []
            centre = active[0]
            for f in active:
                near = [g for g in active if haversine_km(facilities[f].lat, facilities[f].lon,
                                                         facilities[g].lat, facilities[g].lon) <= RADIUS_KM]
                if len(near) > len(best):
                    best = near
                    centre = f
            if len(best) >= MIN_FACILITIES:
                last_emit = c
                signals.append({
                    "kind": "OUTBREAK", "facility_id": centre, "medicine_id": None, "therapeutic_group": group,
                    "date": hist.date_at(first + c), "score": float(len(best)),
                    "details": {"facility_ids": sorted(best), "n_facilities": len(best),
                                "window_start": hist.date_at(first + c - WINDOW_DAYS + 1).isoformat(),
                                "window_end": hist.date_at(first + c).isoformat(), "radius_km": RADIUS_KM},
                })
    if signals:
        s.execute(insert(Signal), [{"run_id": ctx.run_id, **sig} for sig in signals])
    eval_start = hist.date_at(first) if E else ctx.sim_date
    ev = evaluate(signals, list(s.scalars(select(OutbreakEvent))), eval_start, hist.end)
    ctx.cache["signals"] = signals
    return {
        "spikes": sum(1 for x in signals if x["kind"] == "SPIKE"),
        "outbreaks": sum(1 for x in signals if x["kind"] == "OUTBREAK"),
        "eval_days": E,
        "eval_start": eval_start.isoformat(),
        **ev,
    }
