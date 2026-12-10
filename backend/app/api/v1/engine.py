"""Engine pipeline runs: POST /engine/recompute (perm engine:recompute, audited) and GET /engine/runs."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.rbac import get_current_user, require_permission
from app.db.models import EngineRun, User
from app.db.session import get_db
from app.engines.pipeline import run_pipeline
from app.services.audit import write_audit

router = APIRouter(prefix="/engine", tags=["engine"])


def run_out(r: EngineRun) -> dict:
    return {
        "id": r.id, "sim_date": r.sim_date.isoformat(), "trigger": r.trigger, "status": r.status,
        "started_at": r.started_at.isoformat() if r.started_at else None,
        "finished_at": r.finished_at.isoformat() if r.finished_at else None,
        "duration_ms": r.duration_ms, "engine_version": r.engine_version, "steps": r.steps or [],
    }


@router.post("/recompute")
def recompute(user: User = Depends(require_permission("engine:recompute")), db: Session = Depends(get_db)) -> dict:
    run = run_pipeline(db, trigger="recompute")
    write_audit(db, user_id=user.id, action="ENGINE_RECOMPUTE", entity="engine_run", entity_id=run.id)
    db.commit()
    return run_out(run)


@router.get("/runs")
def runs(limit: int = 20, _user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict]:
    rows = db.scalars(select(EngineRun).order_by(EngineRun.started_at.desc()).limit(min(limit, 100)))
    return [run_out(r) for r in rows]
