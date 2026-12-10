"""Model quality endpoints (docs/API.md; method notes: docs/engines/forecast.md).

GET /models/metrics                                   forecast backtest quality, probabilistic scores,
                                                      calibration, model selection + spike/outbreak signals
GET /models/backtest/{facility_id}/{medicine_id}      rolling-origin folds of one series (selected model)
GET /models/eval?facility_id=&medicine_id=&limit=     per-series probabilistic evaluation rows
Pharmacists see only their own facility (403 for an explicit other facility_id).
"""

from __future__ import annotations

import statistics
from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import IdPath, OptIdQuery, scoped_facility
from app.core.rbac import facility_scope, get_current_user
from app.db.models import EngineRun, Facility, ForecastEval, ForecastMetric, Medicine, Signal, User
from app.db.session import get_db
from app.engines.forecast import MODEL_NAMES, POLICIES
from app.engines.pipeline import latest_run_id
from app.engines.refs import facility_ref, load_refs, medicine_ref

router = APIRouter(prefix="/models", tags=["models"])

QS = ((0.1, "p10"), (0.5, "p50"), (0.9, "p90"))


def _median(xs: list[float]) -> float | None:
    return round(float(statistics.median(xs)), 4) if xs else None


def _mean(xs: list[float]) -> float | None:
    return round(float(sum(xs) / len(xs)), 4) if xs else None


def _share(flags: list[bool]) -> float | None:
    return round(sum(1 for f in flags if f) / len(flags), 4) if flags else None


def spike_eval_of(run: EngineRun | None) -> dict[str, Any] | None:
    """Every key of the spikes step summary (passed through), with n_events / n_signals as ints."""
    if run is None:
        return None
    for st in run.steps or []:
        if st.get("name") == "spikes" and st.get("status") == "ok":
            s = dict(st.get("summary") or {})
            s.setdefault("precision", None)
            s.setdefault("recall", None)
            s["n_events"] = int(s.get("n_events") or 0)
            s["n_signals"] = int(s.get("n_signals") or 0)
            return s
    return None


def _num(d: dict[str, Any] | None, *path: str) -> float | None:
    cur: Any = d
    for p in path:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(p)
    return float(cur) if isinstance(cur, (int, float)) and not isinstance(cur, bool) else None


def _vals(xs: list[float | None]) -> list[float]:
    return [float(x) for x in xs if x is not None]


def _calibration(rows: list[ForecastEval]) -> list[dict[str, Any]]:
    """Coverage before / after the conformal adjustment, pooled over rows (equal points per series)."""
    out = []
    for q, key in QS:
        after = [getattr(r, "coverage_" + key) for r in rows]
        mid_after = [_num(r.details, "mid_coverage", key) for r in rows]
        if key == "p50":  # the point forecast is not adjusted
            before, mid_before = after, mid_after
        else:
            before = [_num(r.details, "before", "coverage_" + key) for r in rows]
            mid_before = [_num(r.details, "mid_coverage_before", key) for r in rows]
        out.append(
            {
                "q": q,
                "nominal": q,
                "adjusted": key != "p50",
                "observed_before": _mean(_vals(before)),
                "observed_after": _mean(_vals(after)),
                "mid_before": _mean(_vals(mid_before)),
                "mid_after": _mean(_vals(mid_after)),
            }
        )
    return out


def _coverage_by_lead(rows: list[ForecastEval]) -> list[dict[str, Any]]:
    """Calibrated P10 / P90 coverage per lead day of the backtest windows, from the stored folds."""
    hits: dict[int, list[int]] = {}  # lead day -> [n, hits below P10, hits below P90]
    for r in rows:
        for f in (r.details or {}).get("folds", []):
            for j, (y, lo, hi) in enumerate(zip(f["actual"], f["p10"], f["p90"], strict=False)):
                acc = hits.setdefault(j + 1, [0, 0, 0])
                acc[0] += 1
                acc[1] += int(y <= lo + 1e-9)
                acc[2] += int(y <= hi + 1e-9)
    return [{"lead": j, "p10": round(a[1] / a[0], 4), "p90": round(a[2] / a[0], 4)} for j, a in sorted(hits.items())]


