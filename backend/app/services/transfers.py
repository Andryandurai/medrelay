"""Transfer workflow: state machine, live constraint re-checks, ledger and audit.

One `transfer_proposals` row is both the proposal and the transfer it becomes (DECISIONS D4):

    PROPOSED -> APPROVED | REJECTED | CANCELLED | EXPIRED_PROPOSAL | SUPERSEDED
    APPROVED -> DISPATCHED | CANCELLED
    DISPATCHED -> IN_TRANSIT (automatic right after dispatch)
    IN_TRANSIT -> RECEIVED -> CLOSED (automatic after the ledger update)

Every transition is written to audit_log. Functions flush but never commit: the caller (router,
time machine) owns the transaction. `user=None` means the simulated system actor (time machine).
Errors derive from ServiceError; routers map `status_code` to the HTTP response.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, cast

from sqlalchemy import CursorResult, select, update
from sqlalchemy.orm import Session

from app.core.errors import BadRequestError, ConflictError, DomainError, ForbiddenError, NotFoundError
from app.core.formatting import iso
from app.core.rbac import facility_scope, has_permission
from app.db.models import (
    Batch,
    ExpiryRisk,
    Facility,
    IncomingShipment,
    Medicine,
    StockLedger,
    StockoutRisk,
    TransferProposal,
    User,
)
from app.engines.common import get_sim_date
from app.engines.params import EngineParams, load_params
from app.engines.redistribute import (
    HARD_CHECKS,
    DonorInfo,
    ReceiverInfo,
    SeriesStats,
    all_passed,
    build_checks,
    facility_lead_days,
    get_route,
    load_batches,
    load_committed_out,
    load_incoming,
    load_series_stats,
    med_info,
    proposal_score,
    receiver_need,
    safety_stock,
    transit_days,
)
from app.engines.refs import facility_ref_geo, load_refs, medicine_ref
from app.services.audit import write_audit

ENTITY = "transfer_proposal"
TRANSITIONS: dict[str, frozenset[str]] = {
    "PROPOSED": frozenset({"APPROVED", "REJECTED", "CANCELLED", "EXPIRED_PROPOSAL", "SUPERSEDED"}),
    "APPROVED": frozenset({"DISPATCHED", "CANCELLED"}),
    "DISPATCHED": frozenset({"IN_TRANSIT"}),
    "IN_TRANSIT": frozenset({"RECEIVED"}),
    "RECEIVED": frozenset({"CLOSED"}),
}
LIFECYCLE_AFTER_PROPOSAL = ("APPROVED", "DISPATCHED", "IN_TRANSIT", "RECEIVED", "CLOSED")


# ---------------------------------------------------------------- errors


class ServiceError(DomainError):
    """Base error of the transfer workflow; status_code is the HTTP status the routers return."""

    status_code = 409


class NotFound(ServiceError, NotFoundError):
    """Unknown proposal, facility or medicine (404)."""

    status_code = 404


class Forbidden(ServiceError, ForbiddenError):
    """The caller may not act on this transfer (403)."""

    status_code = 403


class BadRequest(ServiceError, BadRequestError):
    """Invalid input, such as a quantity out of range (422)."""

    status_code = 422


class InvalidTransition(ServiceError, ConflictError):
    """The action is not allowed in the proposal's current status (409)."""

    status_code = 409


class ConstraintFailed(ServiceError, ConflictError):
    """A live constraint check failed (409); `checks` lists every check with its result."""

    status_code = 409

    def __init__(self, message: str, checks: list[dict[str, Any]]):
        super().__init__(message)
        self.checks = checks


# ---------------------------------------------------------------- helpers


def _get(session: Session, proposal_id: int) -> TransferProposal:
    """Load a proposal and claim its row for this transaction before any status check.

    SQLite starts the write transaction only at the first write, so two concurrent requests could both read
    APPROVED and both dispatch. The no-op UPDATE takes the write lock now: the second request waits, then
    matches no row (the status has changed) and gets 409.
    """
    p = session.get(TransferProposal, int(proposal_id))
    if p is None:
        raise NotFound(f"Proposal {proposal_id} not found")
    claimed = cast(
        CursorResult[Any],
        session.execute(
            update(TransferProposal)
            .where(TransferProposal.id == p.id, TransferProposal.status == p.status)
            .values(status=p.status)
            .execution_options(synchronize_session=False)
        ),
    ).rowcount
    if claimed != 1:
        raise InvalidTransition(f"Transfer {p.id} was changed by another request; reload and try again")
    return p


