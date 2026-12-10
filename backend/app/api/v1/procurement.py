"""Procurement planning endpoints (docs/API.md)."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import MAX_ID, IdPath, OptIdQuery, http_error, scoped_facility
from app.core.rbac import facility_scope, get_current_user, require_permission
from app.db.models import PurchaseOrder, User
from app.db.session import get_db
from app.engines import procurement as proc
from app.engines.refs import facility_ref, load_refs, medicine_ref
from app.services import pdf

router = APIRouter(prefix="/procurement", tags=["procurement"])


class PoIn(BaseModel):
    """Purchase-order request: the suggestions to order and an optional budget cap (INR)."""

    suggestion_ids: list[Annotated[int, Field(ge=1, le=MAX_ID)]] = Field(max_length=1000)
    budget_inr: float | None = Field(default=None, ge=0, allow_inf_nan=False)  # NaN would disable the cap


def po_out(
    db: Session,
    po: PurchaseOrder,
    facs: dict | None = None,
    meds: dict | None = None,
    users: dict[int, str] | None = None,
) -> dict[str, Any]:
    """A purchase order as returned by the API, with facility, medicine and creator names."""
    if facs is None or meds is None:
        facs, meds = load_refs(db)
    name = None
    if po.created_by is not None:
        if users is not None and po.created_by in users:
            name = users[po.created_by]
        else:
            u = db.get(User, po.created_by)
            name = u.name if u is not None else None
    return {
        "id": po.id,
        "po_number": po.po_number,
        "status": po.status,
        "created_sim_date": po.created_sim_date.isoformat() if po.created_sim_date else None,
        "created_by_name": name,
        "budget_inr": po.budget_inr,
        "total_inr": po.total_inr,
        "lines": [
            {
                "facility": facility_ref(facs.get(ln.get("facility_id"))),
                "medicine": medicine_ref(meds.get(ln.get("medicine_id"))),
                "qty": ln.get("qty"),
                "packs": ln.get("packs"),
                "value_inr": ln.get("value_inr"),
            }
            for ln in (po.lines or [])
        ],
        "pdf_url": f"/api/v1/procurement/po/{po.id}.pdf",
    }


@router.get("/suggestions")
def suggestions(
    budget_inr: float | None = Query(None, ge=0, allow_inf_nan=False),
    facility_id: OptIdQuery = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Reorder suggestions of the latest run within an optional budget (pharmacists: 403 for another facility)."""
    facility_id = scoped_facility(user, facility_id)
    res = proc.suggestions_with_budget(db, budget_inr, facility_id=facility_id)
    facs, meds = load_refs(db)
    items = []
    for s, ok in res["items"]:
        m = meds.get(s.medicine_id)
        items.append(
            {
                "id": s.id,
                "facility": facility_ref(facs.get(s.facility_id)),
                "medicine": medicine_ref(m),
                "qty": s.qty,
                "packs": s.packs,
                "reorder_point": s.reorder_point,
                "max_level": s.max_level,
                "safety_stock": s.safety_stock,
                "projected_position": s.projected_position,
                "mean_daily": s.mean_daily,
                "lead_time_days": s.lead_time_days,
                "value_inr": s.value_inr,
                "priority": s.priority,
                "abc_class": m.abc_class if m is not None else None,
                "risk_level": s.risk_level,
                "transfer_covered_qty": s.transfer_covered_qty,
                "budget_ok": ok,
                "status": s.status,
            }
        )
    return {
        "budget_inr": res["budget_inr"],
        "total_required_inr": res["total_required_inr"],
        "funded_inr": res["funded_inr"],
        "unfunded_inr": res["unfunded_inr"],
        "items": items,
    }


@router.post("/po")
def create_po(
    body: PoIn, user: User = Depends(require_permission("procurement:manage")), db: Session = Depends(get_db)
) -> dict:
    """Create a purchase order from suggestions within an optional budget (perm procurement:manage; 404/409/422)."""
    try:
        po = proc.create_po(db, user, body.suggestion_ids, body.budget_inr)
    except proc.ProcurementError as exc:
        db.rollback()
        raise http_error(exc) from exc
    db.commit()
    return po_out(db, po)


def po_visible(user: User, po: PurchaseOrder) -> bool:
    """Pharmacists see only purchase orders with a line for their own facility (docs/API.md scope)."""
    scope = facility_scope(user)
    return scope is None or any(ln.get("facility_id") == scope for ln in (po.lines or []))


@router.get("/pos")
def list_pos(user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> list[dict]:
    """Purchase orders, newest first (pharmacists: orders with a line for their facility)."""
    facs, meds = load_refs(db)
    users = {u.id: u.name for u in db.scalars(select(User))}
    rows = db.scalars(select(PurchaseOrder).order_by(PurchaseOrder.id.desc()).limit(200))
    return [po_out(db, po, facs, meds, users) for po in rows if po_visible(user, po)]


@router.get("/po/{po_id}.pdf")
def po_pdf(po_id: IdPath, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> Response:
    """A purchase order as a PDF (404 if unknown or outside the caller's scope)."""
    po = db.get(PurchaseOrder, po_id)
    if po is None or not po_visible(user, po):
        raise HTTPException(404, f"Purchase order {po_id} not found")
    try:
        data = pdf.purchase_order_pdf(db, po_id)
    except pdf.PdfNotFound as exc:
        raise http_error(exc) from exc
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="medrelay-po-{po_id}.pdf"'},
    )
