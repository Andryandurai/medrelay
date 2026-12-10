"""GET /risks: Monte-Carlo stockout risk of the latest engine run (docs/API.md)."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import OptIdQuery, run_sim_date, scoped_facility
from app.core.rbac import get_current_user
from app.db.models import Facility, Medicine, StockoutRisk, User
from app.db.session import get_db
from app.engines.pipeline import latest_run_id
from app.engines.refs import facility_ref, load_refs, medicine_ref

router = APIRouter(prefix="/risks", tags=["risks"])

LEVELS = ("CRITICAL", "HIGH", "MEDIUM", "LOW")


def risk_row(r: StockoutRisk, fac: Facility | None, med: Medicine | None, sim_date: date) -> dict[str, Any]:
    """One stockout-risk row as returned by GET /risks."""
    days_p50 = r.days_p50
    return {
        "id": r.id,
        "run_id": r.run_id,
        "facility": facility_ref(fac),
        "medicine": medicine_ref(med),
        "on_hand": r.on_hand,
        "incoming_qty": r.incoming_qty,
        "daily_p50": r.daily_p50,
        "days_of_cover": r.days_of_cover,
        "lead_time_days": r.lead_time_days,
        "p_stockout_7d": r.p_stockout_7d,
        "p_stockout_14d": r.p_stockout_14d,
        "p_stockout_30d": r.p_stockout_30d,
        "days_p10": r.days_p10,
        "days_p50": days_p50,
        "days_p90": r.days_p90,
        "stockout_date_p50": (sim_date + timedelta(days=int(days_p50))).isoformat() if days_p50 is not None else None,
        "level": r.level,
        "sort_score": r.sort_score,
    }


@router.get("")
def list_risks(
    level: str | None = Query(None, description="CRITICAL|HIGH|MEDIUM|LOW, or a comma list"),
    facility_id: OptIdQuery = None,
    medicine_id: OptIdQuery = None,
    limit: int | None = Query(None, ge=1, le=10000),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """Stockout risks of the latest run, most urgent first (pharmacists: 403 for another facility; 422 bad level)."""
    fid = scoped_facility(user, facility_id)
    run_id = latest_run_id(db)
    if run_id is None:
        return []
    q = select(StockoutRisk).where(StockoutRisk.run_id == run_id)
    if level:
        wanted = [x.strip().upper() for x in level.split(",") if x.strip()]
        bad = [x for x in wanted if x not in LEVELS]
        if bad:
            raise HTTPException(422, f"Unknown level: {', '.join(bad)}")
        q = q.where(StockoutRisk.level.in_(wanted))
    if fid is not None:
        q = q.where(StockoutRisk.facility_id == fid)
    if medicine_id is not None:
        q = q.where(StockoutRisk.medicine_id == medicine_id)
    q = q.order_by(StockoutRisk.sort_score.desc(), StockoutRisk.p_stockout_7d.desc(), StockoutRisk.id)
    if limit is not None:
        q = q.limit(limit)
    facs, meds = load_refs(db)
    sim_date = run_sim_date(db, run_id)
    return [risk_row(r, facs.get(r.facility_id), meds.get(r.medicine_id), sim_date) for r in db.scalars(q)]
