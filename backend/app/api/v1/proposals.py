"""Transfer proposals (docs/API.md). Business rules live in app.services.transfers.

Optimiser transparency (docs/engines/optim.md): GET /proposals/solver-stats (per-medicine CP-SAT transparency of the
latest run) and GET /proposals/{id}/alternatives (other donors considered and the binding reason each was
not chosen; also embedded in GET /proposals/{id} as `alternatives`).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.api.v1.refs import facility_ref_geo, load_refs, medicine_ref
from app.core.rbac import facility_scope, get_current_user, require_permission, require_roles
from app.db.models import EngineRun, ProposalAlternative, TransferProposal, User
from app.db.session import get_db
from app.engines.common import get_sim_state
from app.engines.params import VED_WEIGHT, load_params
from app.services import transfers as svc

router = APIRouter(prefix="/proposals", tags=["proposals"])

STATUS_ORDER = {"PROPOSED": 0, "APPROVED": 1, "DISPATCHED": 2, "IN_TRANSIT": 3, "RECEIVED": 4, "CLOSED": 5}
LEVEL_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}


class QtyIn(BaseModel):
    """New quantity for a proposal (units)."""

    qty: int = Field(ge=1)


class RejectIn(BaseModel):
    """Reason for rejecting a proposal (stored in the audit log)."""

    reason: str = Field(min_length=1)


class CreateIn(BaseModel):
    """A manual transfer request: medicine, donor, receiver and quantity."""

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


# Facility-scoped users (pharmacists) see other facilities only in aggregate: the reason category and
# shareable units, not their stock levels / safety stock (same rule as the availability finder).
GENERIC_REASON = {
    "OWN_RISK": "That facility is itself at high stockout risk for this medicine.",
    "SAFETY_STOCK": "Giving any would take that facility below its safety stock.",
    "NO_SURPLUS": "That facility has no surplus of this medicine.",
    "ROUTE_CLOSED": "The road from that facility is closed.",
    "DISTANCE": "That facility is beyond the maximum transfer distance.",
    "COLD_CHAIN": "The cold chain cannot be guaranteed from that facility.",
    "SHELF_LIFE": "Its stock would arrive with too little shelf life left.",
    "USABLE_BEFORE_EXPIRY": "The receiver could not use its stock before expiry.",
    "HIGHER_COST": "Feasible, but the chosen donor gives a better plan overall.",
}


def alternatives_out(db: Session, p: TransferProposal, user: User) -> list[dict[str, Any]]:
    rows = list(db.scalars(select(ProposalAlternative).where(ProposalAlternative.proposal_id == p.id)
                           .order_by(ProposalAlternative.distance_km, ProposalAlternative.id)))
    if not rows:
        return []
    facs, _ = load_refs(db)
    scope = facility_scope(user)
    out = []
    for a in rows:
        full = scope is None or scope == a.facility_id
        out.append({
            "facility": facility_ref_geo(facs.get(a.facility_id)), "available_units": a.available_units,
            "distance_km": a.distance_km, "reason_key": a.reason_key,
            "reason": a.reason if full else GENERIC_REASON.get(a.reason_key, "Not chosen."),
            "details": dict(a.details or {}) if full else {}, "batch_id": a.batch_id if full else None,
            "run_id": a.run_id,
        })
    return out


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


@router.get("/solver-stats")
def solver_stats(_user: User = Depends(require_roles("ADMIN", "OFFICER", "AUDITOR", "WAREHOUSE")),
                 db: Session = Depends(get_db)) -> dict:
    """Latest run's optimiser transparency: per medicine model size, time, status, objective terms and the
    greedy objective on the same instance; totals with the CP-SAT vs greedy improvement (%)."""
    st = get_sim_state(db)
    run = db.get(EngineRun, st.latest_run_id) if st.latest_run_id else None
    step = next((x for x in (run.steps or []) if x.get("name") == "optimise"), None) if run is not None else None
    summary = (step or {}).get("summary") or {}
    stats = summary.get("solver_stats") or {}
    _, meds = load_refs(db)
    rows = []
    for m in stats.get("medicines", []):
        row = dict(m)
        row["medicine"] = medicine_ref(meds.get(int(m.get("medicine_id", 0)))) or {"id": m.get("medicine_id"),
                                                                                   "name": m.get("medicine")}
        rows.append(row)
    rows.sort(key=lambda r: (-(r.get("improvement_pct") or 0.0), r["medicine"]["id"]))
    params = load_params(db)
    return {
        "run_id": run.id if run is not None else None,
        "sim_date": run.sim_date.isoformat() if run is not None else st.current_sim_date.isoformat(),
        "step_status": (step or {}).get("status"), "step_ms": (step or {}).get("ms"),
        "medicines": rows, "totals": stats.get("totals"),
        "greedy_baseline": summary.get("greedy_baseline"), "alternatives": summary.get("alternatives"),
        "objective": {"alpha_shortfall_x_ved": params.opt_alpha, "beta_waste": params.opt_beta,
                      "gamma_trip_cost": params.opt_gamma, "delta_trips": params.opt_delta,
                      "time_limit_s": params.opt_time_limit_s, "ved_weight": dict(VED_WEIGHT)},
    }


@router.get("/{proposal_id}")
def get_proposal(proposal_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict:
    p = get_visible(db, proposal_id, user)
    out = svc.one_out(db, p, user)
    out["alternatives"] = alternatives_out(db, p, user)
    return out


@router.get("/{proposal_id}/alternatives")
def get_alternatives(proposal_id: int, user: User = Depends(get_current_user),
                     db: Session = Depends(get_db)) -> list[dict]:
    """Other donors considered for this proposal (nearest to the receiver first) and the binding reason."""
    return alternatives_out(db, get_visible(db, proposal_id, user), user)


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
