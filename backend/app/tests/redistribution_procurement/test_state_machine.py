"""Transfer workflow: valid transitions only, every step audited, ledger reconciles."""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select

from app.db.models import AuditLog, Batch, IncomingShipment, Route, SimState, TransferProposal
from app.engines import redistribute as rd
from app.services import transfers as svc
from app.tests.redistribution_procurement import scenario


@pytest.fixture
def sc(db_session):  # type: ignore[no-untyped-def]
    s = scenario.build(db_session)
    rd.run_step(s.ctx(db_session))
    db_session.commit()
    return s


def _find(session, sc, med, src, dst) -> TransferProposal:  # type: ignore[no-untyped-def]
    return session.scalars(select(TransferProposal).where(
        TransferProposal.medicine_id == sc.med[med].id, TransferProposal.from_facility_id == sc.fac[src].id,
        TransferProposal.to_facility_id == sc.fac[dst].id, TransferProposal.status == "PROPOSED")).first()


def _audits(session, pid: int) -> list[AuditLog]:  # type: ignore[no-untyped-def]
    return list(session.scalars(select(AuditLog).where(AuditLog.entity == svc.ENTITY,
                                                       AuditLog.entity_id == str(pid)).order_by(AuditLog.id)))


def test_full_lifecycle_audited_and_ledger_reconciles(db_session, sc) -> None:  # type: ignore[no-untyped-def]
    admin, ph_a, ph_b = sc.users["ADMIN"], sc.users["PHARMACIST_A"], sc.users["PHARMACIST_B"]
    p = _find(db_session, sc, "X", "B", "A")
    assert p is not None
    qty = p.qty
    bx = sc.batch[("B", "X")]
    b_before = bx.qty_on_hand

    # invalid transitions from PROPOSED
    with pytest.raises(svc.InvalidTransition):
        svc.dispatch(db_session, p.id, admin)
    with pytest.raises(svc.InvalidTransition):
        svc.receive(db_session, p.id, admin)

    svc.approve(db_session, p.id, admin)
    assert p.status == "APPROVED" and p.approved_by == admin.id and p.eta_sim_date is not None
    ship = db_session.scalars(select(IncomingShipment).where(IncomingShipment.source == "TRANSFER",
                                                             IncomingShipment.ref_id == p.id)).one()
    assert ship.qty == qty and ship.status == "PENDING" and ship.facility_id == sc.fac["A"].id
    assert ship.expected_date == scenario.SIM + timedelta(days=1)
    with pytest.raises(svc.InvalidTransition):
        svc.approve(db_session, p.id, admin)
    with pytest.raises(svc.InvalidTransition):
        svc.reject(db_session, p.id, admin, "too late")

    # only the donor facility (or admin) dispatches
    with pytest.raises(svc.Forbidden):
        svc.dispatch(db_session, p.id, ph_a)
    svc.dispatch(db_session, p.id, ph_b)
    assert p.status == "IN_TRANSIT" and p.dispatched_sim_date == scenario.SIM
    db_session.refresh(bx)
    assert bx.qty_on_hand == b_before - qty
    assert scenario.ledger_reconciles(db_session) == []

    # only the receiving facility (or admin) confirms receipt
    with pytest.raises(svc.Forbidden):
        svc.receive(db_session, p.id, ph_b)
    svc.receive(db_session, p.id, ph_a)
    assert p.status == "CLOSED" and p.received_qty == qty and not p.mismatch
    tgt = db_session.scalars(select(Batch).where(Batch.facility_id == sc.fac["A"].id,
                                                 Batch.lot_no == bx.lot_no)).one()
    assert tgt.qty_on_hand == qty and tgt.expiry_date == bx.expiry_date
    assert ship.status == "RECEIVED"
    assert scenario.ledger_reconciles(db_session) == []
    with pytest.raises(svc.InvalidTransition):
        svc.dispatch(db_session, p.id, admin)

    actions = [a.action for a in _audits(db_session, p.id)]
    assert actions == ["proposal.approve", "transfer.dispatch", "transfer.in_transit", "transfer.receive",
                       "transfer.close"]
    statuses = [(a.before["status"], a.after["status"]) for a in _audits(db_session, p.id)]
    assert statuses == [("PROPOSED", "APPROVED"), ("APPROVED", "DISPATCHED"), ("DISPATCHED", "IN_TRANSIT"),
                        ("IN_TRANSIT", "RECEIVED"), ("RECEIVED", "CLOSED")]


def test_receive_mismatch_flagged(db_session, sc) -> None:  # type: ignore[no-untyped-def]
    admin = sc.users["ADMIN"]
    p = _find(db_session, sc, "Y", "A", "B")
    svc.approve(db_session, p.id, admin)
    svc.dispatch(db_session, p.id, admin)
    svc.receive(db_session, p.id, admin, received_qty=p.qty - 3)
    assert p.status == "CLOSED" and p.mismatch and p.received_qty == p.qty - 3
    assert scenario.ledger_reconciles(db_session) == []
    with pytest.raises(svc.BadRequest):
        p2 = _find(db_session, sc, "Z", "C", "B")
        svc.approve(db_session, p2.id, admin)
        svc.dispatch(db_session, p2.id, admin)
        svc.receive(db_session, p2.id, admin, received_qty=p2.qty + 1)