def _probabilistic(rows: list[ForecastEval]) -> dict[str, Any]:
    """Aggregates of the probabilistic evaluation over the visible series (all-zero series excluded)."""
    live = [r for r in rows if r.selected_model != "zero"]
    by_class: dict[str, list[ForecastEval]] = {}
    for r in live:
        by_class.setdefault(str((r.details or {}).get("demand_class", "UNKNOWN")), []).append(r)
    fva = _vals([r.fva_pct for r in live])
    dm_p = _vals([_num(r.details, "dm_vs_naive", "p_value") for r in live])  # one-sided DM p-values
    selection: dict[str, int] = {}
    for r in rows:
        name = MODEL_NAMES.get(r.selected_model, r.selected_model)
        selection[name] = selection.get(name, 0) + 1
    nested = {p: _mean(_vals([_num(r.details, "nested_scaled_pinball", p) for r in live])) for p in POLICIES}
    differs = [(r.details or {}).get("best_unconstrained") != r.selected_model for r in live]
    return {
        "calibration": {
            "overall": _calibration(live),
            "by_class": {c: _calibration(v) for c, v in sorted(by_class.items())},
            "by_lead": _coverage_by_lead(live),
        },
        "mean_pinball": _mean(_vals([_num(r.details, "pinball_mean") for r in live])),
        "mean_pinball_before": _mean(_vals([_num(r.details, "before", "pinball_mean") for r in live])),
        "mean_scaled_pinball": _mean(_vals([_num(r.details, "scaled_pinball") for r in live])),
        "mean_crps": _mean(_vals([r.crps for r in live])),
        "fva": {
            "median": round(float(statistics.median(fva)), 2) if fva else None,
            "share_positive": _share([x > 0 for x in fva]),
            "n": len(fva),
            "share_significant": _share([p < 0.05 for p in dm_p]),
            "share_naive_significant": _share([p > 0.95 for p in dm_p]),
        },
        "model_selection": selection,
        "selection_eval": {
            "nested_scaled_pinball": nested,
            "share_unconstrained_best_differs": _share(differs),
            "n_series": len(live),
        },
    }


