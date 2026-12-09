"""Pipeline step "spikes": demand-spike and outbreak signals (plan 6.8, SHOULD).

Spike (per facility x medicine, last EVAL_DAYS days, versus the trailing 28 days): observed recorded
demand above the expected P90 on 2 consecutive days (with the 2-day excess also beyond 3 sd), or a
z-score above 3 on a day above anything seen in the trailing window. The P90 is the larger of the
empirical 90 % quantile of the trailing window and mean + 1.28 sd (sd floored at sqrt(mean),
Poisson); a spike day must also be material (excess >= max(3 units, 50 % of the trailing mean)), so
a few units on near-zero series are not flagged. No spikes until a full trailing window of real data.
Outbreak: >= 3 facilities inside a 15 km radius (all within 15 km of their centroid) whose demand for
an outbreak-prone therapeutic group (fever / diarrhoea; summed over the group's medicines) spikes
within a 5-day window. Outbreaks are scanned over the whole loaded history and evaluated against the
simulator's outbreak_events (precision / recall); only those of the last EVAL_DAYS are stored.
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
MIN_EXCESS_UNITS = 3.0  # ignore "spikes" of a few units on near-zero series
MIN_EXCESS_SHARE = 0.5  # a spike day is at least 50 % above the trailing mean
OUTBREAK_GROUPS = ("fever", "diarrhoea")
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
    windows = np.lib.stride_tricks.sliding_window_view(D, TRAIL_DAYS, axis=1)[:, t - TRAIL_DAYS, :]
    p90 = np.maximum(np.quantile(windows, 0.9, axis=-1), mean + Z90 * sd)
    obs = D[:, t]
    big = obs - mean >= np.maximum(MIN_EXCESS_UNITS, MIN_EXCESS_SHARE * mean)
    over = (obs > p90 + 1e-9) & big
    safe_sd = np.where(sd > 0, sd, 1.0)
    z = np.where(sd > 0, (obs - mean) / safe_sd, 0.0)
    # 2 consecutive days above P90 whose combined excess is also significant (z of the 2-day sum)
    z2 = np.where(sd[:, 1:] > 0, (obs[:, 1:] + obs[:, :-1] - 2 * mean[:, 1:]) / (np.sqrt(2.0) * safe_sd[:, 1:]), 0.0)
    two_day = over[:, 1:] & over[:, :-1] & (z2 > Z_SPIKE)
    # single day: z-score above 3 and above anything seen in the trailing window
    record = obs > windows.max(axis=-1) + 1e-9
    one_day = (z[:, 1:] > Z_SPIKE) & big[:, 1:] & record[:, 1:]
    return two_day | one_day, np.maximum(z[:, 1:], z2), T - E


def mask_warmup(spike: np.ndarray, first: int, first_obs: np.ndarray) -> np.ndarray:
    """No spike until a row has a full trailing window of real (observed) data."""
    t = first + np.arange(spike.shape[1])[None, :]
    return spike & (t - TRAIL_DAYS - 1 >= first_obs[:, None])


def nearby_cluster(active: list[int], facilities: dict[int, Facility]) -> tuple[list[int], int]:
    """Largest set of active facilities that fits in a RADIUS_KM circle (all within RADIUS_KM of the
    set's centroid), and the member closest to that centroid. Greedy: per seed, drop the farthest."""
    best: list[int] = []
    centre = active[0] if active else -1

    def dist(a: tuple[float, float], f: int) -> float:
        return haversine_km(a[0], a[1], facilities[f].lat, facilities[f].lon)

    for seed in active:
        here = (facilities[seed].lat, facilities[seed].lon)
        members = [g for g in active if dist(here, g) <= 2 * RADIUS_KM]
        while len(members) >= MIN_FACILITIES:
            cen = (sum(facilities[g].lat for g in members) / len(members),
                   sum(facilities[g].lon for g in members) / len(members))
            far_d, far = max((dist(cen, g), g) for g in members)
            if far_d <= RADIUS_KM:
                if len(members) > len(best):
                    best = sorted(members)
                    centre = min(members, key=lambda g: (dist(cen, g), g))
                break
            members.remove(far)
    return best, centre


def find_outbreaks(g_spike: np.ndarray, agg_keys: list[tuple[int, str]], facilities: dict[int, Facility],
                   first: int, hist: Any) -> list[dict[str, Any]]:
    """>= MIN_FACILITIES facilities within RADIUS_KM with group-level spikes in a WINDOW_DAYS window."""
    group_days: dict[str, dict[int, set[int]]] = {}
    for r, (fid, group) in enumerate(agg_keys):
        cols = np.flatnonzero(g_spike[r])
        if cols.size:
            group_days.setdefault(group, {}).setdefault(fid, set()).update(int(c) for c in cols)
    out: list[dict[str, Any]] = []
    E = g_spike.shape[1]
    for group, fac_days in sorted(group_days.items()):
        last_emit = -10**9
        for c in range(E):
            if c - last_emit < WINDOW_DAYS:
                continue
            active = sorted(f for f, days in fac_days.items() if any(c - WINDOW_DAYS < d <= c for d in days))
            if len(active) < MIN_FACILITIES:
                continue
            best, centre = nearby_cluster(active, facilities)
            if len(best) >= MIN_FACILITIES:
                last_emit = c
                out.append({
                    "kind": "OUTBREAK", "facility_id": centre, "medicine_id": None, "therapeutic_group": group,
                    "date": hist.date_at(first + c), "score": float(len(best)),
                    "details": {"facility_ids": sorted(best), "n_facilities": len(best),
                                "window_start": hist.date_at(first + c - WINDOW_DAYS + 1).isoformat(),
                                "window_end": hist.date_at(first + c).isoformat(), "radius_km": RADIUS_KM},
                })
    return out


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
    obs = hist.observed[keep] if keep else np.zeros((0, hist.n_days), bool)
    first_obs = np.where(obs.any(axis=1), obs.argmax(axis=1), hist.n_days)
    spike, z, first = detect_spikes(D)
    spike = mask_warmup(spike, first, first_obs)
    signals: list[dict[str, Any]] = []
    for r, i in enumerate(keep):
        fid, mid = hist.keys[i]
        group = medicines[mid].therapeutic_group or "general"
        cols = np.flatnonzero(spike[r])
        if cols.size == 0:
            continue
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
    # Outbreaks: demand summed per facility x outbreak-prone group, scanned over the whole loaded
    # history (cheap: ~2 rows per facility) so precision / recall use every simulated outbreak;
    # only the last EVAL_DAYS are stored as signals.
    agg_rows: dict[tuple[int, str], list[int]] = {}
    for r, i in enumerate(keep):
        fid, mid = hist.keys[i]
        group = medicines[mid].therapeutic_group or "general"
        if group in OUTBREAK_GROUPS:
            agg_rows.setdefault((fid, group), []).append(r)
    agg_keys = sorted(agg_rows)
    G = np.vstack([D[agg_rows[k]].sum(axis=0) for k in agg_keys]) if agg_keys else np.zeros((0, D.shape[1]))
    g_spike, _gz, g_first = detect_spikes(G, eval_days=hist.n_days)
    g_first_obs = np.array([min(int(first_obs[r]) for r in agg_rows[k]) for k in agg_keys], dtype=int)
    g_spike = mask_warmup(g_spike, g_first, g_first_obs)
    all_outbreaks = find_outbreaks(g_spike, agg_keys, facilities, g_first, hist)
    eval_start = hist.date_at(first) if spike.shape[1] else ctx.sim_date
    signals += [o for o in all_outbreaks if o["date"] >= eval_start]
    if signals:
        s.execute(insert(Signal), [{"run_id": ctx.run_id, **sig} for sig in signals])
    ob_start = hist.date_at(g_first) if g_spike.shape[1] else ctx.sim_date
    ev = evaluate(all_outbreaks, list(s.scalars(select(OutbreakEvent))), ob_start, hist.end)
    ctx.cache["signals"] = signals
    return {
        "spikes": sum(1 for x in signals if x["kind"] == "SPIKE"),
        "outbreaks": sum(1 for x in signals if x["kind"] == "OUTBREAK"),
        "eval_days": int(spike.shape[1]),
        "eval_start": eval_start.isoformat(),
        "outbreak_eval_start": ob_start.isoformat(),
        **ev,
    }
