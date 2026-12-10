"""GET /expiry: FEFO expiry projection of the latest engine run (docs/API.md)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import OptIdQuery, scoped_facility
from app.core.rbac import get_current_user
from app.db.models import Batch, ExpiryRisk, Facility, Medicine, User
from app.db.session import get_db
from app.engines.pipeline import latest_run_id
from app.engines.refs import facility_ref, load_refs, medicine_ref

router = APIRouter(prefix="/expiry", tags=["expiry"])

WINDOW_30D = 30


def iso_monday(d: date) -> str:
    """The ISO date of the Monday of d's week (expiry is bucketed by week)."""
    return (d - timedelta(days=d.weekday())).isoformat()


def expiry_row(r: ExpiryRisk, fac: Facility | None, med: Medicine | None, lot_no: str | None) -> dict[str, Any]:
    """One expiry-risk row as returned by GET /expiry."""
    return {
        "id": r.id,
        "batch_id": r.batch_id,
        "lot_no": lot_no,
        "facility": facility_ref(fac),
        "medicine": medicine_ref(med),
        "expiry_date": r.expiry_date.isoformat(),
        "days_to_expiry": r.days_to_expiry,
        "qty_on_hand": r.qty_on_hand,
        "expected_consumed_before_expiry": r.expected_consumed_before_expiry,
        "units_at_risk": r.units_at_risk,
        "value_at_risk_inr": r.value_at_risk_inr,
        "action": r.action,
        "expiry_week": iso_monday(r.expiry_date),
    }


@router.get("")
def list_expiry(
    horizon: int = Query(90, ge=1, le=365),
    facility_id: OptIdQuery = None,
    medicine_id: OptIdQuery = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """FEFO expiry projection of the latest run per batch (pharmacists: 403 for another facility)."""
    fid = scoped_facility(user, facility_id)
    run_id = latest_run_id(db)
    empty = {
        "horizon_days": horizon,
        "total_units_at_risk": 0,
        "total_value_at_risk_inr": 0.0,
        "value_at_risk_30d_inr": 0.0,
        "items": [],
    }
    if run_id is None:
        return empty
    q = select(ExpiryRisk).where(ExpiryRisk.run_id == run_id)
    if fid is not None:
        q = q.where(ExpiryRisk.facility_id == fid)
    if medicine_id is not None:
        q = q.where(ExpiryRisk.medicine_id == medicine_id)
    rows = list(db.scalars(q.order_by(ExpiryRisk.expiry_date, ExpiryRisk.value_at_risk_inr.desc(), ExpiryRisk.id)))
    in_horizon = [r for r in rows if r.days_to_expiry <= horizon]
    lots = (
        dict(db.execute(select(Batch.id, Batch.lot_no).where(Batch.id.in_({r.batch_id for r in in_horizon}))).all())
        if in_horizon
        else {}
    )
    facs, meds = load_refs(db)
    items = [expiry_row(r, facs.get(r.facility_id), meds.get(r.medicine_id), lots.get(r.batch_id)) for r in in_horizon]
    return {
        "horizon_days": horizon,
        "total_units_at_risk": int(sum(r.units_at_risk for r in in_horizon)),
        "total_value_at_risk_inr": round(sum(r.value_at_risk_inr for r in in_horizon), 2),
        "value_at_risk_30d_inr": round(sum(r.value_at_risk_inr for r in rows if r.days_to_expiry <= WINDOW_30D), 2),
        "items": items,
    }