def test_reject_needs_reason_and_is_final(db_session, sc) -> None:  # type: ignore[no-untyped-def]
    officer = sc.users["OFFICER"]
    p = _find(db_session, sc, "Z", "C", "B")
    with pytest.raises(svc.BadRequest):
        svc.reject(db_session, p.id, officer, "  ")
    svc.reject(db_session, p.id, officer, "Receiver expects a warehouse delivery")
    assert p.status == "REJECTED" and p.reason
    with pytest.raises(svc.InvalidTransition):
        svc.approve(db_session, p.id, officer)
    a = _audits(db_session, p.id)[-1]
    assert a.action == "proposal.reject" and a.reason and a.user_id == officer.id


def test_approve_refused_when_recheck_fails_now(db_session, sc) -> None:  # type: ignore[no-untyped-def]
    admin = sc.users["ADMIN"]
    p = _find(db_session, sc, "Y", "A", "B")
    # the road closes after the proposal was made
    r = db_session.get(Route, {"from_facility_id": sc.fac["A"].id, "to_facility_id": sc.fac["B"].id})
    r.available = False
    db_session.flush()
    with pytest.raises(svc.ConstraintFailed) as ei:
        svc.approve(db_session, p.id, admin)
    assert ei.value.status_code == 409
    assert any(c["key"] == "distance" and not c["passed"] for c in ei.value.checks)
    assert p.status == "PROPOSED"
    r.available = True
    # the donor consumed stock since: giving p.qty would now breach its safety stock
    ay = sc.batch[("A", "Y")]
    ay.qty_on_hand = p.qty
    db_session.flush()
    checks = svc.check(db_session, p)
    assert not next(c for c in checks if c["key"] == "donor_safety_stock")["passed"]
    with pytest.raises(svc.ConstraintFailed):
        svc.approve(db_session, p.id, admin)
    with pytest.raises(svc.ConstraintFailed):
        svc.edit_qty(db_session, p.id, admin, p.qty)


def test_edit_qty_rechecks_and_audits(db_session, sc) -> None:  # type: ignore[no-untyped-def]
    officer = sc.users["OFFICER"]
    p = _find(db_session, sc, "Y", "A", "B")
    old = p.qty
    svc.edit_qty(db_session, p.id, officer, old - 10)
    assert p.qty == old - 10 and svc.all_passed(p.constraint_checks)
    assert p.value_inr == pytest.approx((old - 10) * sc.med["Y"].unit_cost_inr)
    with pytest.raises(svc.ConstraintFailed):
        svc.edit_qty(db_session, p.id, officer, 5000)  # floods the receiver, breaches the donor
    a = _audits(db_session, p.id)[-1]
    assert a.action == "proposal.edit" and a.before["qty"] == old and a.after["qty"] == old - 10


def test_approve_threshold_and_permissions(db_session, sc) -> None:  # type: ignore[no-untyped-def]
    officer, ph_a, auditor = sc.users["OFFICER"], sc.users["PHARMACIST_A"], sc.users["AUDITOR"]
    p = _find(db_session, sc, "X", "B", "A")
    with pytest.raises(svc.Forbidden):
        svc.approve(db_session, p.id, ph_a)
    with pytest.raises(svc.Forbidden):
        svc.edit_qty(db_session, p.id, auditor, 10)
    p.value_inr = 60000.0  # above the officer threshold (simulated)
    with pytest.raises(svc.Forbidden):
        svc.approve(db_session, p.id, officer)
    assert "approve" not in svc.allowed_actions(officer, p, svc.load_params(db_session))
    p.value_inr = 85.0
    svc.approve(db_session, p.id, officer)
    assert p.status == "APPROVED"


def test_user_request_and_scope(db_session, sc) -> None:  # type: ignore[no-untyped-def]
    ph_a = sc.users["PHARMACIST_A"]
    with pytest.raises(svc.Forbidden):
        svc.create_request(db_session, ph_a, sc.med["Z"].id, sc.fac["A"].id, sc.fac["B"].id, 5)
    with pytest.raises(svc.BadRequest):
        svc.create_request(db_session, ph_a, sc.med["Z"].id, sc.fac["W"].id, sc.fac["A"].id, 5)
    p = svc.create_request(db_session, ph_a, sc.med["Z"].id, sc.fac["C"].id, sc.fac["A"].id, 5)
    assert p.source == "USER" and p.solver == "USER" and p.status == "PROPOSED"
    assert p.batch_id == sc.batch[("C", "Z")].id and len(p.constraint_checks) == len(rd.CHECK_KEYS)
    assert p.created_by == ph_a.id


def test_auto_progress_receives_and_expires(db_session, sc) -> None:  # type: ignore[no-untyped-def]
    admin = sc.users["ADMIN"]
    p = _find(db_session, sc, "Y", "A", "B")
    svc.approve(db_session, p.id, admin)
    svc.dispatch(db_session, p.id, admin)
    db_session.commit()
    day1 = scenario.SIM + timedelta(days=1)
    st = db_session.get(SimState, 1)
    st.current_sim_date = day1
    events = svc.auto_progress(db_session, day1)
    assert p.status == "CLOSED" and p.received_sim_date == day1
    assert any(e["type"] == "TRANSFER_RECEIVED" for e in events)
    assert scenario.ledger_reconciles(db_session) == []
    still = list(db_session.scalars(select(TransferProposal).where(TransferProposal.status == "PROPOSED")))
    assert still  # 1 day < 48 hours
    day2 = scenario.SIM + timedelta(days=2)
    st.current_sim_date = day2
    events = svc.auto_progress(db_session, day2)
    assert all(q.status == "EXPIRED_PROPOSAL" for q in still)
    assert sum(e["type"] == "PROPOSAL_EXPIRED" for e in events) == len(still)
