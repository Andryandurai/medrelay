"""Impact simulator endpoint (plan 6.9): POST /api/v1/sim/impact?days=90&replications=20&sensitivity=false.

Read-only counterfactual replay (nothing is written to the database), so no audit row is written.
The result is cached in-process by the latest engine run id + a state fingerprint + days + replications +
sensitivity. Top-level `policies` (with kpis and series) are replication 0, exactly the single replay the
UI always showed; the depth package adds `replications`, `uncertainty`, `paired`, `cost_effectiveness`,
`runtime` and, with sensitivity=true (slower), `sensitivity` (docs/depth/impact.md).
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
               replications: int = Query(impact.DEFAULT_REPLICATIONS, ge=impact.MIN_REPLICATIONS,
                                         le=impact.MAX_REPLICATIONS,
                                         description="Independent demand replications (replication 0 = the "
                                                     "single replay shown in policies)"),
               sensitivity: bool = Query(False, description="Add the one-at-a-time tornado (slower)"),
               _user: User = Depends(require_permission("impact:run")), db: Session = Depends(get_db)) -> dict:
    """Simulated outcome on simulated data: three policies (REACTIVE, STATIC_MAXMIN, MEDRELAY) on the same demand."""
    try:
        return impact.cached_simulate(db, days, replications=replications, sensitivity=sensitivity)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