@router.get("/metrics")
def metrics(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Forecast quality of the latest run: backtest accuracy, probabilistic scores, calibration and signals."""
    run_id = latest_run_id(db)
    scope = facility_scope(user)
    empty: dict[str, Any] = {
        "run_id": run_id,
        "n_series": 0,
        "share_beating_naive": None,
        "median_mase": None,
        "mean_wape": None,
        "mean_p90_coverage": None,
        "by_class": {},
        "series": [],
        "spike_eval": None,
        "signals": [],
        **_probabilistic([]),
    }
    if run_id is None:
        return empty
    q = select(ForecastMetric).where(ForecastMetric.run_id == run_id)
    if scope is not None:
        q = q.where(ForecastMetric.facility_id == scope)
    rows = list(db.scalars(q.order_by(ForecastMetric.facility_id, ForecastMetric.medicine_id)))
    eq = select(ForecastEval).where(ForecastEval.run_id == run_id)
    if scope is not None:
        eq = eq.where(ForecastEval.facility_id == scope)
    evals = list(db.scalars(eq))
    ev_by_key = {(e.facility_id, e.medicine_id): e for e in evals}
    facs, meds = load_refs(db)
    scored = [r for r in rows if r.mase is not None]
    by_class: dict[str, dict[str, Any]] = {}
    for cls in sorted({r.demand_class for r in rows}):
        members = [r for r in rows if r.demand_class == cls]
        sc = [r for r in members if r.mase is not None]
        by_class[cls] = {
            "n": len(members),
            "median_mase": _median([float(m) for r in sc if (m := r.mase) is not None]),
            "share_beating_naive": _share([bool(r.beats_naive) for r in sc]),
        }
    series = []
    for r in rows:
        e = ev_by_key.get((r.facility_id, r.medicine_id))
        series.append(
            {
                "facility": facility_ref(facs.get(r.facility_id)),
                "medicine": medicine_ref(meds.get(r.medicine_id)),
                "demand_class": r.demand_class,
                "model": r.model,
                "mase": r.mase,
                "wape": r.wape,
                "p90_coverage": r.p90_coverage,
                "beats_naive": r.beats_naive,
                "pinball_mean": _num(e.details, "pinball_mean") if e else None,
                "crps": e.crps if e else None,
                "fva_pct": e.fva_pct if e else None,
            }
        )

    sig_rows = list(db.scalars(select(Signal).where(Signal.run_id == run_id).order_by(Signal.date.desc(), Signal.id)))
    if scope is not None:
        sig_rows = [
            s
            for s in sig_rows
            if s.facility_id == scope or scope in {int(x) for x in (s.details or {}).get("facility_ids", [])}
        ]
    signals = [
        {
            "kind": s.kind,
            "facility": facility_ref(facs.get(s.facility_id)) if s.facility_id else None,
            "medicine": medicine_ref(meds.get(s.medicine_id)) if s.medicine_id else None,
            "therapeutic_group": s.therapeutic_group,
            "date": s.date.isoformat(),
            "score": s.score,
            "details": s.details or {},
        }
        for s in sig_rows
    ]
    return {
        "run_id": run_id,
        "n_series": len(rows),
        "share_beating_naive": _share([bool(r.beats_naive) for r in scored]),
        "median_mase": _median([float(m) for r in scored if (m := r.mase) is not None]),
        "mean_wape": _mean([float(r.wape) for r in rows if r.wape is not None]),
        "mean_p90_coverage": _mean([float(r.p90_coverage) for r in rows if r.p90_coverage is not None]),
        "by_class": by_class,
        "series": series,
        "spike_eval": spike_eval_of(db.get(EngineRun, run_id)),
        "signals": signals,
        **_probabilistic(evals),
    }


def _metrics_of(e: ForecastEval) -> dict[str, Any]:
    d = e.details or {}
    return {
        "pinball_p10": e.pinball_p10,
        "pinball_p50": e.pinball_p50,
        "pinball_p90": e.pinball_p90,
        "pinball_mean": d.get("pinball_mean"),
        "scaled_pinball": d.get("scaled_pinball"),
        "crps": e.crps,
        "coverage_p10": e.coverage_p10,
        "coverage_p50": e.coverage_p50,
        "coverage_p90": e.coverage_p90,
        "mase": d.get("mase"),
        "wape": d.get("wape"),
        "fva_pct": e.fva_pct,
        "naive_pinball": d.get("naive_pinball"),
    }


def _row_out(e: ForecastEval, fac: Facility | None, med: Medicine | None) -> dict[str, Any]:
    d = e.details or {}
    return {
        "facility": facility_ref(fac),
        "medicine": medicine_ref(med),
        "run_id": e.run_id,
        "demand_class": d.get("demand_class"),
        "selected_model": e.selected_model,
        "selected_model_name": MODEL_NAMES.get(e.selected_model, e.selected_model),
        "metrics": _metrics_of(e),
        "before_calibration": d.get("before"),
        "mid_coverage": d.get("mid_coverage"),
        "best_unconstrained": d.get("best_unconstrained"),
        "nested_scaled_pinball": d.get("nested_scaled_pinball"),
        "dm_vs_naive": d.get("dm_vs_naive"),
        "band_offsets": d.get("band_offsets"),
        "candidates": e.candidates or [],
    }


@router.get("/backtest/{facility_id}/{medicine_id}")
def backtest(
    facility_id: IdPath, medicine_id: IdPath, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Backtest folds of one series (404 if unknown or not backtested; pharmacists: 403 for another facility)."""
    scoped_facility(user, facility_id)
    fac = db.get(Facility, facility_id)
    med = db.get(Medicine, medicine_id)
    if fac is None or med is None:
        raise HTTPException(404, "Facility or medicine not found")
    run_id = latest_run_id(db)
    e = db.get(ForecastEval, (run_id, facility_id, medicine_id)) if run_id else None
    if e is None:
        raise HTTPException(404, "No backtest for this series in the latest engine run")
    d = e.details or {}
    folds = []
    for f in d.get("folds", []):
        start = date.fromisoformat(f["origin"])
        n = len(f.get("actual", []))
        folds.append(
            {
                "origin": f["origin"],
                "dates": [(start + timedelta(days=k)).isoformat() for k in range(n)],
                "actual": f["actual"],
                "p10": f["p10"],
                "p50": f["p50"],
                "p90": f["p90"],
                "naive": f["naive"],
            }
        )
    out = _row_out(e, fac, med)
    out.update(
        folds=folds, horizon_days=d.get("h"), n_points=d.get("n_points"), calibration_class=d.get("calibration_class")
    )
    return out


@router.get("/eval")
def eval_rows(
    facility_id: OptIdQuery = None,
    medicine_id: OptIdQuery = None,
    limit: int = Query(100, ge=1, le=1000),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Per-series probabilistic evaluation rows of the latest run (pharmacists: 403 for another facility)."""
    fid = scoped_facility(user, facility_id)
    run_id = latest_run_id(db)
    if run_id is None:
        return {"run_id": None, "total": 0, "items": []}
    q = select(ForecastEval).where(ForecastEval.run_id == run_id)
    if fid is not None:
        q = q.where(ForecastEval.facility_id == fid)
    if medicine_id is not None:
        q = q.where(ForecastEval.medicine_id == medicine_id)
    # Count in SQL and load only the returned page: every loaded row decodes its large `details` JSON.
    total = int(db.scalar(select(func.count()).select_from(q.subquery())) or 0)
    rows = list(db.scalars(q.order_by(ForecastEval.facility_id, ForecastEval.medicine_id).limit(limit)))
    facs, meds = load_refs(db)
    return {
        "run_id": run_id,
        "total": total,
        "items": [_row_out(e, facs.get(e.facility_id), meds.get(e.medicine_id)) for e in rows],
    }
