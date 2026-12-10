"""Pipeline step "spikes": demand-spike and outbreak signals.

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

from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

import numpy as np
from sqlalchemy import insert, select

from app.db.models import Facility, Medicine, OutbreakEvent, Signal
from app.engines import scan
from app.engines.common import rng_for
from app.engines.forecast import Z90, History, ensure_forecasts
from app.engines.geo import haversine_km

if TYPE_CHECKING:
    from app.engines.pipeline import PipelineContext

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
SPIKE_ARL0 = 730.0  # per-series CUSUM: one false alarm per series every ~2 years (N(0,1) residuals)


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
            cen = (
                sum(facilities[g].lat for g in members) / len(members),
                sum(facilities[g].lon for g in members) / len(members),
            )
            far_d, far = max((dist(cen, g), g) for g in members)
            if far_d <= RADIUS_KM:
                if len(members) > len(best):
                    best = sorted(members)
                    centre = min(members, key=lambda g: (dist(cen, g), g))
                break
            members.remove(far)
    return best, centre


def find_outbreaks(
    g_spike: np.ndarray, agg_keys: list[tuple[int, str]], facilities: dict[int, Facility], first: int, hist: Any
) -> list[dict[str, Any]]:
    """>= MIN_FACILITIES facilities within RADIUS_KM with group-level spikes in a WINDOW_DAYS window."""
    group_days: dict[str, dict[int, set[int]]] = {}
    for r, (fid, group) in enumerate(agg_keys):
        cols = np.flatnonzero(g_spike[r])
        if cols.size:
            group_days.setdefault(group, {}).setdefault(fid, set()).update(int(c) for c in cols)
    out: list[dict[str, Any]] = []
    E = g_spike.shape[1]
    for group, fac_days in sorted(group_days.items()):
        last_emit = -(10**9)
        for c in range(E):
            if c - last_emit < WINDOW_DAYS:
                continue
            active = sorted(f for f, days in fac_days.items() if any(c - WINDOW_DAYS < d <= c for d in days))
            if len(active) < MIN_FACILITIES:
                continue
            best, centre = nearby_cluster(active, facilities)
            if len(best) >= MIN_FACILITIES:
                last_emit = c
                out.append(
                    {
                        "kind": "OUTBREAK",
                        "facility_id": centre,
                        "medicine_id": None,
                        "therapeutic_group": group,
                        "date": hist.date_at(first + c),
                        "score": float(len(best)),
                        "details": {
                            "facility_ids": sorted(best),
                            "n_facilities": len(best),
                            "window_start": hist.date_at(first + c - WINDOW_DAYS + 1).isoformat(),
                            "window_end": hist.date_at(first + c).isoformat(),
                            "radius_km": RADIUS_KM,
                        },
                    }
                )
    return out


def evaluate(
    signals: list[dict[str, Any]], events: list[OutbreakEvent], eval_start: date, eval_end: date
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


def _rule_signal(o: dict[str, Any]) -> dict[str, Any]:
    return {"group": o["therapeutic_group"], "date": o["date"], "facility_ids": o["details"]["facility_ids"], "_row": o}


def _scan_row(sig: dict[str, Any], n_rep: int, p_alarm: float) -> dict[str, Any]:
    first, peak = sig["first"], sig["peak"]
    return {
        "kind": "OUTBREAK",
        "facility_id": int(first["centre_facility_id"]),
        "medicine_id": None,
        "therapeutic_group": sig["group"],
        "date": sig["date"],
        "score": round(float(peak["llr"]), 3),
        "details": {
            "method": "SCAN",
            "facility_ids": sig["facility_ids"],
            "n_facilities": len(sig["facility_ids"]),
            "window_start": first["window_start"],
            "window_end": first["window_end"],
            "radius_km": first["radius_km"],
            "observed": round(first["observed"], 1),
            "expected": round(first["expected"], 1),
            "relative_risk": None if first["relative_risk"] is None else round(first["relative_risk"], 3),
            "llr": round(first["llr"], 3),
            "p_value": float(f"{first['p_value']:.3g}"),
            "p_value_mc": round(first["p_value_mc"], 4),
            "n_replications": n_rep,
            "p_alarm": round(p_alarm, 5),
            "alarm_days": sig["alarm_days"],
            "last_alarm": sig["last_date"].isoformat(),
            "p_value_gumbel": float(f"{first['p_value_gumbel']:.3g}"),
            "peak": {k: (float(f"{v:.4g}") if isinstance(v, float) else v) for k, v in peak.items()},
            "co_elevated_groups": sig.get("co_elevated_groups", []),
        },
    }


def _series_row(sig: dict[str, Any], threshold: float) -> dict[str, Any]:
    d = sig["date"].isoformat()
    return {
        "kind": "OUTBREAK",
        "facility_id": sig["facility_ids"][0],
        "medicine_id": None,
        "therapeutic_group": sig["group"],
        "date": sig["date"],
        "score": sig["statistic"],
        "details": {
            "method": sig["method"].upper(),
            "facility_ids": sig["facility_ids"],
            "n_facilities": 1,
            "window_start": d,
            "window_end": d,
            "radius_km": 0.0,
            "statistic": sig["statistic"],
            "threshold": round(threshold, 3),
            "alarm_days": sig["alarm_days"],
            "last_alarm": sig["last_date"].isoformat(),
        },
    }


def _metrics_row(method: str, ev: dict[str, Any]) -> dict[str, Any]:
    return {
        "method": method,
        **{
            k: ev[k]
            for k in (
                "precision",
                "recall",
                "f1",
                "detection_lag_days",
                "false_alarms_per_30d",
                "false_alarms",
                "n_signals",
                "n_events",
            )
        },
        "events": ev["events"],
    }


def _outbreak_rows(keep: list[int], hist: History, medicines: dict[int, Medicine]) -> dict[tuple[int, str], list[int]]:
    """Positions in `keep` per (facility id, outbreak-prone therapeutic group)."""
    agg_rows: dict[tuple[int, str], list[int]] = {}
    for r, i in enumerate(keep):
        fid, mid = hist.keys[i]
        group = medicines[mid].therapeutic_group or "general"
        if group in OUTBREAK_GROUPS:
            agg_rows.setdefault((fid, group), []).append(r)
    return agg_rows


def _uncovered_rule_signals(
    rule_sigs: list[dict[str, Any]], selected_sigs: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Rule signals the selected detector has not already raised (same group, a shared facility, a date
    within MERGE_GAP_DAYS)."""

    def covered(o: dict[str, Any]) -> bool:
        return any(
            x["group"] == o["group"]
            and set(x["facility_ids"]) & set(o["facility_ids"])
            and abs((x["date"] - o["date"]).days) <= scan.MERGE_GAP_DAYS
            for x in selected_sigs
        )

    return [r for r in rule_sigs if not covered(r)]