def _need_perm(user: User | None, perm: str) -> None:
    if user is not None and not has_permission(user, perm):
        raise Forbidden(f"Missing permission: {perm}")


def _snapshot(p: TransferProposal) -> dict[str, Any]:
    return {
        "status": p.status,
        "qty": p.qty,
        "from_facility_id": p.from_facility_id,
        "to_facility_id": p.to_facility_id,
        "medicine_id": p.medicine_id,
        "batch_id": p.batch_id,
    }


def _transition(
    session: Session,
    p: TransferProposal,
    new_status: str,
    user: User | None,
    action: str,
    reason: str | None = None,
    extra_after: dict[str, Any] | None = None,
) -> None:
    old = p.status
    if new_status not in TRANSITIONS.get(old, frozenset()):
        raise InvalidTransition(f"Transfer {p.id} is {old}; it cannot move to {new_status}")
    before = _snapshot(p)
    p.status = new_status
    after = {**_snapshot(p), **(extra_after or {})}
    write_audit(
        session,
        user_id=user.id if user is not None else None,
        action=action,
        entity=ENTITY,
        entity_id=p.id,
        before=before,
        after=after,
        reason=reason,
    )


def _require(p: TransferProposal, target: str) -> None:
    if target not in TRANSITIONS.get(p.status, frozenset()):
        raise InvalidTransition(f"Transfer {p.id} is {p.status}; it cannot move to {target}")


def requires_admin(p: TransferProposal, params: EngineParams) -> bool:
    return float(p.value_inr or 0.0) > float(params.officer_approval_threshold_inr)


def _failed_text(checks: Iterable[dict[str, Any]]) -> str:
    return "; ".join(f"{c['label']}: {c['detail']}" for c in checks if not c.get("passed"))


# ---------------------------------------------------------------- live constraint check


@dataclass
class CheckInputs:
    """Everything the live constraint check reads for one donor -> receiver transfer."""

    params: EngineParams
    sim_date: date
    receiver: ReceiverInfo
    donor: DonorInfo
    route: Any
    batch_qty: int | None
    days_to_expiry: int | None
    available: int
    at_risk: int


def _check_inputs(
    session: Session, p: TransferProposal, params: EngineParams | None = None, sim_date: date | None = None
) -> CheckInputs:
    from app.engines.pipeline import latest_run_id

    params = params or load_params(session)
    sim_date = sim_date or get_sim_date(session)
    med = session.get(Medicine, p.medicine_id)
    donor_f = session.get(Facility, p.from_facility_id)
    recv_f = session.get(Facility, p.to_facility_id)
    if med is None or donor_f is None or recv_f is None:
        raise NotFound("Medicine or facility not found")
    horizon = int(params.redistribution_horizon_days)
    run_id = latest_run_id(session)
    stats = load_series_stats(
        session,
        run_id,
        sim_date,
        horizon,
        facility_ids=[p.from_facility_id, p.to_facility_id],
        medicine_id=p.medicine_id,
    )
    st_d = stats.get((p.from_facility_id, p.medicine_id)) or SeriesStats()
    st_r = stats.get((p.to_facility_id, p.medicine_id)) or SeriesStats()
    donor_batches = load_batches(session, sim_date, medicine_id=p.medicine_id, facility_id=p.from_facility_id)
    recv_batches = load_batches(session, sim_date, medicine_id=p.medicine_id, facility_id=p.to_facility_id)
    committed_fm, committed_b = load_committed_out(session, medicine_id=p.medicine_id, exclude_id=p.id)
    incoming = load_incoming(
        session,
        sim_date + timedelta(days=horizon),
        medicine_id=p.medicine_id,
        facility_id=p.to_facility_id,
        exclude_transfer_id=p.id,
    )
    ss_d = safety_stock(params, st_d.sd_daily, facility_lead_days(donor_f, p.medicine_id, params, session))
    ss_r = safety_stock(params, st_r.sd_daily, facility_lead_days(recv_f, p.medicine_id, params, session))
    on_hand_r = sum(b.qty_on_hand for b in recv_batches)
    need = receiver_need(st_r.p90_h, ss_r, on_hand_r, incoming.get((p.to_facility_id, p.medicine_id), 0))
    donor = DonorInfo(
        p.from_facility_id,
        sum(b.qty_on_hand for b in donor_batches),
        ss_d,
        committed_fm.get((p.from_facility_id, p.medicine_id), 0),
    )
    receiver = ReceiverInfo(
        p.to_facility_id, need, st_r.p50_daily, bool(recv_f.has_cold_chain), bool(recv_f.fridge_online), st_r.level
    )
    route = get_route(session, p.from_facility_id, p.to_facility_id, params)

    batch = session.get(Batch, p.batch_id) if p.batch_id else None
    batch_qty: int | None = None
    dte: int | None = None
    if batch is not None and batch.facility_id == p.from_facility_id:
        batch_qty = max(0, int(batch.qty_on_hand) - int(committed_b.get(batch.id, 0)))
        dte = (batch.expiry_date - sim_date).days
    elif donor_batches:
        dte = (donor_batches[0].expiry_date - sim_date).days  # FEFO: the first batch that would leave

    available = None
    for c in p.constraint_checks or []:
        if c.get("key") == "min_quantity":
            available = (c.get("values") or {}).get("available")
    if available is None:
        available = donor.capacity if batch_qty is None else min(donor.capacity, batch_qty)

    at_risk = 0
    if batch is not None and run_id is not None:
        er = session.scalars(
            select(ExpiryRisk).where(ExpiryRisk.run_id == run_id, ExpiryRisk.batch_id == batch.id)
        ).first()
        at_risk = int(er.units_at_risk) if er is not None else 0
    return CheckInputs(params, sim_date, receiver, donor, route, batch_qty, dte, int(available), at_risk)


