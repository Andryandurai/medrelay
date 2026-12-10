"""Availability finder: where can a medicine be obtained nearby? Any logged-in user."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import IdQuery, OptIdQuery
from app.core.rbac import get_current_user
from app.db.models import Batch, Facility, Medicine, Route, Surplus, User
from app.db.session import get_db
from app.engines.common import get_sim_state
from app.engines.refs import facility_ref

router = APIRouter(prefix="/availability", tags=["availability"])


@router.get("")
def availability(
    medicine_id: IdQuery,
    near_facility_id: OptIdQuery = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Facilities holding a medicine, nearest first, with shareable units (404 for an unknown medicine or facility)."""
    if db.get(Medicine, medicine_id) is None:
        raise HTTPException(404, "Medicine not found")
    state = get_sim_state(db)
    today = state.current_sim_date
    near_id = near_facility_id or user.facility_id
    if near_id is None:  # network roles: default to the district hospital (Facility A)
        a = db.scalars(select(Facility).where(Facility.scenario_label == "A")).first()
        near_id = a.id if a else None
    if near_id is not None and db.get(Facility, near_id) is None:
        raise HTTPException(404, "Facility not found")
    facs = {f.id: f for f in db.scalars(select(Facility))}
    on_hand: dict[int, int] = defaultdict(int)
    earliest: dict[int, str] = {}
    for b in db.scalars(
        select(Batch)
        .where(Batch.medicine_id == medicine_id, Batch.qty_on_hand > 0, Batch.expiry_date > today)
        .order_by(Batch.expiry_date)
    ):
        on_hand[b.facility_id] += b.qty_on_hand
        earliest.setdefault(b.facility_id, b.expiry_date.isoformat())
    share: dict[int, int] = defaultdict(int)
    if state.latest_run_id:
        for s in db.scalars(
            select(Surplus).where(Surplus.run_id == state.latest_run_id, Surplus.medicine_id == medicine_id)
        ):
            share[s.facility_id] += int(s.shareable_units)
    # stock would travel from the holding facility TO the requesting one (cold_chain_ok is directional)
    routes = (
        {r.from_facility_id: r for r in db.scalars(select(Route).where(Route.to_facility_id == near_id))}
        if near_id is not None
        else {}
    )
    rows: list[dict[str, Any]] = []
    for fid, qty in on_hand.items():
        f = facs.get(fid)
        if f is None or fid == near_id or f.type == "WAREHOUSE":
            continue
        r = routes.get(fid)
        rows.append(
            {
                "facility": facility_ref(f),
                "shareable_units": share.get(fid, 0),
                "on_hand": qty,
                "distance_km": r.distance_km if r else 0.0,
                "travel_minutes": r.travel_minutes if r else 0.0,
                "earliest_expiry": earliest.get(fid),
                "cold_chain_ok": bool(r.cold_chain_ok) if r else False,
                "route_available": bool(r.available) if r else False,
            }
        )
    rows.sort(key=lambda x: (not x["route_available"], x["travel_minutes"], x["facility"]["id"]))
    return rows
