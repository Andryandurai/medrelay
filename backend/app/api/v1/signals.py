"""GET /signals, GET /signals/eval: spike / outbreak signals of the latest run and the detector
comparison (space-time scan vs CUSUM vs EWMA vs the D20 rule). See docs/engines/signals.md."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.rbac import facility_scope, get_current_user
from app.db.models import EngineRun, Signal, User
from app.db.session import get_db
from app.engines.pipeline import latest_run_id
from app.engines.refs import facility_ref, load_refs, medicine_ref

router = APIRouter(prefix="/signals", tags=["signals"])

KINDS = ("SPIKE", "OUTBREAK")


def _facility_ids(s: Signal) -> list[int]:
    ids = [int(x) for x in (s.details or {}).get("facility_ids", []) if x is not None]
    if not ids and s.facility_id is not None:
        ids = [s.facility_id]
    return ids


def _visible(s: Signal, scope: int | None) -> bool:
    return scope is None or s.facility_id == scope or scope in _facility_ids(s)


@router.get("")
def list_signals(
    kind: str | None = Query(None, description="SPIKE or OUTBREAK"),
    since: date | None = Query(None, description="only signals dated on/after this simulated date"),
    limit: int = Query(200, ge=1, le=2000),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """Spike and outbreak signals of the latest run (facility-scoped; 422 for an unknown kind)."""
    run_id = latest_run_id(db)
    if run_id is None:
        return []
    q = select(Signal).where(Signal.run_id == run_id)
    if kind:
        k = kind.strip().upper()
        if k not in KINDS:
            raise HTTPException(422, f"Unknown kind: {kind}")
        q = q.where(Signal.kind == k)
    if since is not None:
        q = q.where(Signal.date >= since)
    q = q.order_by(Signal.date.desc(), Signal.score.desc(), Signal.id)
    scope = facility_scope(user)
    facs, meds = load_refs(db)
    out: list[dict[str, Any]] = []
    for s in db.scalars(q):
        if not _visible(s, scope):
            continue
        fids = _facility_ids(s)
        out.append(
            {
                "id": s.id,
                "run_id": s.run_id,
                "kind": s.kind,
                "date": s.date.isoformat(),
                "therapeutic_group": s.therapeutic_group,
                "score": s.score,
                "method": (s.details or {}).get("method", "RULE"),
                "facility": facility_ref(facs.get(s.facility_id)) if s.facility_id is not None else None,
                "medicine": medicine_ref(meds.get(s.medicine_id)) if s.medicine_id is not None else None,
                "facilities": [facility_ref(facs.get(f)) for f in fids if f in facs],
                "details": s.details or {},
            }
        )
        if len(out) >= limit:
            break
    return out


@router.get("/eval")
def signal_eval(_user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Detector comparison of the latest run (outbreak level, full loaded history; network-wide
    metrics computed on simulated ground truth, so they are visible to every role)."""
    run_id = latest_run_id(db)
    run = db.get(EngineRun, run_id) if run_id else None
    empty: dict[str, Any] = {
        "run_id": run_id,
        "methods": [],
        "selected": None,
        "stored": {},
        "n_events": 0,
        "eval_start": None,
        "eval_end": None,
        "events": {},
        "parameters": {},
    }
    if run is None:
        return empty
    summ = next(
        (
            st.get("summary") or {}
            for st in (run.steps or [])
            if st.get("name") == "spikes" and st.get("status") == "ok"
        ),
        None,
    )
    if not summ or "methods" not in summ:
        return empty
    return {
        "run_id": run_id,
        "methods": [
            {
                k: m.get(k)
                for k in (
                    "method",
                    "precision",
                    "recall",
                    "f1",
                    "detection_lag_days",
                    "false_alarms_per_30d",
                    "false_alarms",
                    "n_signals",
                    "n_events",
                )
            }
            for m in summ["methods"]
        ],
        "selected": summ.get("method"),
        # what is actually stored as OUTBREAK rows: the selected detector plus the D20 rule's
        # non-duplicate rows, scored the same way
        "stored": {"methods": summ.get("stored_methods", [summ.get("method")]), **(summ.get("stored_eval") or {})},
        "n_events": int(summ.get("n_events") or 0),
        "eval_start": summ.get("outbreak_eval_start"),
        "eval_end": (run.sim_date - timedelta(days=1)).isoformat(),
        "events": summ.get("method_events", {}),
        "parameters": {
            "scan": summ.get("scan"),
            "series_detectors": summ.get("series_detectors"),
            "spike_detectors": summ.get("spike_detectors"),
        },
    }
