"""Engine pipeline. Runs at seed time, on Recompute and after each time-machine advance.

Contract for every step module: it defines

    def run_step(ctx: PipelineContext) -> dict[str, Any]

which reads inputs from the DB (and/or ctx.cache), writes its outputs to its own tables tagged
with ctx.run_id, and returns a small JSON-able summary. A step whose module is missing is
recorded as "skipped"; a step that raises is recorded as "error" and later steps still run
(run status PARTIAL) so the demo degrades gracefully.
Determinism: use app.engines.common.rng_for(ctx.sim_date, ...) for all randomness.
"""

from __future__ import annotations

import importlib
import logging
import time
import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import (
    DataQualityIssue,
    EngineRun,
    ExpiryRisk,
    Forecast,
    ForecastEval,
    ForecastMetric,
    Signal,
    StockoutRisk,
    Surplus,
    utcnow,
)
from app.engines.common import get_sim_state
from app.engines.params import ENGINE_VERSION, EngineParams, load_params

log = logging.getLogger("medrelay.pipeline")

STEPS: list[tuple[str, str]] = [
    ("validate", "app.engines.validate"),  # data quality + freshness flags
    ("forecast", "app.engines.forecast"),  # 60-day P10/P50/P90 + backtest metrics
    ("risk", "app.engines.risk"),  # Monte-Carlo stockout risk
    ("expiry", "app.engines.expiry"),  # FEFO expiry projection
    ("surplus", "app.engines.surplus"),  # shareable units
    ("spikes", "app.engines.spikes"),  # demand spikes + outbreak signal
    ("optimise", "app.engines.redistribute"),  # CP-SAT transfer proposals
    ("procure", "app.engines.procurement"),  # max-min PO suggestions after transfers
    ("explain", "app.engines.explain"),  # facts -> template / LLM text
    ("notify", "app.engines.notify"),  # alerts
]

# Output tables pruned to the most recent KEEP_RUNS runs.
PRUNED_TABLES = (Forecast, ForecastMetric, ForecastEval, StockoutRisk, ExpiryRisk, Surplus, Signal, DataQualityIssue)
KEEP_RUNS = 3


@dataclass
class PipelineContext:
    """State shared by the steps of one run: DB session, run id, sim date, params and a step cache."""

    session: Session
    run_id: str
    sim_date: date
    params: EngineParams
    trigger: str
    cache: dict[str, Any] = field(default_factory=dict)


def new_run_id(sim_date: date) -> str:
    """A run id: R, the sim date (YYYYMMDD), a dash and 6 random hex characters."""
    return f"R{sim_date:%Y%m%d}-{uuid.uuid4().hex[:6]}"


def run_pipeline(session: Session, trigger: str = "recompute", only: list[str] | None = None) -> EngineRun:
    """Run the engine steps in order as one engine_runs row and return it.

    A step that raises is recorded as "error" and the later steps still run (status PARTIAL); `only` limits
    the run to the named steps. Output tables are pruned to the last KEEP_RUNS runs, then the session commits.
    """
    state = get_sim_state(session)
    sim_date = state.current_sim_date
    run = EngineRun(
        id=new_run_id(sim_date),
        sim_date=sim_date,
        trigger=trigger,
        status="RUNNING",
        engine_version=ENGINE_VERSION,
        steps=[],
    )
    session.add(run)
    session.flush()
    ctx = PipelineContext(
        session=session, run_id=run.id, sim_date=sim_date, params=load_params(session), trigger=trigger
    )
    t_run = time.perf_counter()
    steps: list[dict[str, Any]] = []
    errors = 0
    for name, module_path in STEPS:
        if only is not None and name not in only:
            continue
        t0 = time.perf_counter()
        try:
            mod = importlib.import_module(module_path)
        except ModuleNotFoundError as exc:
            if exc.name and module_path.startswith(exc.name):
                steps.append({"name": name, "status": "skipped", "ms": 0, "summary": {}, "error": None})
                continue
            raise
        fn = getattr(mod, "run_step", None)
        if fn is None:
            steps.append({"name": name, "status": "skipped", "ms": 0, "summary": {}, "error": "no run_step"})
            continue
        try:
            with session.begin_nested():
                summary = fn(ctx) or {}
            status = "ok"
            err = None
        except Exception as exc:  # degrade gracefully, record the error
            errors += 1
            status = "error"
            summary = {}
            err = type(exc).__name__  # the class only: messages can hold SQL; details go to the server log
            log.exception("pipeline step %s failed", name)
        steps.append(
            {
                "name": name,
                "status": status,
                "ms": int((time.perf_counter() - t0) * 1000),
                "summary": summary,
                "error": err,
            }
        )
    run.steps = steps
    run.status = "OK" if errors == 0 else ("FAILED" if errors == len(steps) else "PARTIAL")
    run.finished_at = utcnow()
    run.duration_ms = int((time.perf_counter() - t_run) * 1000)
    state.latest_run_id = run.id
    _prune(session)
    session.commit()
    return run


def latest_run_id(session: Session) -> str | None:
    """Id of the latest engine run (None before the first run)."""
    return get_sim_state(session).latest_run_id


def _prune(session: Session) -> None:
    keep = list(session.scalars(select(EngineRun.id).order_by(EngineRun.started_at.desc()).limit(KEEP_RUNS)))
    if not keep:
        return
    for model in PRUNED_TABLES:
        session.execute(delete(model).where(model.run_id.not_in(keep)))
