"""Transfer proposals (docs/API.md, Engines II slice). Business rules live in app.services.transfers."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.rbac import facility_scope, get_current_user, require_permission
from app.db.models import TransferProposal, User
from app.db.session import get_db
from app.services import transfers as svc

router = APIRouter(prefix="/proposals", tags=["proposals"])

STATUS_ORDER = {"PROPOSED": 0, "APPROVED": 1, "DISPATCHED": 2, "IN_TRANSIT": 3, "RECEIVED": 4, "CLOSED": 5}
LEVEL_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}


class QtyIn(BaseModel):
    qty: int = Field(ge=1)


class RejectIn(BaseModel):
    reason: str = Field(min_length=1)


class CreateIn(BaseModel):
    medicine_id: int
    from_facility_id: int
    to_facility_id: int
    qty: int = Field(ge=1)


def run_service(db: Session, fn: Callable[[], Any]) -> Any:
    """Run a state-changing service call; map ServiceError to HTTP and commit on success."""
    try:
        out = fn()
    except svc.ServiceError as exc:
        db.rollback()
        raise HTTPException(exc.status_code, str(exc)) from exc
    db.commit()
    return out


def get_visible(db: Session, proposal_id: int, user: User) -> TransferProposal:
    p = db.get(TransferProposal, proposal_id)
    if p is None or not svc.visible_to(user, p):
        raise HTTPException(404, f"Proposal {proposal_id} not found")
    return p


def parse_status(status: str | None) -> list[str] | None:
    if not status:
        return None
    return [s.strip().upper() for s in status.split(",") if s.strip()]


@router.get("")
def list_proposals(status: str | None = None, medicine_id: int | None = None, facility_id: int | None = None,
                   limit: int = Query(500, ge=1, le=2000), user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)) -> list[dict]:
    q = select(TransferProposal)
    statuses = parse_status(status)
    if statuses:
        q = q.where(TransferProposal.status.in_(statuses))
    else:
        q = q.where(TransferProposal.status != "SUPERSEDED")
    if medicine_id is not None:
        q = q.where(TransferProposal.medicine_id == medicine_id)
    if facility_id is not None:
        q = q.where(or_(TransferProposal.from_facility_id == facility_id,
                        TransferProposal.to_facility_id == facility_id))
    scope = facility_scope(user)
    if scope is not None:
        q = q.where(or_(TransferProposal.from_facility_id == scope, TransferProposal.to_facility_id == scope))
    rows = list(db.scalars(q.order_by(TransferProposal.id.desc()).limit(limit)))
    out = svc.proposals_out(db, rows, user)
    out.sort(key=lambda o: (STATUS_ORDER.get(o["status"], 9), LEVEL_ORDER.get(o["receiver_level"] or "", 4),
                            -float(o["score"] or 0.0), -o["id"]))
    return out


@router.post("")
def create_proposal(body: CreateIn, user: User = Depends(require_permission("proposal:create")),
                    db: Session = Depends(get_db)) -> dict:
    p = run_service(db, lambda: svc.create_request(db, user, body.medicine_id, body.from_facility_id,
                                                   body.to_facility_id, body.qty))
    return svc.one_out(db, p, user)


@router.get("/{proposal_id}")
def get_proposal(proposal_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    return svc.one_out(db, get_visible(db, proposal_id, user), user)


@router.get("/{proposal_id}/check")
def check_proposal(proposal_id: int, qty: int | None = Query(None, ge=1), user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)) -> dict:
    p = get_visible(db, proposal_id, user)
    try:
        checks = svc.check(db, p, qty)
    except svc.ServiceError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    return {"checks": checks, "all_passed": svc.all_passed(checks)}


@router.patch("/{proposal_id}")
def edit_proposal(proposal_id: int, body: QtyIn, user: User = Depends(require_permission("proposal:edit")),
                  db: Session = Depends(get_db)) -> dict:
    get_visible(db, proposal_id, user)
    p = run_service(db, lambda: svc.edit_qty(db, proposal_id, user, body.qty))
    return svc.one_out(db, p, user)


@router.post("/{proposal_id}/approve")
def approve_proposal(proposal_id: int, user: User = Depends(require_permission("proposal:approve")),
                     db: Session = Depends(get_db)) -> dict:
    get_visible(db, proposal_id, user)
    p = run_service(db, lambda: svc.approve(db, proposal_id, user))
    return svc.one_out(db, p, user)


@router.post("/{proposal_id}/reject")
def reject_proposal(proposal_id: int, body: RejectIn, user: User = Depends(require_permission("proposal:reject")),
                    db: Session = Depends(get_db)) -> dict:
    get_visible(db, proposal_id, user)
    p = run_service(db, lambda: svc.reject(db, proposal_id, user, body.reason))
    return svc.one_out(db, p, user)
