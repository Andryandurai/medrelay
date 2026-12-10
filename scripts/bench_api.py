"""Benchmark the MedRelay API in-process on a freshly seeded, simulated database.

What it does (everything SIMULATED, deterministic seed, no network, no API keys):
  1. builds a fresh seed DB in a temp folder (records the seed-build timings and per-step pipeline ms);
  2. starts the FastAPI app with TestClient against a copy of it, logs in as the demo admin;
  3. read endpoints: warm-up calls, then --n timed calls each -> p50 / p95 / max ms and response size;
  4. state-changing endpoints (approve, sim advance 1 day, engine recompute): the DB is restored from the
     seed before EVERY timed call (restore not timed), so each call sees the same Scenario 0 state;
  5. impact simulator: the in-process cache is cleared before every timed call (cold, R = 1 and R = 20),
     plus one cached call;
  6. optional --profile: cProfile top functions for the slowest read endpoints;
  7. optional --count: load-independent work per read request (SQL statements, JSON values decoded from
     DB columns and their size), measured once per endpoint after the timed calls;
  8. optional --digest-only: SHA-256 per engine-output table of the seed (risks, expiry, proposals and their
     alternatives, procurement, surplus, forecasts, signals, alerts, explanations, the run's step summaries)
     with the random run-id suffix and wall-clock fields normalised, then exit. Build the seed with two
     backends (before / after a refactor) and compare the printed digests: equal = identical engine outputs.

Usage (from the repo root; Windows paths work too):
    backend/.venv/Scripts/python.exe scripts/bench_api.py --n 30 --out bench.json
    backend/.venv/Scripts/python.exe scripts/bench_api.py --backend <other checkout>/backend   # before/after
    backend/.venv/Scripts/python.exe scripts/bench_api.py --digest-only [--backend <other checkout>/backend]

Timings are wall-clock on whatever machine runs it; compare runs made back to back on the same machine.
"""

from __future__ import annotations

import argparse
import cProfile
import io
import json
import math
import os
import platform
import pstats
import re
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]


def _pct(xs: list[float], q: float) -> float:
    """Nearest-rank percentile (q in 0..100) of a non-empty sample."""
    s = sorted(xs)
    k = max(0, min(len(s) - 1, math.ceil(q / 100.0 * len(s)) - 1))
    return s[k]


def _stats(ms: list[float]) -> dict[str, float | int]:
    return {
        "n": len(ms),
        "p50_ms": round(statistics.median(ms), 1),
        "p95_ms": round(_pct(ms, 95), 1),
        "max_ms": round(max(ms), 1),
        "mean_ms": round(statistics.fmean(ms), 1),
    }


