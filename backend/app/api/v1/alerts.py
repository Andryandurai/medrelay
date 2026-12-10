"""Alerts: GET /alerts, POST /alerts/{id}/read.

Scope: pharmacists see alerts of their own facility plus network-wide alerts (facility_id null,
e.g. OUTBREAK); other roles see all alerts.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import Select, or_, select
from sqlalchemy.orm import Session

from app.api.deps import IdPath
from app.core.rbac import facility_scope, get_current_user
from app.db.models import Alert, User
from app.db.session import get_db
from app.engines.refs import facility_ref, load_refs, medicine_ref

router = APIRouter(prefix="/alerts", tags=["insights"])

SEVERITY_RANK = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4}


def alert_out(a: Alert, user: User, facs: dict, meds: dict) -> dict[str, Any]:
    """One alert as returned by the API, with its read state for this user."""
    return {
        "id": a.id,
        "type": a.type,
        "severity": a.severity,
        "facility": facility_ref(facs.get(a.facility_id)) if a.facility_id else None,
        "medicine": medicine_ref(meds.get(a.medicine_id)) if a.medicine_id else None,
        "message": a.message,
        "message_key": a.message_key,
        "params": a.params or {},
        "subject_type": a.subject_type,
        "subject_id": a.subject_id,
        "created_sim_date": a.created_sim_date.isoformat() if a.created_sim_date else None,
        "read": user.id in (a.read_by or []),
    }


def _visible(user: User) -> Select[Alert]:
    scope = facility_scope(user)
    q = select(Alert)
    if scope is not None:
        q = q.where(or_(Alert.facility_id == scope, Alert.facility_id.is_(None)))
    return q


@router.get("")
def list_alerts(
    unread_only: bool = False,
    limit: int = Query(50, ge=1, le=500),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """Alerts, newest first; pharmacists see their facility's alerts plus network-wide ones."""
    rows = list(db.scalars(_visible(user).order_by(Alert.created_sim_date.desc(), Alert.id.desc())))
    if unread_only:
        rows = [a for a in rows if user.id not in (a.read_by or [])]
    rows.sort(
        key=lambda a: (
            -(a.created_sim_date.toordinal() if a.created_sim_date else 0),
            SEVERITY_RANK.get(a.severity, 9),
            -a.id,
        )
    )
    facs, meds = load_refs(db)
    return [alert_out(a, user, facs, meds) for a in rows[:limit]]


@router.post("/{alert_id}/read")
def mark_read(
    alert_id: IdPath, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Mark an alert as read by the caller (404 for an unknown alert or one outside the caller's scope)."""
    a = db.scalars(_visible(user).where(Alert.id == alert_id)).first()
    if a is None:
        raise HTTPException(404, "Alert not found")
    if user.id not in (a.read_by or []):
        a.read_by = [*(a.read_by or []), user.id]  # new list so the JSON change is detected
        db.commit()
    facs, meds = load_refs(db)
    return alert_out(a, user, facs, meds)
