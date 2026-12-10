"""Multi-stop route bundling (docs/engines/optim.md): today's vehicle plan for approved transfers."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.rbac import require_roles
from app.db.models import User
from app.db.session import get_db
from app.engines import routing as engine

router = APIRouter(prefix="/routing", tags=["routing"])


@router.get("/plan")
def routing_plan(include_proposed: bool = False,
                 _user: User = Depends(require_roles("ADMIN", "OFFICER", "WAREHOUSE")),
                 db: Session = Depends(get_db)) -> dict:
    """Bundle APPROVED transfers (and PROPOSED ones when include_proposed=true, for planning) into
    pickup-and-delivery vehicle routes; savings vs one dedicated round trip per transfer."""
    return engine.plan_for_db(db, include_proposed=include_proposed)
