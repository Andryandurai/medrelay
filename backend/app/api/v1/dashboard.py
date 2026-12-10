"""Dashboard: GET /dashboard/summary (KPIs from the latest engine run + activity feed)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.rbac import facility_scope, get_current_user
from app.db.models import AuditLog, EngineRun, User
from app.db.session import get_db
from app.engines.common import get_sim_state
from app.engines.explain.facts import district_kpis

router = APIRouter(prefix="/dashboard", tags=["insights"])

ACTIVITY_RUNS = 5
ACTIVITY_AUDIT = 15
ACTIVITY_MAX = 15


def _run_text(r: EngineRun) -> str:
    steps = r.steps or []
    risk = next((st.get("summary") or {} for st in steps if st.get("name") == "risk"), {})
    opt = next((st.get("summary") or {} for st in steps if st.get("name") == "optimise"), {})
    bits = [f"Engine run ({r.trigger}) {r.status.lower()}"]
    if r.duration_ms is not None:
        bits.append(f"in {r.duration_ms} ms")
    extra = []
    lv = risk.get("levels")
    levels: dict[str, Any] = lv if isinstance(lv, dict) else {}
    for key, label in (("CRITICAL", "critical risks"), ("HIGH", "high risks")):
        if isinstance(levels.get(key), int):
            extra.append(f"{levels[key]} {label}")
    for key in ("proposals", "n_proposals"):
        if isinstance(opt.get(key), int):
            extra.append(f"{opt[key]} proposals")
            break
    errors = sum(1 for st in steps if st.get("status") == "error")
    if errors:
        extra.append(f"{errors} step errors")
    return " ".join(bits) + (": " + ", ".join(extra) if extra else "")


def _audit_text(a: AuditLog, names: dict[int, str]) -> str:
    who = names.get(a.user_id or -1, "System")
    what = a.action.replace("_", " ").lower()
    target = f" {a.entity.replace('_', ' ')} {a.entity_id}" if a.entity_id else f" {a.entity.replace('_', ' ')}"
    return f"{who}: {what}{target}" + (f" ({a.reason})" if a.reason else "")


@router.get("/summary")
def summary(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Command-centre KPIs of the latest engine run and the recent activity feed (facility-scoped)."""
    state = get_sim_state(db)
    run_id = state.latest_run_id
    scope = facility_scope(user)
    k = district_kpis(db, run_id, scope)
    kpis = {
        key: k[key]
        for key in (
            "facilities_at_risk",
            "critical_medicines",
            "expiry_value_30d_inr",
            "pending_approvals",
            "units_at_risk_30d",
            "in_transit",
        )
    }
    activity: list[dict[str, Any]] = []
    for r in db.scalars(select(EngineRun).order_by(EngineRun.started_at.desc()).limit(ACTIVITY_RUNS)):
        ts = r.finished_at or r.started_at
        activity.append(
            {
                "ts": ts.isoformat() if ts else None,
                "sim_date": r.sim_date.isoformat(),
                "kind": "ENGINE",
                "text": _run_text(r),
            }
        )
    aq = select(AuditLog).order_by(AuditLog.ts.desc(), AuditLog.id.desc()).limit(ACTIVITY_AUDIT)
    if scope is not None:
        aq = aq.where(AuditLog.user_id == user.id)
    audits = list(db.scalars(aq))
    ids = {a.user_id for a in audits if a.user_id}
    names = {u.id: u.name for u in db.scalars(select(User).where(User.id.in_(ids)))} if ids else {}
    for a in audits:
        activity.append(
            {
                "ts": a.ts.isoformat() if a.ts else None,
                "sim_date": a.sim_date.isoformat() if a.sim_date else None,
                "kind": "AUDIT",
                "text": _audit_text(a, names),
            }
        )
    activity.sort(key=lambda x: x["ts"] or "", reverse=True)
    return {
        "sim_date": state.current_sim_date.isoformat(),
        "run_id": run_id,
        "kpis": kpis,
        "activity": activity[:ACTIVITY_MAX],
    }