def check(session: Session, proposal: TransferProposal, qty: int | None = None) -> list[dict[str, Any]]:
    """Constraint checklist re-validated against CURRENT stock (does not save anything)."""
    ci = _check_inputs(session, proposal)
    med = session.get(Medicine, proposal.medicine_id)
    if med is None:  # FK: a proposal always references a medicine
        raise NotFound(f"Medicine {proposal.medicine_id} not found")
    return build_checks(
        med=med_info(med, ci.params),
        qty=int(proposal.qty if qty is None else qty),
        donor=ci.donor,
        batch_qty=ci.batch_qty,
        days_to_expiry=ci.days_to_expiry,
        receiver=ci.receiver,
        route=ci.route,
        params=ci.params,
        available=ci.available,
    )


# ---------------------------------------------------------------- transitions


def approve(session: Session, proposal_id: int, user: User | None) -> TransferProposal:
    p = _get(session, proposal_id)
    params = load_params(session)
    _need_perm(user, "proposal:approve")
    if user is not None and requires_admin(p, params) and not has_permission(user, "proposal:approve_any"):
        raise Forbidden(
            f"Value INR {p.value_inr:,.2f} is above the officer approval threshold "
            f"(INR {params.officer_approval_threshold_inr:,.0f}); the District Drug Officer must approve"
        )
    _require(p, "APPROVED")
    checks = check(session, p)
    if not all_passed(checks):
        raise ConstraintFailed(f"Constraint check failed now: {_failed_text(checks)}", checks)
    sim_date = get_sim_date(session)
    p.constraint_checks = checks
    p.approved_by = user.id if user is not None else None
    p.approved_sim_date = sim_date
    p.eta_sim_date = sim_date + timedelta(days=transit_days(p.travel_minutes))
    _transition(
        session,
        p,
        "APPROVED",
        user,
        "proposal.approve",
        extra_after={"eta_sim_date": p.eta_sim_date.isoformat(), "value_inr": p.value_inr},
    )
    batch = session.get(Batch, p.batch_id) if p.batch_id else None
    session.add(
        IncomingShipment(
            facility_id=p.to_facility_id,
            medicine_id=p.medicine_id,
            qty=p.qty,
            expected_date=p.eta_sim_date,
            source="TRANSFER",
            ref_id=p.id,
            status="PENDING",
            lot_no=batch.lot_no if batch is not None else None,
            expiry_date=batch.expiry_date if batch is not None else None,
            supplier_id=batch.supplier_id if batch is not None else None,
        )
    )
    session.flush()
    return p


