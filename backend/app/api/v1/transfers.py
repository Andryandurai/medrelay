"""Approved transfers: dispatch, receipt and the printable note (docs/API.md)."""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.deps import MAX_QTY, MAX_REASON, IdPath, OptIdQuery, get_visible, parse_status, run_service
from app.core.rbac import facility_scope, get_current_user, require_permission
from app.db.models import TransferProposal, User
from app.db.session import get_db
from app.services import pdf
from app.services import transfers as svc

router = APIRouter(prefix="/transfers", tags=["transfers"])


class ReceiveIn(BaseModel):
    """Receipt confirmation; received_qty defaults to the dispatched quantity."""

    received_qty: int | None = Field(default=None, ge=0, le=MAX_QTY)


class CancelIn(BaseModel):
    """Reason for cancelling an approved transfer (stored in the audit log)."""

    reason: str = Field(min_length=1, max_length=MAX_REASON)


@router.get("")
def list_transfers(status: str | None = None, medicine_id: OptIdQuery = None, facility_id: OptIdQuery = None,
                   user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict]:
    """Approved and later transfers with status, medicine and facility filters (facility-scoped)."""
    statuses = parse_status(status) or list(svc.LIFECYCLE_AFTER_PROPOSAL)
    q = select(TransferProposal).where(TransferProposal.status.in_(statuses))
    if medicine_id is not None:
        q = q.where(TransferProposal.medicine_id == medicine_id)
    if facility_id is not None:
        q = q.where(or_(TransferProposal.from_facility_id == facility_id,
                        TransferProposal.to_facility_id == facility_id))
    scope = facility_scope(user)
    if scope is not None:
        q = q.where(or_(TransferProposal.from_facility_id == scope, TransferProposal.to_facility_id == scope))
    rows = list(db.scalars(q.order_by(TransferProposal.id.desc()).limit(1000)))
    return svc.proposals_out(db, rows, user)


@router.post("/{proposal_id}/dispatch")
def dispatch_transfer(proposal_id: IdPath, user: User = Depends(require_permission("transfer:dispatch")),
                      db: Session = Depends(get_db)) -> dict:
    """Dispatch an approved transfer after a live re-check (perm transfer:dispatch; audited; 409 on refusal)."""
    get_visible(db, proposal_id, user)
    p = run_service(db, lambda: svc.dispatch(db, proposal_id, user))
    return svc.one_out(db, p, user)


@router.post("/{proposal_id}/receive")
def receive_transfer(proposal_id: IdPath, body: ReceiveIn | None = Body(default=None),
                     user: User = Depends(require_permission("transfer:receive")),
                     db: Session = Depends(get_db)) -> dict:
    """Confirm receipt, by default of the dispatched quantity (perm transfer:receive; audited; 409/422)."""
    get_visible(db, proposal_id, user)
    rq = body.received_qty if body is not None else None
    p = run_service(db, lambda: svc.receive(db, proposal_id, user, rq))
    return svc.one_out(db, p, user)


@router.post("/{proposal_id}/cancel")
def cancel_transfer(proposal_id: IdPath, body: CancelIn, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)) -> dict:
    """PROPOSED/APPROVED -> CANCELLED (approvers, or the requester); releases the reserved stock and the
    pending incoming shipment, e.g. when an approved transfer fails its re-check at dispatch time."""
    get_visible(db, proposal_id, user)
    p = run_service(db, lambda: svc.cancel(db, proposal_id, user, body.reason))
    return svc.one_out(db, p, user)


@router.get("/{proposal_id}/note.pdf")
def transfer_note(proposal_id: IdPath, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> Response:
    """The transfer note as a PDF (404 if unknown or out of scope)."""
    get_visible(db, proposal_id, user)
    data = pdf.transfer_note_pdf(db, proposal_id)
    return Response(content=data, media_type="application/pdf",
                    headers={"Content-Disposition": f'inline; filename="medrelay-transfer-{proposal_id}.pdf"'})
