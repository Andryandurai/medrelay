"""Verify MedRelay against the challenge's problem statement and print the traceability matrix.

    backend\\.venv\\Scripts\\python.exe scripts\\verify_problem_statement.py            # fresh seed (~20 s) + all rows
    backend\\.venv\\Scripts\\python.exe scripts\\verify_problem_statement.py --only F1,PREVENT
    backend\\.venv\\Scripts\\python.exe scripts\\verify_problem_statement.py --seed backend\\data\\seed.db --json out.json

Runs the executable matrix in backend/app/tests/problem_statement/checks.py (the same checks the pytest
tests use) on copies of a seeded database and prints PASS/FAIL per row with the measured evidence.
Exit code 0 only when every selected row passes. Every row works on its own copy, so --seed is
never modified. All data is SIMULATED; GEMINI_API_KEY is cleared (template explanations), and no
secret is read or printed.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
import os
import secrets
import shutil
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
BACKEND = REPO / "backend"


def _fmt(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str, separators=(", ", ": "))


def _seed_state(seed: Path) -> str:
    """The seed file's own simulated date and SIM_SEED (read-only), not the configured defaults: a seed
    that was advanced or built with another SIM_SEED is visible before its rows fail."""
    try:
        con = sqlite3.connect(f"file:{seed.as_posix()}?mode=ro", uri=True)
        try:
            row = con.execute("SELECT current_sim_date, seed FROM sim_state WHERE id = 1").fetchone()
        finally:
            con.close()
    except sqlite3.Error as exc:
        return f"seed file unreadable ({exc.__class__.__name__})"
    return f"seed file: sim date {row[0]}, SIM_SEED {row[1]}" if row else "seed file has no sim_state row"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run the MedRelay problem-statement traceability matrix.")
    ap.add_argument("--seed", help="existing seed.db to copy from (default: build a fresh one)")
    ap.add_argument("--only", help="comma-separated row keys, e.g. EX,F1,PREVENT")
    ap.add_argument("--json", help="also write the results to this JSON file")
    ap.add_argument("--quiet", action="store_true", help="one line per row, no evidence")
    args = ap.parse_args(argv)
    if args.seed and not Path(args.seed).is_file():
        print(f"--seed: no such file: {args.seed}")
        return 2

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    tmp = Path(tempfile.mkdtemp(prefix="medrelay-verify-"))
    # Isolated, deterministic environment, set BEFORE the app is imported.
    os.environ["DATABASE_URL"] = "sqlite:///" + (tmp / "work.db").as_posix()
    os.environ["SEED_DB_PATH"] = str(tmp / "no-seed.db")
    os.environ["DEMO_MODE"] = "true"
    os.environ["GEMINI_API_KEY"] = ""  # template mode: offline and reproducible
    os.environ.setdefault("JWT_SECRET", secrets.token_urlsafe(48))  # throwaway, never printed
    sys.path.insert(0, str(BACKEND))
    logging.disable(logging.WARNING)

    from app.core.config import get_settings
    from app.db.seed_demo import build_seed
    from app.tests.problem_statement import checks

    only = {k.strip().upper() for k in args.only.split(",")} if args.only else None
    unknown = only - {k for k, _ in checks.CHECKS} if only else set()
    if unknown:
        print(f"unknown row keys: {sorted(unknown)}; known: {[k for k, _ in checks.CHECKS]}")
        shutil.rmtree(tmp, ignore_errors=True)  # the temp dir is created above; do not leave it behind
        return 2

    try:
        t0 = time.perf_counter()
        if args.seed:
            seed = Path(args.seed).resolve()
            seed_note = f"copied from {seed}"
        else:
            seed = tmp / "seed.db"
            build_seed(seed, run_engines=True, log=lambda *a: None)
            seed_note = f"fresh seed built in {time.perf_counter() - t0:.1f} s"
        st = get_settings()
        print("MedRelay: problem-statement verification (SIMULATED data; template explanations, no API key)")
        print(f"configured: SIM_SEED={st.sim_seed}, start date {st.sim_start_date}; {seed_note}; {_seed_state(seed)}\n")
        world = checks.World(seed, tmp / "copies")
        rows: list[dict[str, Any]] = []
        try:
            for key, fn in checks.CHECKS:
                if only and key not in only:
                    continue
                t1 = time.perf_counter()
                res = checks.run_check(fn, world)
                secs = time.perf_counter() - t1
                status = "PASS" if res.passed else "FAIL"
                print(f"[{status}] {key:<8} {res.title}  ({secs:.1f} s)")
                if not args.quiet:
                    for k, v in res.evidence.items():
                        print(f"           {k}: {_fmt(v)}")
                for msg in res.failures:
                    print(f"     FAIL: {msg}")
                rows.append(
                    {
                        "key": key,
                        "title": res.title,
                        "status": status,
                        "seconds": round(secs, 1),
                        "evidence": res.evidence,
                        "failures": res.failures,
                    }
                )
        finally:
            world.close()
        passed = sum(1 for r in rows if r["status"] == "PASS")
        print(
            f"\n{passed}/{len(rows)} rows PASS in {time.perf_counter() - t0:.1f} s"
            + ("" if passed == len(rows) else "  <-- see FAIL lines above")
        )
        if args.json:
            Path(args.json).write_text(_fmt({"sim_seed": st.sim_seed, "rows": rows}), encoding="utf-8")
        return 0 if passed == len(rows) else 1
    finally:
        # The app keeps its own SQLite file (tmp/work.db) open; Windows cannot delete an open file, so
        # without this every run left a medrelay-verify-* folder behind in the temp directory.
        with contextlib.suppress(Exception):  # cleanup must never mask the result
            from app.db.session import get_engine

            get_engine().dispose()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