# One flat CLI flow (parse, seed, time each endpoint, report): splitting it would only thread `args` around.
def main(argv: list[str] | None = None) -> int:  # noqa: C901
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--backend", default=str(REPO / "backend"), help="backend folder to benchmark")
    ap.add_argument("--n", type=int, default=30, help="timed calls per read endpoint")
    ap.add_argument("--warmup", type=int, default=2, help="untimed warm-up calls per read endpoint")
    ap.add_argument("--n-post", type=int, default=5, help="timed calls per state-changing endpoint")
    ap.add_argument("--n-impact", type=int, default=3, help="cold impact calls with R = 1")
    ap.add_argument("--n-impact20", type=int, default=1, help="cold impact calls with R = 20 (slow: 10-45 s each)")
    ap.add_argument("--only", default="", help="comma list of endpoint labels to run (default: all)")
    ap.add_argument("--profile", type=int, default=0, help="cProfile the N slowest read endpoints")
    ap.add_argument("--out", default="", help="write the results as JSON here")
    ap.add_argument("--seed", default="", help="reuse this seed DB (copied, never modified) instead of building one")
    ap.add_argument("--dump", default="", help="folder: save each read endpoint's response body (behaviour diffs)")
    ap.add_argument("--count", action="store_true", help="also count SQL statements and JSON decodes per read")
    ap.add_argument(
        "--digest-only",
        action="store_true",
        help="print normalised SHA-256 digests of the seed's engine outputs, then exit (no timings)",
    )
    args = ap.parse_args(argv)

    backend = Path(args.backend).resolve()
    tmp = Path(tempfile.mkdtemp(prefix="medrelay-bench-"))
    seed_path, work_path = tmp / "seed.db", tmp / "work.db"
    # Point the app at temp files BEFORE importing it; no API keys (template explanations only).
    os.environ["DATABASE_URL"] = "sqlite:///" + work_path.as_posix()
    os.environ["SEED_DB_PATH"] = str(seed_path)
    os.environ["DEMO_MODE"] = "true"
    os.environ["GEMINI_API_KEY"] = ""  # set (not popped) so a local .env key cannot switch the LLM on
    sys.path.insert(0, str(backend))
    os.chdir(backend)
    logging_quiet()
    work = {"sql": 0, "json": 0, "json_bytes": 0}
    if args.count:  # before the app is imported, so SQLAlchemy's JSON result processors pick up the wrapper
        _orig_loads = json.loads

        def counting_loads(s: Any, *a: Any, **k: Any) -> Any:
            work["json"] += 1
            work["json_bytes"] += len(s) if isinstance(s, (str, bytes, bytearray)) else 0
            return _orig_loads(s, *a, **k)

        json.loads = counting_loads

    from fastapi.testclient import TestClient
    from sqlalchemy import select

    from app.db import session as dbs
    from app.db.models import EngineRun, Facility, Medicine, SimState, StockoutRisk, TransferProposal
    from app.db.seed_demo import build_seed
    from app.sim import impact

    only = {x.strip() for x in args.only.split(",") if x.strip()}
    result: dict[str, Any] = {
        "backend": str(backend),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "cpus": os.cpu_count(),
        "started": time.strftime("%Y-%m-%d %H:%M:%S"),
        "n": args.n,
    }

    # ------------------------------------------------------------------ seed build + pipeline profile
    t0 = time.perf_counter()
    if args.seed:
        shutil.copyfile(args.seed, seed_path)
        result["seed"] = {"reused": str(Path(args.seed).resolve())}
    else:
        info = build_seed(seed_path, run_engines=True, log=lambda *a: None)
        result["seed"] = {
            "wall_s": round(time.perf_counter() - t0, 2),
            "timings_s": info["timings"],
            "rows": {k: v for k, v in info["counts"].items() if v},
        }
    shutil.copyfile(seed_path, work_path)
    if args.digest_only:
        result["engine_output_digest"] = engine_output_digest(seed_path)
        for table, (n_rows, digest) in result["engine_output_digest"].items():
            print(f"{table:24s} {n_rows:7d} rows  sha256 {digest}", flush=True)
        if args.out:
            Path(args.out).write_text(json.dumps(result, indent=2), encoding="utf-8")
        shutil.rmtree(tmp, ignore_errors=True)
        return 0

    from app.db.demo_accounts import DEMO_PASSWORD
    from app.main import app

    client = TestClient(app)
    client.__enter__()
    tok = client.post("/api/v1/auth/login", json={"email": "admin@medrelay.demo", "password": DEMO_PASSWORD})
    tok.raise_for_status()
    hdr = {"Authorization": f"Bearer {tok.json()['access_token']}"}

    with dbs.session_scope() as s:
        run = s.get(EngineRun, s.get(SimState, 1).latest_run_id)
        result["seed"]["pipeline_steps_ms"] = {st["name"]: st["ms"] for st in (run.steps if run else [])}
        fac = {f.scenario_label: f.id for f in s.scalars(select(Facility).where(Facility.scenario_label.is_not(None)))}
        med = {m.scenario_label: m.id for m in s.scalars(select(Medicine).where(Medicine.scenario_label.is_not(None)))}
        risk_id = s.scalars(select(StockoutRisk.id).order_by(StockoutRisk.sort_score.desc())).first()
        prop_id = s.scalars(
            select(TransferProposal.id).where(TransferProposal.status == "PROPOSED").order_by(TransferProposal.id)
        ).first()
    a, x = fac["A"], med["X"]

    def get(path: str, **params: Any) -> Callable[[], Any]:
        return lambda: client.get(path, params=params, headers=hdr)

    def post(path: str, body: Any = None, **params: Any) -> Callable[[], Any]:
        return lambda: client.post(path, params=params, json=body, headers=hdr)

    api = "/api/v1"
    reads: list[tuple[str, Callable[[], Any]]] = [
        ("dashboard", get(f"{api}/dashboard/summary")),
        ("facilities", get(f"{api}/facilities")),
        ("facility A", get(f"{api}/facilities/{a}")),
        ("risks", get(f"{api}/risks")),
        ("expiry", get(f"{api}/expiry")),
        ("proposals", get(f"{api}/proposals")),
        ("transfers", get(f"{api}/transfers")),
        ("forecast AxX", get(f"{api}/forecasts/{a}/{x}")),
        ("models metrics", get(f"{api}/models/metrics")),
        ("models eval", get(f"{api}/models/eval")),
        ("methodology", get(f"{api}/methodology")),
        ("signals", get(f"{api}/signals")),
        ("quality summary", get(f"{api}/quality/summary")),
        ("quality issues", get(f"{api}/quality/issues")),
        ("routing plan", get(f"{api}/routing/plan")),
        ("explanation risk", get(f"{api}/explanations/risk/{risk_id}")),
        ("explanation proposal", get(f"{api}/explanations/proposal/{prop_id}")),
        ("briefing", get(f"{api}/briefing")),
        ("alerts", get(f"{api}/alerts")),
        ("availability X", get(f"{api}/availability", medicine_id=x, near_facility_id=a)),
        ("procurement", get(f"{api}/procurement/suggestions")),
        ("solver stats", get(f"{api}/proposals/solver-stats")),
        ("copilot ask", post(f"{api}/copilot/ask", {"question": "Which medicines are critical at Facility A?"})),
        ("whatif AxX", get(f"{api}/whatif/risk", facility_id=a, medicine_id=x, demand_mult=1.2)),
    ]
    rows: dict[str, Any] = {}
    for label, call in reads:
        if only and label not in only:
            continue
        for _ in range(args.warmup):
            call()
        ms: list[float] = []
        size = status = 0
        for _ in range(args.n):
            t = time.perf_counter()
            r = call()
            ms.append((time.perf_counter() - t) * 1000)
            size, status = len(r.content), r.status_code
        rows[label] = {**_stats(ms), "status": status, "bytes": size}
        if args.dump:
            Path(args.dump).mkdir(parents=True, exist_ok=True)
            (Path(args.dump) / f"{label.replace(' ', '_')}.json").write_bytes(r.content)
        print(
            f"{label:22s} p50 {rows[label]['p50_ms']:8.1f} ms  p95 {rows[label]['p95_ms']:8.1f} ms  "
            f"{size:>9,d} B  [{status}]",
            flush=True,
        )
    result["reads"] = rows
    if args.count:
        from sqlalchemy import event

        def on_sql(*_a: Any) -> None:
            work["sql"] += 1

        event.listen(dbs.get_engine(), "before_cursor_execute", on_sql)
        counts: dict[str, Any] = {}
        for label, call in reads:
            if only and label not in only:
                continue
            for k in work:
                work[k] = 0
            call()
            counts[label] = {
                "sql_statements": work["sql"],
                "json_values_decoded": work["json"],
                "json_kb_decoded": round(work["json_bytes"] / 1024, 1),
            }
            print(
                f"{label:22s} SQL {work['sql']:4d}  JSON values {work['json']:5d}  "
                f"({counts[label]['json_kb_decoded']:8.1f} KB)",
                flush=True,
            )
        event.remove(dbs.get_engine(), "before_cursor_execute", on_sql)
        result["work_per_request"] = counts

    # ------------------------------------------------------------------ state-changing calls (restored each time)
    def restored(call: Callable[[], Any]) -> tuple[float, Any]:
        dbs.reset_database()
        impact.clear_cache()
        t = time.perf_counter()
        r = call()
        return (time.perf_counter() - t) * 1000, r

    writes: dict[str, Any] = {}
    step_ms: dict[str, list[int]] = {}
    for label, call, n in [
        ("approve proposal", post(f"{api}/proposals/{prop_id}/approve"), args.n_post),
        ("sim advance 1 day", post(f"{api}/sim/advance", days=1), args.n_post),
        ("engine recompute", post(f"{api}/engine/recompute"), args.n_post),
    ]:
        if (only and label not in only) or n <= 0:
            continue
        ms = []
        status = 0
        for _ in range(n):
            dt, r = restored(call)
            ms.append(dt)
            status = r.status_code
            if label == "engine recompute" and r.status_code == 200:
                for st in r.json().get("steps", []):
                    step_ms.setdefault(st["name"], []).append(st["ms"])
        writes[label] = {**_stats(ms), "status": status}
        print(
            f"{label:22s} p50 {writes[label]['p50_ms']:8.1f} ms  max {writes[label]['max_ms']:8.1f} ms  [{status}]",
            flush=True,
        )
    result["writes"] = writes
    result["recompute_steps_ms_median"] = {k: statistics.median(v) for k, v in step_ms.items()}

    # ------------------------------------------------------------------ impact simulator (cold = cache cleared)
    imp: dict[str, Any] = {}
    for label, reps, n in [("impact R=1 cold", 1, args.n_impact), ("impact R=20 cold", 20, args.n_impact20)]:
        if (only and label not in only) or n <= 0:
            continue
        ms = []
        status = 0
        for _ in range(n):
            impact.clear_cache()
            t = time.perf_counter()
            r = client.post(f"{api}/sim/impact", params={"days": 90, "replications": reps}, headers=hdr)
            ms.append((time.perf_counter() - t) * 1000)
            status = r.status_code
        imp[label] = {**_stats(ms), "status": status, "bytes": len(r.content)}
        print(
            f"{label:22s} p50 {imp[label]['p50_ms']:8.1f} ms  max {imp[label]['max_ms']:8.1f} ms  [{status}]",
            flush=True,
        )
    if not only or "impact R=1 cached" in only:
        client.post(f"{api}/sim/impact", params={"days": 90, "replications": 1}, headers=hdr)
        ms = []
        for _ in range(max(3, args.n // 3)):
            t = time.perf_counter()
            client.post(f"{api}/sim/impact", params={"days": 90, "replications": 1}, headers=hdr)
            ms.append((time.perf_counter() - t) * 1000)
        imp["impact R=1 cached"] = _stats(ms)
    result["impact"] = imp

    # ------------------------------------------------------------------ optional cProfile of the slowest reads
    if args.profile and rows:
        dbs.reset_database()
        slow = sorted(rows, key=lambda k: -rows[k]["p50_ms"])[: args.profile]
        prof_out: dict[str, str] = {}
        for label in slow:
            call = dict(reads)[label]
            pr = cProfile.Profile()
            pr.enable()
            for _ in range(5):
                call()
            pr.disable()
            buf = io.StringIO()
            pstats.Stats(pr, stream=buf).sort_stats("cumulative").print_stats(25)
            prof_out[label] = buf.getvalue()
            print(f"\n==== profile: {label} ====\n{buf.getvalue()}")
        result["profile"] = prof_out

    client.__exit__(None, None, None)
    dbs.get_engine().dispose()
    result["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
    if args.out:
        Path(args.out).write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(f"\nwritten {args.out}")
    shutil.rmtree(tmp, ignore_errors=True)
    return 0


ENGINE_TABLES = (
    "engine_runs",
    "stockout_risk",
    "expiry_risk",
    "transfer_proposals",
    "proposal_alternatives",
    "purchase_suggestions",
    "surplus",
    "forecasts",
    "forecast_eval",
    "forecast_metrics",
    "signals",
    "alerts",
    "data_quality_issues",
    "explanations",
    "sim_state",
)
# Wall-clock values differ between any two builds: timestamps (*_at), durations and per-step / per-solve timings.
_WALL_KEY = re.compile(r"(^|_)(ms|s|wall|seconds|elapsed|duration)$|_at$|^duration")


def _strip_wall(o: Any) -> Any:
    if isinstance(o, dict):
        return {k: _strip_wall(v) for k, v in o.items() if not _WALL_KEY.search(str(k))}
    if isinstance(o, list):
        return [_strip_wall(v) for v in o]
    return o


def engine_output_digest(db: Path) -> dict[str, tuple[int, str]]:
    """(rows, first 16 hex digits of a SHA-256) per engine-output table, rows in primary-key order. The run id (random suffix) is replaced
    by a constant, wall-clock columns / JSON keys are dropped, and `facts_hash` (a hash over facts that contain the
    run id) is skipped: the facts themselves are compared."""
    import hashlib

    con = sqlite3.connect(db)
    try:
        run_id = str(con.execute("SELECT latest_run_id FROM sim_state").fetchone()[0] or "")

        def norm(v: Any) -> Any:
            if not isinstance(v, str):
                return v
            v = v.replace(run_id, "RUN") if run_id else v
            if v[:1] in "[{":
                try:
                    return json.dumps(_strip_wall(json.loads(v)), sort_keys=True)
                except ValueError:
                    return v
            return v

        out: dict[str, tuple[int, str]] = {}
        for t in ENGINE_TABLES:
            info = list(con.execute(f"PRAGMA table_info({t})"))
            cols = [r[1] for r in info if not _WALL_KEY.search(r[1]) and r[1] != "facts_hash"]
            pk = [r[1] for r in sorted(info, key=lambda r: r[5]) if r[5] > 0] or ["rowid"]
            rows = [
                [norm(v) for v in r] for r in con.execute(f"SELECT {', '.join(cols)} FROM {t} ORDER BY {', '.join(pk)}")
            ]
            out[t] = (len(rows), hashlib.sha256(json.dumps(rows, default=str).encode()).hexdigest()[:16])
        return out
    finally:
        con.close()


def logging_quiet() -> None:
    """Silence INFO logs (one line per HTTP request would distort the timings)."""
    import logging

    logging.disable(logging.INFO)


if __name__ == "__main__":
    sys.exit(main())
