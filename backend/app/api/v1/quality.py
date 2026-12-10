"""GET /quality/issues, GET /quality/summary: data-quality issues of the latest run (validate step)
and a per-facility data trust score. See docs/engines/signals.md for the detectors and the formula."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import OptIdQuery, scoped_facility
from app.core.rbac import facility_scope, get_current_user
from app.db.models import DataQualityIssue, Facility, User
from app.db.session import get_db
from app.engines.pipeline import latest_run_id
from app.engines.refs import facility_ref, load_refs, medicine_ref
from app.engines.validate import KIND_CAP, SEVERITY_WEIGHT, trust_scores

router = APIRouter(prefix="/quality", tags=["quality"])

SEVERITIES = ("HIGH", "MEDIUM", "LOW")
SEV_ORDER = {s: i for i, s in enumerate(SEVERITIES)}


def _issues(db: Session, run_id: str, fid: int | None) -> list[DataQualityIssue]:
    q = select(DataQualityIssue).where(DataQualityIssue.run_id == run_id)
    if fid is not None:
        q = q.where(DataQualityIssue.facility_id == fid)
    return list(db.scalars(q.order_by(DataQualityIssue.id)))


@router.get("/issues")
def list_issues(
    severity: str | None = Query(None, description="HIGH|MEDIUM|LOW, or a comma list"),
    facility_id: OptIdQuery = None,
    kind: str | None = None,
    limit: int = Query(500, ge=1, le=5000),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """Data-quality issues of the latest run (pharmacists: 403 for another facility; 422 for an unknown severity)."""
    fid = scoped_facility(user, facility_id)
    run_id = latest_run_id(db)
    if run_id is None:
        return []
    wanted = None
    if severity:
        wanted = [x.strip().upper() for x in severity.split(",") if x.strip()]
        bad = [x for x in wanted if x not in SEVERITIES]
        if bad:
            raise HTTPException(422, f"Unknown severity: {', '.join(bad)}")
    facs, meds = load_refs(db)
    rows = [
        i
        for i in _issues(db, run_id, fid)
        if (wanted is None or i.severity in wanted) and (kind is None or i.kind == kind.upper())
    ]
    rows.sort(key=lambda i: (SEV_ORDER.get(i.severity, 9), i.kind, i.facility_id or 0, i.id))
    return [
        {
            "id": i.id,
            "run_id": i.run_id,
            "kind": i.kind,
            "severity": i.severity,
            "date": i.date.isoformat() if i.date else None,
            "facility": facility_ref(facs.get(i.facility_id)) if i.facility_id is not None else None,
            "medicine": medicine_ref(meds.get(i.medicine_id)) if i.medicine_id is not None else None,
            "details": i.details or {},
        }
        for i in rows[:limit]
    ]


@router.get("/summary")
def summary(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Data trust score per facility from the latest run's issues (facility-scoped)."""
    scope = facility_scope(user)
    run_id = latest_run_id(db)
    out: dict[str, Any] = {
        "run_id": run_id,
        "total": 0,
        "by_kind": {},
        "by_severity": {},
        "facilities": [],
        "trust_formula": (
            f"100 - sum over issue kinds of min({KIND_CAP:g}, sum of severity weights "
            f"HIGH {SEVERITY_WEIGHT['HIGH']:g} / MEDIUM {SEVERITY_WEIGHT['MEDIUM']:g}"
            f" / LOW {SEVERITY_WEIGHT['LOW']:g}); floored at 0"
        ),
    }
    if run_id is None:
        return out
    rows = _issues(db, run_id, scope)
    facs = [f for f in db.scalars(select(Facility).order_by(Facility.id)) if scope is None or f.id == scope]
    issues = [{"facility_id": i.facility_id, "kind": i.kind, "severity": i.severity} for i in rows]
    scores = trust_scores(issues, [f.id for f in facs])
    for i in rows:
        out["by_kind"][i.kind] = out["by_kind"].get(i.kind, 0) + 1
        out["by_severity"][i.severity] = out["by_severity"].get(i.severity, 0) + 1
    out["total"] = len(rows)
    for f in facs:
        mine = [i for i in rows if i.facility_id == f.id]
        out["facilities"].append(
            {
                "facility": facility_ref(f),
                "trust_score": scores.get(f.id, 100.0),
                "issues": len(mine),
                "by_severity": {s: sum(1 for i in mine if i.severity == s) for s in SEVERITIES},
            }
        )
    out["facilities"].sort(key=lambda x: (x["trust_score"], x["facility"]["id"]))
    return out
