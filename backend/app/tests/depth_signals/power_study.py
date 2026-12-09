"""Out-of-sample power study for the outbreak detectors (not a pytest module; run it directly).

    python -m app.tests.depth_signals.power_study [n_worlds] [replications]

Synthetic district: 12 facilities on a 3 x 4 grid ~10 km apart, negative-binomial demand (k = 6) with a
weekday pattern and facility sizes 0.6-1.4 x 15 units/day, 200 days. An outbreak multiplies demand at
a facility and its 2 nearest neighbours for 10 days from day 170 (multiplier 1.0 = no outbreak). Every
detector uses the thresholds fixed a priori in app.engines.scan (none were tuned on these worlds).
Reports, per multiplier and method: recall (share of worlds where the outbreak is detected), median
detection lag, and false alarms per 30 days (signals not matching the outbreak, over the 116 days from the
first testable day, day 84, to day 199).
"""

from __future__ import annotations

import sys
import time
from datetime import date, timedelta
from types import SimpleNamespace

import numpy as np

from app.engines import scan

START = date(2026, 1, 5)
T = 200
OUT_START = 170
OUT_DAYS = 10


def world(seed: int, mult: float) -> tuple[np.ndarray, list[int], dict[int, tuple[float, float]], list[int]]:
    rng = np.random.default_rng(seed)
    ids = list(range(1, 13))
    coords = {i: (11.0 + 0.09 * ((i - 1) // 4), 78.8 + 0.09 * ((i - 1) % 4)) for i in ids}
    wk = np.array([1.2, 1.1, 1.05, 1.05, 1.05, 0.95, 0.6])
    dow = (np.arange(T) + START.weekday()) % 7
    sizes = rng.uniform(0.6, 1.4, len(ids))[:, None]
    mu = 15.0 * sizes * wk[dow][None, :]
    centre = int(rng.integers(0, len(ids)))
    d = sorted(range(len(ids)), key=lambda j: scan.haversine_km(*coords[ids[centre]], *coords[ids[j]]))
    cluster = d[:3]
    mu[cluster, OUT_START:OUT_START + OUT_DAYS] *= mult
    lam = rng.gamma(6.0, mu / 6.0)
    X = rng.poisson(lam).astype(float)
    return X, ids, coords, [ids[j] for j in cluster]


def run(n_worlds: int = 12, R: int = 99) -> list[dict[str, object]]:
    rows = []
    for mult in (1.0, 1.5, 2.0, 2.5, 3.0):
        stats: dict[str, dict[str, list[float]]] = {m: {"hit": [], "lag": [], "fa": []} for m in ("scan", "cusum", "ewma")}
        for w in range(n_worlds):
            X, ids, coords, cluster = world(1000 + w, mult)
            base = scan.baseline(X, START)
            ev = SimpleNamespace(id=1, start_date=START + timedelta(days=OUT_START),
                                 end_date=START + timedelta(days=OUT_START + OUT_DAYS - 1), facility_ids=cluster,
                                 therapeutic_group="fever")
            events = [ev] if mult > 1.0 else []
            res = scan.space_time_scan(X, base, ids, coords, np.random.default_rng(w), R=R, start=START)
            sigs = {"scan": scan.scan_signals(res, "fever", START, 1.0 / scan.RECURRENCE_DAYS)}
            keys = [(i, "fever") for i in ids]
            z = scan.standardised_residuals(X, base)
            for kind in ("cusum", "ewma"):
                h = scan.calibrate_h(kind, X, base, np.random.default_rng(w + 7), scan.TARGET_FA_PER_30D, start=START)
                alarm, stat = scan.cusum(z, h) if kind == "cusum" else scan.ewma(z, h)
                sigs[kind] = scan.series_signals(alarm, stat, keys, START, scan.WARMUP_DAYS, kind, X, base.expected)
            first = int(np.flatnonzero(base.valid.any(axis=0))[0])  # first day any detector can fire
            for m, ss in sigs.items():
                out = scan.evaluate_signals(ss, events, START + timedelta(days=first), START + timedelta(days=T - 1))
                if events:
                    stats[m]["hit"].append(1.0 if out["recall"] else 0.0)
                    if out["detection_lag_days"] is not None:
                        stats[m]["lag"].append(out["detection_lag_days"])
                stats[m]["fa"].append(out["false_alarms_per_30d"] or 0.0)
        for m, st in stats.items():
            rows.append({"multiplier": mult, "method": m,
                         "recall": round(float(np.mean(st["hit"])), 3) if st["hit"] else None,
                         "median_lag_days": float(np.median(st["lag"])) if st["lag"] else None,
                         "false_alarms_per_30d": round(float(np.mean(st["fa"])), 3)})
    return rows


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 12
    r = int(sys.argv[2]) if len(sys.argv) > 2 else 99
    t0 = time.perf_counter()
    for row in run(n, r):
        print(row)
    print(f"elapsed {time.perf_counter() - t0:.1f} s, worlds per multiplier {n}, replications {r}")