def reject(session: Session, proposal_id: int, user: User | None, reason: str) -> TransferProposal:
    if not reason or not reason.strip():
        raise BadRequest("A reason is required to reject a proposal")
    p = _get(session, proposal_id)
    _need_perm(user, "proposal:reject")
    _transition(session, p, "REJECTED", user, "proposal.reject", reason=reason.strip())
    p.reason = reason.strip()
    session.flush()
    return p


def cancel(session: Session, proposal_id: int, user: User | None, reason: str) -> TransferProposal:
    """PROPOSED/APPROVED -> CANCELLED (approvers, or the user who created a request)."""
    if not reason or not reason.strip():
        raise BadRequest("A reason is required to cancel")
    p = _get(session, proposal_id)
    if user is not None and not (has_permission(user, "proposal:reject") or p.created_by == user.id):
        raise Forbidden("Only approvers or the requester can cancel")
    _transition(session, p, "CANCELLED", user, "proposal.cancel", reason=reason.strip())
    p.reason = reason.strip()
    for s in session.scalars(
        select(IncomingShipment).where(
            IncomingShipment.source == "TRANSFER", IncomingShipment.ref_id == p.id, IncomingShipment.status == "PENDING"
        )
    ):
        s.status = "CANCELLED"
    session.flush()
    return p


def edit_qty(session: Session, proposal_id: int, user: User | None, qty: int) -> TransferProposal:
    p = _get(session, proposal_id)
    _need_perm(user, "proposal:edit")
    if p.status != "PROPOSED":
        raise InvalidTransition(f"Transfer {p.id} is {p.status}; only PROPOSED proposals can be edited")
    qty = int(qty)
    if qty < 1:
        raise BadRequest("Quantity must be at least 1")
    ci = _check_inputs(session, p)
    med = session.get(Medicine, p.medicine_id)
    if med is None:  # FK: a proposal always references a medicine
        raise NotFound(f"Medicine {p.medicine_id} not found")
    mi = med_info(med, ci.params)
    checks = build_checks(
        med=mi,
        qty=qty,
        donor=ci.donor,
        batch_qty=ci.batch_qty,
        days_to_expiry=ci.days_to_expiry,
        receiver=ci.receiver,
        route=ci.route,
        params=ci.params,
        available=ci.available,
    )
    if not all_passed(checks):
        raise ConstraintFailed(f"Constraint check failed for {qty} units: {_failed_text(checks)}", checks)
    old = p.qty
    covered = min(qty, ci.receiver.need)
    waste_units = min(qty, ci.at_risk)
    p.qty = qty
    p.value_inr = round(qty * mi.unit_cost_inr, 2)
    p.shortfall_covered_units = int(covered)
    p.waste_avoided_inr = round(waste_units * mi.unit_cost_inr, 2)
    p.score = proposal_score(mi, covered, waste_units, ci.route.cost_per_trip_inr if ci.route else 0.0, ci.params)
    p.constraint_checks = checks
    write_audit(
        session,
        user_id=user.id if user is not None else None,
        action="proposal.edit",
        entity=ENTITY,
        entity_id=p.id,
        before={"status": p.status, "qty": old},
        after={"status": p.status, "qty": qty},
    )
    session.flush()
    return p


def _pick_batch(
    session: Session, medicine_id: int, from_id: int, qty: int, sim_date: date, transit: int, min_shelf: int
) -> Batch | None:
    """For a user request: earliest-expiring donor batch that still has enough shelf life on arrival
    and covers the quantity (else the largest such batch)."""
    ok = [
        b
        for b in load_batches(session, sim_date, medicine_id=medicine_id, facility_id=from_id)
        if (b.expiry_date - sim_date).days - transit >= min_shelf
    ]
    covering = [b for b in ok if b.qty_on_hand >= qty]
    if covering:
        return covering[0]
    return max(ok, key=lambda b: (b.qty_on_hand, -b.id)) if ok else None