def run_step(ctx: PipelineContext) -> dict[str, Any]:
    """Pipeline step "spikes": demand-spike and outbreak signals.

    Reads the demand history of the non-warehouse series. Flags per-series spikes (rule, confirmed by CUSUM),
    detects outbreaks per facility x therapeutic group with the rule, the space-time scan and CUSUM / EWMA,
    scores every method against the simulated outbreak ground truth and writes this run's SPIKE and OUTBREAK
    signals. Returns each method's precision, recall and detection lag, and the detector settings.
    """
    s = ctx.session
    bundle = ensure_forecasts(ctx)
    hist = bundle.history
    facilities = {f.id: f for f in s.scalars(select(Facility))}
    medicines = {m.id: m for m in s.scalars(select(Medicine))}
    keep = [
        i
        for i, (f, m) in enumerate(hist.keys)
        if f in facilities and m in medicines and facilities[f].type != "WAREHOUSE"
    ]
    D = hist.demand[keep] if keep else np.zeros((0, hist.n_days))
    obs = hist.observed[keep] if keep else np.zeros((0, hist.n_days), bool)
    first_obs = np.where(obs.any(axis=1), obs.argmax(axis=1), hist.n_days)
    spike, z, first = detect_spikes(D)
    spike = mask_warmup(spike, first, first_obs)
    # per-series CUSUM on baseline residuals (complements the rule; tuned to SPIKE_ARL0 days per series)
    cus_alarm = np.zeros_like(spike)
    if spike.shape[1] and D.shape[0]:
        med_rows: dict[int, list[int]] = {}
        for r, i in enumerate(keep):
            med_rows.setdefault(hist.keys[i][1], []).append(r)
        sb = scan.baseline(D, hist.start, first_obs, phi_from=first - 1, pools=list(med_rows.values()))
        cz = scan.standardised_residuals(D, sb)
        ca, _ = scan.cusum(cz, scan.cusum_h(SPIKE_ARL0))
        cus_alarm = ca[:, first:] & sb.valid[:, first:]
    signals: list[dict[str, Any]] = []
    cusum_confirmed = 0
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
            seg = z[r, start : prev + 1]
            near = bool(cus_alarm[r, max(0, start - 2) : prev + 3].any())
            cusum_confirmed += int(near)
            signals.append(
                {
                    "kind": "SPIKE",
                    "facility_id": fid,
                    "medicine_id": mid,
                    "therapeutic_group": group,
                    "date": hist.date_at(first + start),
                    "score": round(float(seg.max()), 3),
                    "details": {
                        "days": prev - start + 1,
                        "last_date": hist.date_at(first + prev).isoformat(),
                        "max_z": round(float(seg.max()), 3),
                        "detectors": ["RULE", "CUSUM"] if near else ["RULE"],
                    },
                }
            )
            if c is not None:
                start = prev = c
    n_rule_spikes = len(signals)
    cusum_episodes = sum(len(series_runs(np.flatnonzero(cus_alarm[r]))) for r in range(cus_alarm.shape[0]))
    # Outbreaks: demand summed per facility x outbreak-prone group over the whole loaded history
    # (cheap: ~2 rows per facility), so every detector is evaluated on every simulated outbreak.
    agg_rows = _outbreak_rows(keep, hist, medicines)
    agg_keys = sorted(agg_rows)
    G = np.vstack([D[agg_rows[k]].sum(axis=0) for k in agg_keys]) if agg_keys else np.zeros((0, D.shape[1]))
    g_spike, _gz, g_first = detect_spikes(G, eval_days=hist.n_days)
    g_first_obs = np.array([min(int(first_obs[r]) for r in agg_rows[k]) for k in agg_keys], dtype=int)
    # a facility x group day is reported when any of the group's medicines has a consumption row
    g_obs = np.vstack([obs[agg_rows[k]].any(axis=0) for k in agg_keys]) if agg_keys else None
    g_spike = mask_warmup(g_spike, g_first, g_first_obs)
    rule_outbreaks = find_outbreaks(g_spike, agg_keys, facilities, g_first, hist)
    # ---- detectors: scan statistic and CUSUM / EWMA on the same prospective baseline
    pools = [[r for r, k in enumerate(agg_keys) if k[1] == g] for g in OUTBREAK_GROUPS]
    base = scan.baseline(G, hist.start, g_first_obs if agg_keys else None, pools=pools, observed=g_obs)
    coords = {f.id: (f.lat, f.lon) for f in facilities.values()}
    p_alarm = 1.0 / scan.RECURRENCE_DAYS
    scan_raw: list[dict[str, Any]] = []
    for group in OUTBREAK_GROUPS:
        rows = [r for r, k in enumerate(agg_keys) if k[1] == group]
        if not rows:
            continue
        sub = scan.Baseline(
            base.expected[rows],
            base.phi[rows],
            base.valid[rows],
            None if base.observed is None else base.observed[rows],
        )
        res = scan.space_time_scan(
            G[rows], sub, [agg_keys[r][0] for r in rows], coords, rng_for("scan", group, ctx.sim_date), start=hist.start
        )
        scan_raw += scan.scan_signals(res, group, hist.start, p_alarm)
    scan_sigs = scan.attribute_groups(
        sorted(scan_raw, key=lambda x: (x["date"], x["group"])), G, base.expected, agg_keys, hist.start
    )
    arl0 = 30.0 * max(len(agg_keys), 1) / scan.TARGET_FA_PER_30D
    zg = scan.standardised_residuals(G, base)
    h_c = scan.calibrate_h(
        "cusum", G, base, rng_for("cusum-h", ctx.sim_date), scan.TARGET_FA_PER_30D, start=hist.start, pools=pools
    )
    h_e = scan.calibrate_h(
        "ewma", G, base, rng_for("ewma-h", ctx.sim_date), scan.TARGET_FA_PER_30D, start=hist.start, pools=pools
    )
    a_c, s_c = scan.cusum(zg, h_c)
    a_e, s_e = scan.ewma(zg, h_e)
    cusum_sigs = scan.attribute_groups(
        scan.series_signals(a_c, s_c, agg_keys, hist.start, scan.WARMUP_DAYS, "cusum", G, base.expected),
        G,
        base.expected,
        agg_keys,
        hist.start,
    )
    ewma_sigs = scan.attribute_groups(
        scan.series_signals(a_e, s_e, agg_keys, hist.start, scan.WARMUP_DAYS, "ewma", G, base.expected),
        G,
        base.expected,
        agg_keys,
        hist.start,
    )
    rule_sigs = [_rule_signal(o) for o in rule_outbreaks]
    events = list(s.scalars(select(OutbreakEvent)))
    # every method is scored from the first day a detector can fire (baseline AND phi estimable)
    has_eval = bool(base.valid.any())
    ev_from = (
        int(np.flatnonzero(base.valid.any(axis=0))[0]) if has_eval else min(scan.WARMUP_DAYS, max(hist.n_days - 1, 0))
    )
    ev_start = hist.date_at(ev_from)
    ev_end = hist.end
    by_method = {"scan": scan_sigs, "cusum": cusum_sigs, "ewma": ewma_sigs, "rule": rule_sigs}
    evals = {m: scan.evaluate_signals(v, events, ev_start, ev_end) for m, v in by_method.items()}
    table = [_metrics_row(m, evals[m]) for m in ("scan", "cusum", "ewma", "rule")]
    selected = scan.select_method(table) if has_eval else "rule"
    if selected == "scan":
        rows_out = [_scan_row(x, scan.N_REPLICATIONS, p_alarm) for x in scan_sigs]
    elif selected in ("cusum", "ewma"):
        rows_out = [_series_row(x, h_c if selected == "cusum" else h_e) for x in by_method[selected]]
    else:
        rows_out = list(rule_outbreaks)
    # The D20 rule's rows are stored next to the selected detector's: it is the shipped behaviour and the
    # fastest trigger when it fires (day 2 of the demo fever scenario, where EWMA needs ~7 days and the
    # scan's p-value is borderline), unless the selected detector already has a signal for the same
    # group, a shared facility and a date within MERGE_GAP_DAYS. The stored union is evaluated too.
    stored_sigs = list(by_method[selected])
    stored_methods = [selected]
    if selected != "rule":
        extra = _uncovered_rule_signals(rule_sigs, by_method[selected])
        stored_sigs += extra
        rows_out += [{**r["_row"], "details": {**r["_row"]["details"], "method": "RULE"}} for r in extra]
        stored_methods.append("rule")
    stored_eval = scan.evaluate_signals(stored_sigs, events, ev_start, ev_end)
    eval_start = hist.date_at(first) if spike.shape[1] else ctx.sim_date
    signals += [o for o in rows_out if o["date"] >= eval_start]
    if signals:
        s.execute(insert(Signal), [{"run_id": ctx.run_id, **sig} for sig in signals])
    sel = (
        evals[selected]
        if has_eval
        else evaluate(rule_outbreaks, events, hist.date_at(g_first) if g_spike.shape[1] else ctx.sim_date, hist.end)
    )
    return {
        "spikes": sum(1 for x in signals if x["kind"] == "SPIKE"),
        "outbreaks": sum(1 for x in signals if x["kind"] == "OUTBREAK"),
        "eval_days": int(spike.shape[1]),
        "eval_start": eval_start.isoformat(),
        "outbreak_eval_start": ev_start.isoformat(),
        "precision": sel.get("precision"),
        "recall": sel.get("recall"),
        "n_events": int(sel.get("n_events") or 0),
        "n_signals": int(sel.get("n_signals") or 0),
        "f1": sel.get("f1"),
        "detection_lag_days": sel.get("detection_lag_days"),
        "false_alarms_per_30d": sel.get("false_alarms_per_30d"),
        "method": selected,
        "stored_methods": stored_methods,
        "stored_eval": {
            k: stored_eval[k]
            for k in (
                "precision",
                "recall",
                "f1",
                "detection_lag_days",
                "false_alarms_per_30d",
                "false_alarms",
                "n_signals",
                "n_events",
            )
        },
        "methods": [{k: v for k, v in m.items() if k != "events"} for m in table],
        "method_events": {m["method"]: m["events"] for m in table},
        "spike_detectors": {
            "rule": n_rule_spikes,
            "cusum_confirmed": cusum_confirmed,
            "cusum_episodes": cusum_episodes,
            "cusum_arl0_days": SPIKE_ARL0,
        },
        "scan": {
            "replications": scan.N_REPLICATIONS,
            "p_alarm": round(p_alarm, 5),
            "recurrence_days": scan.RECURRENCE_DAYS,
            "radius_km": scan.RADIUS_KM,
            "windows": list(scan.WINDOWS),
            "guard_days": scan.GUARD_DAYS,
            "level_days": scan.LEVEL_DAYS,
        },
        "series_detectors": {
            "target_fa_per_30d": scan.TARGET_FA_PER_30D,
            "arl0_days_gaussian": round(arl0, 1),
            "cusum_k": scan.CUSUM_K,
            "cusum_h": round(h_c, 3),
            "cusum_h_gaussian": round(scan.cusum_h(arl0), 3),
            "ewma_lambda": scan.EWMA_LAMBDA,
            "ewma_h": round(h_e, 4),
            "ewma_h_gaussian": round(scan.ewma_h(arl0), 4),
        },
    }


def series_runs(cols: np.ndarray) -> list[tuple[int, int]]:
    """Runs of alarm columns (gap <= 1 day) as (first, last)."""
    out: list[tuple[int, int]] = []
    for c in cols.tolist():
        if out and c - out[-1][1] <= 1:
            out[-1] = (out[-1][0], c)
        else:
            out.append((c, c))
    return out
