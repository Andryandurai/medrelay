"""GET /models/metrics: forecast backtest quality + spike/outbreak signals (docs/API.md, Engines I slice)."""

from __future__ import annotations

import statistics
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.v1.refs import facility_ref, load_refs, medicine_ref
from app.core.rbac import facility_scope, get_current_user
from app.db.models import EngineRun, ForecastMetric, Signal, User
from app.db.session import get_db
from app.engines.pipeline import latest_run_id

router = APIRouter(prefix="/models", tags=["models"])


def _median(xs: list[float]) -> float | None:
    return round(float(statistics.median(xs)), 4) if xs else None


def _mean(xs: list[float]) -> float | None:
    return round(float(sum(xs) / len(xs)), 4) if xs else None


def _share(flags: list[bool]) -> float | None:
    return round(sum(1 for f in flags if f) / len(flags), 4) if flags else None


def spike_eval_of(run: EngineRun | None) -> dict[str, Any] | None:
    if run is None:
        return None
    for st in run.steps or []:
        if st.get("name") == "spikes" and st.get("status") == "ok":
            s = st.get("summary") or {}
            return {"precision": s.get("precision"), "recall": s.get("recall"),
                    "n_events": int(s.get("n_events") or 0), "n_signals": int(s.get("n_signals") or 0)}
    return None


@router.get("/metrics")
def metrics(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    run_id = latest_run_id(db)
    scope = facility_scope(user)
    empty: dict[str, Any] = {"run_id": run_id, "n_series": 0, "share_beating_naive": None, "median_mase": None,
                             "mean_wape": None, "mean_p90_coverage": None, "by_class": {}, "series": [],
                             "spike_eval": None, "signals": []}
    if run_id is None:
        return empty
    q = select(ForecastMetric).where(ForecastMetric.run_id == run_id)
    if scope is not None:
        q = q.where(ForecastMetric.facility_id == scope)
    rows = list(db.scalars(q.order_by(ForecastMetric.facility_id, ForecastMetric.medicine_id)))
    facs, meds = load_refs(db)
    scored = [r for r in rows if r.mase is not None]
    by_class: dict[str, dict[str, Any]] = {}
    for cls in sorted({r.demand_class for r in rows}):
        members = [r for r in rows if r.demand_class == cls]
        sc = [r for r in members if r.mase is not None]
        by_class[cls] = {"n": len(members), "median_mase": _median([float(r.mase) for r in sc]),  # type: ignore[arg-type]
                         "share_beating_naive": _share([bool(r.beats_naive) for r in sc])}
    series = [{
        "facility": facility_ref(facs.get(r.facility_id)), "medicine": medicine_ref(meds.get(r.medicine_id)),
        "demand_class": r.demand_class, "model": r.model, "mase": r.mase, "wape": r.wape,
        "p90_coverage": r.p90_coverage, "beats_naive": r.beats_naive,
    } for r in rows]

    sig_rows = list(db.scalars(select(Signal).where(Signal.run_id == run_id).order_by(Signal.date.desc(), Signal.id)))
    if scope is not None:
        sig_rows = [s for s in sig_rows if s.facility_id == scope
                    or scope in {int(x) for x in (s.details or {}).get("facility_ids", [])}]
    signals = [{
        "kind": s.kind, "facility": facility_ref(facs.get(s.facility_id)) if s.facility_id else None,
        "medicine": medicine_ref(meds.get(s.medicine_id)) if s.medicine_id else None,
        "therapeutic_group": s.therapeutic_group, "date": s.date.isoformat(), "score": s.score,
        "details": s.details or {},
    } for s in sig_rows]
    return {
        "run_id": run_id,
        "n_series": len(rows),
        "share_beating_naive": _share([bool(r.beats_naive) for r in scored]),
        "median_mase": _median([float(r.mase) for r in scored]),  # type: ignore[arg-type]
        "mean_wape": _mean([float(r.wape) for r in rows if r.wape is not None]),
        "mean_p90_coverage": _mean([float(r.p90_coverage) for r in rows if r.p90_coverage is not None]),
        "by_class": by_class,
        "series": series,
        "spike_eval": spike_eval_of(db.get(EngineRun, run_id)),
        "signals": signals,
    }
