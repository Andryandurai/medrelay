"""Impact simulator endpoint (plan 6.9): POST /api/v1/sim/impact?days=90.

Read-only counterfactual replay (nothing is written to the database), so no audit row is written.
The result is cached in-process by the latest engine run id + a state fingerprint + days.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.rbac import require_permission
from app.db.models import User
from app.db.session import get_db
from app.sim import impact

router = APIRouter(prefix="/sim", tags=["impact"])


@router.post("/impact")
def run_impact(days: int = Query(impact.DEFAULT_DAYS, ge=impact.MIN_DAYS, le=impact.MAX_DAYS),
               _user: User = Depends(require_permission("impact:run")), db: Session = Depends(get_db)) -> dict:
    """Simulated outcome on simulated data: three policies (REACTIVE, STATIC_MAXMIN, MEDRELAY) on the same demand."""
    try:
        return impact.cached_simulate(db, days)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
