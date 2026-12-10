"""Engine pipeline runs: POST /engine/recompute (perm engine:recompute, audited) and GET /engine/runs."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import run_out
from app.core.exclusive import exclusive_sim_write
from app.core.rbac import get_current_user, require_permission
from app.db.models import EngineRun, User
from app.db.session import get_db
from app.engines.pipeline import run_pipeline
from app.services.audit import write_audit

router = APIRouter(prefix="/engine", tags=["engine"])


@router.post("/recompute")
def recompute(user: User = Depends(require_permission("engine:recompute")), db: Session = Depends(get_db)) -> dict:
    """Run the engine pipeline now and return the run (perm engine:recompute; audited)."""
    with exclusive_sim_write():
        run = run_pipeline(db, trigger="recompute")
        write_audit(db, user_id=user.id, action="ENGINE_RECOMPUTE", entity="engine_run", entity_id=run.id)
        db.commit()
        return run_out(run)


@router.get("/runs")
def runs(
    limit: int = Query(20, ge=1), _user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[dict]:
    """Recent engine runs, newest first (at most 100)."""
    rows = db.scalars(select(EngineRun).order_by(EngineRun.started_at.desc()).limit(min(limit, 100)))
    return [run_out(r) for r in rows]