def create_request(
    session: Session, user: User | None, medicine_id: int, from_facility_id: int, to_facility_id: int, qty: int
) -> TransferProposal:
    """A user-initiated transfer request (source USER). Checks are computed and stored; approval
    re-checks them."""
    from app.engines.pipeline import latest_run_id

    _need_perm(user, "proposal:create")
    if user is not None and facility_scope(user) is not None and int(to_facility_id) != user.facility_id:
        raise Forbidden("Pharmacists can request transfers only to their own facility")
    qty = int(qty)
    if qty < 1:
        raise BadRequest("Quantity must be at least 1")
    if int(from_facility_id) == int(to_facility_id):
        raise BadRequest("Donor and receiver must be different facilities")
    med = session.get(Medicine, int(medicine_id))
    src = session.get(Facility, int(from_facility_id))
    dst = session.get(Facility, int(to_facility_id))
    if med is None or src is None or dst is None:
        raise NotFound("Medicine or facility not found")
    if "WAREHOUSE" in (src.type, dst.type):
        raise BadRequest(
            "The district warehouse replenishes facilities on its own schedule; transfers are between facilities"
        )
    params = load_params(session)
    sim_date = get_sim_date(session)
    mi = med_info(med, params)
    route = get_route(session, src.id, dst.id, params)
    transit = route.transit_days if route is not None else 1
    batch = _pick_batch(session, med.id, src.id, qty, sim_date, transit, mi.min_remaining_shelf_days)
    p = TransferProposal(
        run_id=latest_run_id(session),
        medicine_id=med.id,
        batch_id=batch.id if batch is not None else None,
        from_facility_id=src.id,
        to_facility_id=dst.id,
        qty=qty,
        status="PROPOSED",
        value_inr=round(qty * mi.unit_cost_inr, 2),
        distance_km=round(route.distance_km, 1) if route is not None else 0.0,
        travel_minutes=round(route.travel_minutes, 1) if route is not None else 0.0,
        constraint_checks=[],
        solver="USER",
        source="USER",
        created_by=user.id if user is not None else None,
        created_sim_date=sim_date,
    )
    session.add(p)
    session.flush()
    ci = _check_inputs(session, p, params, sim_date)
    checks = build_checks(
        med=mi,
        qty=qty,
        donor=ci.donor,
        batch_qty=ci.batch_qty,
        days_to_expiry=ci.days_to_expiry,
        receiver=ci.receiver,
        route=ci.route,
        params=params,
        available=ci.available,
    )
    covered = min(qty, ci.receiver.need)
    waste_units = min(qty, ci.at_risk)
    p.constraint_checks = checks
    p.shortfall_covered_units = int(covered)
    p.waste_avoided_inr = round(waste_units * mi.unit_cost_inr, 2)
    p.score = proposal_score(mi, covered, waste_units, route.cost_per_trip_inr if route else 0.0, params)
    write_audit(
        session,
        user_id=user.id if user is not None else None,
        action="proposal.create",
        entity=ENTITY,
        entity_id=p.id,
        before=None,
        after={**_snapshot(p), "all_passed": all_passed(checks)},
    )
    session.flush()
    return p


def _picks(session: Session, p: TransferProposal, sim_date: date) -> list[tuple[Batch, int]]:
    """Batches to take stock from: the proposal batch first, then FEFO batches of the donor."""
    usable = load_batches(session, sim_date, medicine_id=p.medicine_id, facility_id=p.from_facility_id)
    ordered = sorted(usable, key=lambda b: (0 if b.id == p.batch_id else 1, b.expiry_date, b.id))
    out: list[tuple[Batch, int]] = []
    left = int(p.qty)
    for b in ordered:
        if left <= 0:
            break
        take = min(left, int(b.qty_on_hand))
        if take > 0:
            out.append((b, take))
            left -= take
    if left > 0:
        raise ConstraintFailed(f"Donor has only {p.qty - left} usable units; {p.qty} are needed", [])
    return out


