"""Inventory: on-hand stock by facility x medicine with batches and latest risk."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import OptIdQuery
from app.core.rbac import facility_scope, get_current_user
from app.db.models import User
from app.db.session import get_db
from app.sim.views import inventory_rows

router = APIRouter(prefix="/inventory", tags=["inventory"])


@router.get("")
def list_inventory(facility_id: OptIdQuery = None, medicine_id: OptIdQuery = None,
                   user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict]:
    """On-hand stock by facility x medicine with batches and latest risk (pharmacists: 403 for another facility)."""
    scope = facility_scope(user)
    if scope is not None:
        if facility_id is not None and facility_id != scope:
            raise HTTPException(403, "You can view only your own facility's inventory")
        facility_id = scope
    return inventory_rows(db, facility_id=facility_id, medicine_id=medicine_id)
