"""Facilities: network list with risk counts and data freshness."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import IdPath
from app.core.rbac import facility_scope, get_current_user
from app.db.models import Facility, User
from app.db.session import get_db
from app.sim.views import facility_summaries, inventory_rows

router = APIRouter(prefix="/facilities", tags=["facilities"])


@router.get("")
def list_facilities(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict]:
    """Facilities with risk counts and data freshness (pharmacists: their own facility only)."""
    scope = facility_scope(user)
    return facility_summaries(db, None if scope is None else [scope])


@router.get("/{facility_id}")
def get_facility(facility_id: IdPath, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    """One facility with its inventory (404 if unknown; pharmacists: 403 for another facility)."""
    scope = facility_scope(user)
    if scope is not None and scope != facility_id:  # checked first: the answer must not reveal which ids exist
        raise HTTPException(403, "You can view only your own facility in full")
    if db.get(Facility, facility_id) is None:
        raise HTTPException(404, "Facility not found")
    out = facility_summaries(db, [facility_id])[0]
    out["inventory"] = inventory_rows(db, facility_id=facility_id)
    return out