def dispatch(session: Session, proposal_id: int, user: User | None, sim_date: date | None = None) -> TransferProposal:
    p = _get(session, proposal_id)
    _need_perm(user, "transfer:dispatch")
    if user is not None and user.role != "ADMIN" and user.facility_id != p.from_facility_id:
        raise Forbidden("Only a user of the donor facility (or an admin) can dispatch this transfer")
    _require(p, "DISPATCHED")
    sim_date = sim_date or get_sim_date(session)
    checks = check(session, p)
    hard_failed = [c for c in checks if c["key"] in HARD_CHECKS and not c["passed"]]
    if hard_failed:
        raise ConstraintFailed(f"Cannot dispatch now: {_failed_text(hard_failed)}", checks)
    uid = user.id if user is not None else None
    for b, take in _picks(session, p, sim_date):
        b.qty_on_hand = int(b.qty_on_hand) - take
        session.add(
            StockLedger(
                sim_date=sim_date,
                facility_id=p.from_facility_id,
                medicine_id=p.medicine_id,
                batch_id=b.id,
                txn_type="TRANSFER_OUT",
                qty=-take,
                ref_type="TRANSFER",
                ref_id=p.id,
                user_id=uid,
                note=f"Transfer #{p.id} to facility {p.to_facility_id}",
            )
        )
    p.dispatched_sim_date = sim_date
    p.eta_sim_date = sim_date + timedelta(days=transit_days(p.travel_minutes))
    for s in session.scalars(
        select(IncomingShipment).where(
            IncomingShipment.source == "TRANSFER", IncomingShipment.ref_id == p.id, IncomingShipment.status == "PENDING"
        )
    ):
        s.expected_date = p.eta_sim_date
    _transition(
        session,
        p,
        "DISPATCHED",
        user,
        "transfer.dispatch",
        extra_after={"dispatched_sim_date": sim_date.isoformat(), "checks_all_passed": all_passed(checks)},
    )
    _transition(
        session,
        p,
        "IN_TRANSIT",
        user,
        "transfer.in_transit",
        reason="automatic: vehicle departed",
        extra_after={"eta_sim_date": p.eta_sim_date.isoformat()},
    )
    session.flush()
    return p


def receive(
    session: Session, proposal_id: int, user: User | None, received_qty: int | None = None, sim_date: date | None = None
) -> TransferProposal:
    p = _get(session, proposal_id)
    _need_perm(user, "transfer:receive")
    if user is not None and user.role != "ADMIN" and user.facility_id != p.to_facility_id:
        raise Forbidden("Only a user of the receiving facility (or an admin) can confirm receipt")
    if p.status == "DISPATCHED":  # should not persist, but be forgiving
        _transition(session, p, "IN_TRANSIT", user, "transfer.in_transit", reason="automatic")
    _require(p, "RECEIVED")
    sim_date = sim_date or get_sim_date(session)
    outs = list(
        session.scalars(
            select(StockLedger).where(
                StockLedger.ref_type == "TRANSFER", StockLedger.ref_id == p.id, StockLedger.txn_type == "TRANSFER_OUT"
            )
        )
    )
    src_batches = {
        b.id: b
        for b in session.scalars(
            select(Batch).where(Batch.id.in_([o.batch_id for o in outs if o.batch_id is not None]))
        )
    }
    outs.sort(key=lambda o: (src_batches[o.batch_id].expiry_date if o.batch_id in src_batches else date.max, o.id))
    dispatched = -sum(int(o.qty) for o in outs)
    rq = dispatched if received_qty is None else int(received_qty)
    if rq < 0 or rq > dispatched:
        raise BadRequest(f"Received quantity must be between 0 and the dispatched {dispatched} units")
    uid = user.id if user is not None else None
    left = rq
    for o in outs:
        if left <= 0:
            break
        src = src_batches.get(o.batch_id) if o.batch_id is not None else None
        if src is None:
            continue
        q = min(left, -int(o.qty))
        left -= q
        tgt = session.scalars(
            select(Batch).where(
                Batch.facility_id == p.to_facility_id,
                Batch.medicine_id == p.medicine_id,
                Batch.lot_no == src.lot_no,
                Batch.expiry_date == src.expiry_date,
            )
        ).first()
        if tgt is None:
            tgt = Batch(
                medicine_id=p.medicine_id,
                facility_id=p.to_facility_id,
                lot_no=src.lot_no,
                expiry_date=src.expiry_date,
                qty_on_hand=0,
                received_on=sim_date,
                supplier_id=src.supplier_id,
            )
            session.add(tgt)
            session.flush()
        tgt.qty_on_hand = int(tgt.qty_on_hand) + q
        session.add(
            StockLedger(
                sim_date=sim_date,
                facility_id=p.to_facility_id,
                medicine_id=p.medicine_id,
                batch_id=tgt.id,
                txn_type="TRANSFER_IN",
                qty=q,
                ref_type="TRANSFER",
                ref_id=p.id,
                user_id=uid,
                note=f"Transfer #{p.id} from facility {p.from_facility_id}",
            )
        )
    for s in session.scalars(
        select(IncomingShipment).where(
            IncomingShipment.source == "TRANSFER", IncomingShipment.ref_id == p.id, IncomingShipment.status == "PENDING"
        )
    ):
        s.status = "RECEIVED"
    p.received_qty = rq
    p.received_sim_date = sim_date
    p.mismatch = rq != dispatched
    reason = f"mismatch: received {rq} of {dispatched} units" if p.mismatch else None
    _transition(
        session,
        p,
        "RECEIVED",
        user,
        "transfer.receive",
        reason=reason,
        extra_after={"received_qty": rq, "dispatched_qty": dispatched, "mismatch": p.mismatch},
    )
    _transition(session, p, "CLOSED", user, "transfer.close", reason="automatic: ledger updated")
    session.flush()
    return p


