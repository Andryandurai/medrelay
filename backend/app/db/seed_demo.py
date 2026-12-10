"""Seed builder: python -m app.db.seed_demo --out data/seed.db  (run from backend/).

Builds a fresh SQLite file at --out: the simulated network, catalogue, 365 days of history,
Scenario 0, demo users (DEMO_MODE only) and the first engine-pipeline run. Fully deterministic
from settings.sim_seed. Everything is SIMULATED.
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.db.models import (
    Base,
    Batch,
    ConsumptionDaily,
    IncomingShipment,
    LeadTime,
    OutbreakEvent,
    SimState,
    StockLedger,
)
from app.db.session import make_engine
from app.engines.common import rng_for
from app.engines.params import EngineParams
from app.sim import catalogue, history, network, scenario0

CHUNK = 20_000


def _bulk(session: Session, model: Any, rows: list[dict[str, Any]]) -> None:
    for i in range(0, len(rows), CHUNK):
        part = rows[i : i + CHUNK]
        if part:
            session.execute(insert(model), part)


def build_into(session: Session, *, run_engines: bool = True, log: Any = print) -> dict[str, Any]:
    """Generate everything into an empty schema. Returns timings + counts."""
    st = get_settings()
    today = date.fromisoformat(st.sim_start_date)
    params = EngineParams()
    timings: dict[str, float] = {}
    t0 = time.perf_counter()

    facs = network.build_network(session, today, params)
    meds, sups = catalogue.build_catalogue(session, rng_for("catalogue"))
    lead_times = {lt.medicine_id: lt for lt in session.scalars(select(LeadTime))}
    timings["network_catalogue_s"] = time.perf_counter() - t0

    t1 = time.perf_counter()
    res = history.generate(facs, meds, sups, lead_times, today, rng_for("history", today), params)
    s0 = scenario0.apply(res.book, facs, meds, res.profiles, res.shipments, today, rng_for("scenario0", today))
    timings["history_sim_s"] = time.perf_counter() - t1

    t2 = time.perf_counter()
    abc = catalogue.abc_classes(res.annual_value)
    for m in meds.values():
        m.abc_class = abc.get(m.id, "C")
    session.flush()
    _bulk(session, Batch, [b.as_row() for b in res.batches])
    _bulk(session, StockLedger, res.book.ledger)
    _bulk(session, ConsumptionDaily, res.consumption)
    _bulk(session, IncomingShipment, res.shipments)
    _bulk(session, OutbreakEvent, res.outbreaks)
    state = session.get(SimState, 1)
    if state is None:
        state = SimState(id=1, current_sim_date=today, seed=st.sim_seed, active_scenarios=[], scenario0_loaded=True)
        session.add(state)
    else:
        state.current_sim_date = today
        state.seed = st.sim_seed
        state.active_scenarios = []
        state.scenario0_loaded = True
    session.flush()
    if st.demo_mode:
        from app.db.demo_accounts import seed_demo_users

        seed_demo_users(session)
    session.commit()
    timings["insert_s"] = time.perf_counter() - t2

    run_info: dict[str, Any] = {}
    if run_engines:
        t3 = time.perf_counter()
        from app.engines.pipeline import run_pipeline

        run = run_pipeline(session, trigger="seed")
        run_info = {
            "run_id": run.id,
            "status": run.status,
            "steps": {s["name"]: s["status"] for s in (run.steps or [])},
        }
        timings["pipeline_s"] = time.perf_counter() - t3
    timings["total_s"] = time.perf_counter() - t0

    counts = {
        model.__tablename__: int(session.scalar(select(func.count()).select_from(model)) or 0)
        for model in Base.__subclasses__()
    }
    return {
        "timings": {k: round(v, 2) for k, v in timings.items()},
        "counts": counts,
        "history": res.stats,
        "scenario0": s0,
        "run": run_info,
    }


def build_seed(out: str | Path, *, run_engines: bool = True, log: Any = print) -> dict[str, Any]:
    out_path = Path(out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-wal", "-shm", "-journal"):
        f = Path(str(out_path) + suffix)
        if f.exists():
            f.unlink()
    engine = make_engine("sqlite:///" + out_path.as_posix())
    try:
        Base.metadata.create_all(engine)
        factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
        with factory() as session:
            info = build_into(session, run_engines=run_engines, log=log)
            session.commit()
        # fold the WAL into the main file so the seed is a single self-contained file
        with engine.connect() as conn:
            conn.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
            conn.exec_driver_sql("PRAGMA journal_mode=DELETE")
    finally:
        engine.dispose()
    info["out"] = str(out_path)
    return info


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build the MedRelay simulated seed database.")
    ap.add_argument("--out", default="data/seed.db", help="output SQLite file (deleted first if it exists)")
    ap.add_argument("--no-engines", action="store_true", help="skip the engine pipeline run")
    args = ap.parse_args(argv)
    info = build_seed(args.out, run_engines=not args.no_engines)
    print(f"Seed written to {info['out']}")
    print("Timings (s):", ", ".join(f"{k}={v}" for k, v in info["timings"].items()))
    print("History:", info["history"])
    print("Scenario 0:", info["scenario0"])
    if info["run"]:
        print("Pipeline run:", info["run"])
    print("Row counts:")
    for k, v in sorted(info["counts"].items()):
        print(f"  {k:24s} {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