def auto_progress(session: Session, sim_date: date) -> list[dict[str, str]]:
    """Called by the time machine for each simulated day (caller commits).

    Auto-receives IN_TRANSIT transfers whose ETA has come (as the simulated receiver) and expires
    PROPOSED proposals older than params.proposal_expiry_hours.
    """
    params = load_params(session)
    events: list[dict[str, str]] = []
    facs = {f.id: f for f in session.scalars(select(Facility))}
    meds = {m.id: m for m in session.scalars(select(Medicine))}

    def names(p: TransferProposal) -> tuple[str, str, str]:
        m = meds.get(p.medicine_id)
        return (
            f"{m.generic_name} {m.strength}" if m else f"medicine {p.medicine_id}",
            facs[p.from_facility_id].name if p.from_facility_id in facs else "?",
            facs[p.to_facility_id].name if p.to_facility_id in facs else "?",
        )

    due = list(
        session.scalars(
            select(TransferProposal)
            .where(
                TransferProposal.status.in_(("DISPATCHED", "IN_TRANSIT")),
                TransferProposal.eta_sim_date.is_not(None),
                TransferProposal.eta_sim_date <= sim_date,
            )
            .order_by(TransferProposal.id)
        )
    )
    for p in due:
        receive(session, p.id, None, None, sim_date=sim_date)
        med, src, dst = names(p)
        events.append(
            {
                "date": sim_date.isoformat(),
                "type": "TRANSFER_RECEIVED",
                "message": f"Transfer #{p.id}: {p.received_qty} unit{'' if p.received_qty == 1 else 's'} of {med} "
                f"received at {dst} from {src}",
            }
        )
    max_days = params.proposal_expiry_hours / 24.0
    pending = list(
        session.scalars(
            select(TransferProposal).where(TransferProposal.status == "PROPOSED").order_by(TransferProposal.id)
        )
    )
    for p in pending:
        if (sim_date - p.created_sim_date).days + 1e-9 >= max_days:
            _transition(
                session,
                p,
                "EXPIRED_PROPOSAL",
                None,
                "proposal.expire",
                reason=f"not acted on within {params.proposal_expiry_hours} simulated hours",
            )
            med, src, dst = names(p)
            events.append(
                {
                    "date": sim_date.isoformat(),
                    "type": "PROPOSAL_EXPIRED",
                    "message": f"Proposal #{p.id} ({p.qty} units of {med}, {src} -> {dst}) expired unapproved",
                }
            )
    session.flush()
    return events


# ---------------------------------------------------------------- serialisation (used by routers)


def allowed_actions(user: User | None, p: TransferProposal, params: EngineParams) -> list[str]:
    if user is None:
        return []
    acts: list[str] = []
    if p.status == "PROPOSED":
        if has_permission(user, "proposal:approve") and (
            not requires_admin(p, params) or has_permission(user, "proposal:approve_any")
        ):
            acts.append("approve")
        if has_permission(user, "proposal:reject"):
            acts.append("reject")
        if has_permission(user, "proposal:edit"):
            acts.append("edit")
    elif p.status == "APPROVED":
        if has_permission(user, "transfer:dispatch") and (
            user.role == "ADMIN" or user.facility_id == p.from_facility_id
        ):
            acts.append("dispatch")
    elif p.status in ("DISPATCHED", "IN_TRANSIT"):
        if has_permission(user, "transfer:receive") and (user.role == "ADMIN" or user.facility_id == p.to_facility_id):
            acts.append("receive")
    return acts


def visible_to(user: User, p: TransferProposal) -> bool:
    scope = facility_scope(user)
    return scope is None or scope in (p.from_facility_id, p.to_facility_id)


@dataclass
class OutContext:
    """Lookups shared by the proposal serializer (facilities, medicines, users, risk levels, batches)."""

    facs: dict[int, Facility]
    meds: dict[int, Medicine]
    users: dict[int, str]
    levels: dict[tuple[int, int], str]
    batches: dict[int, Batch]
    params: EngineParams
    sim_date: date


def out_context(session: Session, proposals: list[TransferProposal]) -> OutContext:
    from app.engines.pipeline import latest_run_id

    facs, meds = load_refs(session)
    uids = {u for p in proposals for u in (p.created_by, p.approved_by) if u is not None}
    users = {u.id: u.name for u in session.scalars(select(User).where(User.id.in_(uids)))} if uids else {}
    run_id = latest_run_id(session)
    levels: dict[tuple[int, int], str] = {}
    if run_id is not None and proposals:
        mids = {p.medicine_id for p in proposals}
        for fid, mid, lvl in session.execute(
            select(StockoutRisk.facility_id, StockoutRisk.medicine_id, StockoutRisk.level).where(
                StockoutRisk.run_id == run_id, StockoutRisk.medicine_id.in_(mids)
            )
        ):
            levels[(fid, mid)] = lvl
    bids = {p.batch_id for p in proposals if p.batch_id is not None}
    batches = {b.id: b for b in session.scalars(select(Batch).where(Batch.id.in_(bids)))} if bids else {}
    return OutContext(facs, meds, users, levels, batches, load_params(session), get_sim_date(session))


def proposal_out(p: TransferProposal, user: User | None, ctx: OutContext) -> dict[str, Any]:
    med = ctx.meds.get(p.medicine_id)
    b = ctx.batches.get(p.batch_id) if p.batch_id is not None else None
    pack = max(1, int(med.pack_size)) if med is not None else 1
    checks = list(p.constraint_checks or [])
    return {
        "id": p.id,
        "run_id": p.run_id,
        "medicine": medicine_ref(med),
        "from_facility": facility_ref_geo(ctx.facs.get(p.from_facility_id)),
        "to_facility": facility_ref_geo(ctx.facs.get(p.to_facility_id)),
        "batch": (
            {
                "id": b.id,
                "lot_no": b.lot_no,
                "expiry_date": b.expiry_date.isoformat(),
                "days_to_expiry": (b.expiry_date - ctx.sim_date).days,
            }
            if b is not None
            else None
        ),
        "qty": p.qty,
        "packs": round(p.qty / pack, 1),
        "status": p.status,
        "score": p.score,
        "value_inr": p.value_inr,
        "waste_avoided_inr": p.waste_avoided_inr,
        "shortfall_covered_units": p.shortfall_covered_units,
        "distance_km": p.distance_km,
        "travel_minutes": p.travel_minutes,
        "constraint_checks": checks,
        "all_passed": all_passed(checks),
        "solver": p.solver,
        "source": p.source,
        "receiver_level": ctx.levels.get((p.to_facility_id, p.medicine_id)),
        "requires_admin": requires_admin(p, ctx.params),
        "created_by_name": ctx.users.get(p.created_by) if p.created_by is not None else None,
        "approved_by_name": ctx.users.get(p.approved_by) if p.approved_by is not None else None,
        "reason": p.reason,
        "created_sim_date": iso(p.created_sim_date),
        "approved_sim_date": iso(p.approved_sim_date),
        "dispatched_sim_date": iso(p.dispatched_sim_date),
        "eta_sim_date": iso(p.eta_sim_date),
        "received_sim_date": iso(p.received_sim_date),
        "received_qty": p.received_qty,
        "mismatch": bool(p.mismatch),
        "allowed_actions": allowed_actions(user, p, ctx.params),
    }


def proposals_out(session: Session, proposals: list[TransferProposal], user: User | None) -> list[dict[str, Any]]:
    ctx = out_context(session, proposals)
    return [proposal_out(p, user, ctx) for p in proposals]


def one_out(session: Session, p: TransferProposal, user: User | None) -> dict[str, Any]:
    return proposals_out(session, [p], user)[0]
