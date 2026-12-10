"""Independent review: adversarial workflow, scope, ledger and contract tests for the Engines II slice."""

from __future__ import annotations

import io
from datetime import timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pypdf import PdfReader
from sqlalchemy import select

from app.core.security import hash_password
from app.db.models import AuditLog, Batch, IncomingShipment, SimState, StockLedger, TransferProposal, User
from app.engines import procurement as proc
from app.engines import redistribute as rd
from app.services import transfers as svc
from app.tests.conftest import login
from app.tests.redistribution_procurement import scenario

ADMIN, OFFICER, AUDITOR = "admin@medrelay.demo", "officer@medrelay.demo", "auditor@medrelay.demo"
PH_A, PH_B, PH_C = "pharmacist.a@medrelay.demo", "pharmacist.b@medrelay.demo", "pharmacist.c@medrelay.demo"


@pytest.fixture
def sc(db_session):  # type: ignore[no-untyped-def]
    s = scenario.build(db_session)
    # a fictional pharmacist at facility C (not one of the six demo accounts)
    u = User(email=PH_C, password_hash=hash_password("Demo@12345"), name="Test Pharmacist C", role="PHARMACIST",
             title="Pharmacist", facility_id=s.fac["C"].id, is_demo=True)
    db_session.add(u)
    s.users["PHARMACIST_C"] = u
    ctx = s.ctx(db_session)
    rd.run_step(ctx)
    proc.run_step(ctx)
    db_session.commit()
    return s


def _find(session, sc, med, src, dst) -> TransferProposal:  # type: ignore[no-untyped-def]
    return session.scalars(select(TransferProposal).where(
        TransferProposal.medicine_id == sc.med[med].id, TransferProposal.from_facility_id == sc.fac[src].id,
        TransferProposal.to_facility_id == sc.fac[dst].id, TransferProposal.status == "PROPOSED")).first()


def _set_sim_date(session, d) -> None:  # type: ignore[no-untyped-def]
    session.get(SimState, 1).current_sim_date = d
    session.flush()


def _adjust(session, batch: Batch, new_qty: int) -> None:  # type: ignore[no-untyped-def]
    """Change a batch's stock the way the ledger would (keeps the ledger invariant)."""
    session.add(StockLedger(sim_date=scenario.SIM, facility_id=batch.facility_id, medicine_id=batch.medicine_id,
                            batch_id=batch.id, txn_type="ADJUSTMENT", qty=new_qty - batch.qty_on_hand,
                            ref_type="SIM"))
    batch.qty_on_hand = new_qty
    session.flush()


# ---------------------------------------------------------------- hard rule: never send stock that expires before use


def test_dispatch_refused_when_stock_no_longer_usable_before_expiry(db_session, sc) -> None:  # type: ignore[no-untyped-def]
    admin = sc.users["ADMIN"]
    p = _find(db_session, sc, "X", "B", "A")
    svc.approve(db_session, p.id, admin)
    bx = sc.batch[("B", "X")]
    before = bx.qty_on_hand
    # nobody dispatches for a few simulated days; the near-expiry batch can no longer be used up in time
    _set_sim_date(db_session, scenario.SIM + timedelta(days=4))
    checks = {c["key"]: c for c in svc.check(db_session, p)}
    assert checks["shelf_life_on_arrival"]["passed"] is True
    assert checks["usable_before_expiry"]["passed"] is False
    with pytest.raises(svc.ConstraintFailed) as ei:
        svc.dispatch(db_session, p.id, admin)
    assert ei.value.status_code == 409
    assert p.status == "APPROVED" and bx.qty_on_hand == before
    assert db_session.scalars(select(StockLedger).where(StockLedger.ref_type == "TRANSFER")).first() is None


# ---------------------------------------------------------------- re-checks against current stock


def test_approve_accounts_for_other_approved_transfers(db_session, sc) -> None:  # type: ignore[no-untyped-def]
    admin = sc.users["ADMIN"]
    p1 = _find(db_session, sc, "Y", "A", "B")
    svc.approve(db_session, p1.id, admin)
    ay = sc.batch[("A", "Y")]
    # donor A now holds the committed units + 15; a second request of 12 would breach A's safety stock (~4.9)
    _adjust(db_session, ay, p1.qty + 15)
    req = svc.create_request(db_session, admin, sc.med["Y"].id, sc.fac["A"].id, sc.fac["C"].id, 12)
    assert not svc.all_passed(req.constraint_checks)
    with pytest.raises(svc.ConstraintFailed) as ei:
        svc.approve(db_session, req.id, admin)
    failed = [c["key"] for c in ei.value.checks if not c["passed"]]
    assert "donor_safety_stock" in failed
    assert req.status == "PROPOSED"


def test_approve_after_donor_stock_drop_returns_409_via_api(client, db_session, sc) -> None:  # type: ignore[no-untyped-def]
    p = _find(db_session, sc, "X", "B", "A")
    pid = p.id
    _adjust(db_session, sc.batch[("B", "X")], 8)
    db_session.commit()
    r = client.post(f"/api/v1/proposals/{pid}/approve", headers=login(client, OFFICER))
    assert r.status_code == 409, r.text
    assert "safety stock" in r.json()["detail"].lower()
    db_session.expire_all()
    assert db_session.get(TransferProposal, pid).status == "PROPOSED"
    assert db_session.scalars(select(IncomingShipment).where(IncomingShipment.ref_id == pid,
                                                             IncomingShipment.source == "TRANSFER")).first() is None


# ---------------------------------------------------------------- illegal transitions / double actions via the API


def test_double_and_out_of_order_actions_via_api(client, db_session, sc) -> None:  # type: ignore[no-untyped-def]
    pid = _find(db_session, sc, "Z", "C", "B").id
    h_admin, h_b, h_c = login(client, ADMIN), login(client, PH_B), login(client, PH_C)
    assert client.post(f"/api/v1/transfers/{pid}/dispatch", headers=h_admin).status_code == 409  # not approved
    assert client.post(f"/api/v1/transfers/{pid}/receive", json={}, headers=h_admin).status_code == 409
    assert client.post(f"/api/v1/proposals/{pid}/approve", headers=h_admin).status_code == 200
    assert client.post(f"/api/v1/proposals/{pid}/approve", headers=h_admin).status_code == 409
    assert client.patch(f"/api/v1/proposals/{pid}", json={"qty": 10}, headers=h_admin).status_code == 409
    assert client.post(f"/api/v1/proposals/{pid}/reject", json={"reason": "x"}, headers=h_admin).status_code == 409
    assert client.post(f"/api/v1/transfers/{pid}/receive", json={}, headers=h_b).status_code == 409  # not sent
    assert client.post(f"/api/v1/transfers/{pid}/dispatch", headers=login(client, AUDITOR)).status_code == 403
    assert client.post(f"/api/v1/transfers/{pid}/dispatch", headers=h_b).status_code == 403  # B receives
    assert client.post(f"/api/v1/transfers/{pid}/dispatch", headers=h_c).status_code == 200
    assert client.post(f"/api/v1/transfers/{pid}/dispatch", headers=h_c).status_code == 409
    assert client.post(f"/api/v1/transfers/{pid}/receive", json={"received_qty": 10_000},
                       headers=h_b).status_code == 422
    assert client.post(f"/api/v1/transfers/{pid}/receive", json={"received_qty": -1}, headers=h_b).status_code == 422
    r = client.post(f"/api/v1/transfers/{pid}/receive", headers=h_b)  # no body: everything arrived
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "CLOSED" and r.json()["mismatch"] is False
    assert client.post(f"/api/v1/transfers/{pid}/receive", json={}, headers=h_b).status_code == 409
    db_session.expire_all()
    assert scenario.ledger_reconciles(db_session) == []


def test_partial_receipt_ledger_and_audit(db_session, sc) -> None:  # type: ignore[no-untyped-def]
    admin = sc.users["ADMIN"]
    p = _find(db_session, sc, "Z", "C", "B")
    svc.approve(db_session, p.id, admin)
    svc.dispatch(db_session, p.id, admin)
    sent = p.qty
    svc.receive(db_session, p.id, sc.users["PHARMACIST_B"], received_qty=sent - 3)
    assert p.status == "CLOSED" and p.mismatch is True and p.received_qty == sent - 3
    assert scenario.ledger_reconciles(db_session) == []
    moves = list(db_session.scalars(select(StockLedger).where(StockLedger.ref_type == "TRANSFER",
                                                              StockLedger.ref_id == p.id)))
    assert -sum(m.qty for m in moves if m.txn_type == "TRANSFER_OUT") == sent
    assert sum(m.qty for m in moves if m.txn_type == "TRANSFER_IN") == sent - 3
    rec = db_session.scalars(select(AuditLog).where(AuditLog.action == "transfer.receive",
                                                    AuditLog.entity_id == str(p.id))).one()
    assert rec.reason and "mismatch" in rec.reason
    actions = [a.action for a in db_session.scalars(select(AuditLog).where(
        AuditLog.entity == svc.ENTITY, AuditLog.entity_id == str(p.id)).order_by(AuditLog.id))]
    assert actions == ["proposal.approve", "transfer.dispatch", "transfer.in_transit", "transfer.receive",
                       "transfer.close"]


def test_cancel_after_approval_releases_shipment(db_session, sc) -> None:  # type: ignore[no-untyped-def]
    admin = sc.users["ADMIN"]
    p = _find(db_session, sc, "Y", "A", "B")
    svc.approve(db_session, p.id, admin)
    with pytest.raises(svc.BadRequest):
        svc.cancel(db_session, p.id, admin, " ")
    svc.cancel(db_session, p.id, admin, "vehicle unavailable")
    ship = db_session.scalars(select(IncomingShipment).where(IncomingShipment.source == "TRANSFER",
                                                             IncomingShipment.ref_id == p.id)).one()
    assert p.status == "CANCELLED" and ship.status == "CANCELLED"
    with pytest.raises(svc.InvalidTransition):
        svc.dispatch(db_session, p.id, admin)


# ---------------------------------------------------------------- time machine hooks


def test_auto_progress_timing(db_session, sc) -> None:  # type: ignore[no-untyped-def]
    admin = sc.users["ADMIN"]
    p = _find(db_session, sc, "Y", "A", "B")
    svc.approve(db_session, p.id, admin)
    svc.dispatch(db_session, p.id, admin)
    req = svc.create_request(db_session, admin, sc.med["Z"].id, sc.fac["C"].id, sc.fac["A"].id, 10)
    assert p.eta_sim_date == scenario.SIM + timedelta(days=1)
    ev = svc.auto_progress(db_session, scenario.SIM)  # same day: nothing arrives, nothing expires
    assert ev == [] and p.status == "IN_TRANSIT" and req.status == "PROPOSED"
    ev = svc.auto_progress(db_session, scenario.SIM + timedelta(days=1))  # ETA: arrives; 24 h old: kept
    assert [e["type"] for e in ev] == ["TRANSFER_RECEIVED"]
    assert p.status == "CLOSED" and p.received_sim_date == scenario.SIM + timedelta(days=1)
    assert req.status == "PROPOSED"
    ev = svc.auto_progress(db_session, scenario.SIM + timedelta(days=2))  # 48 simulated hours
    assert req.status == "EXPIRED_PROPOSAL"
    assert {e["type"] for e in ev} == {"PROPOSAL_EXPIRED"}
    assert scenario.ledger_reconciles(db_session) == []
    a = db_session.scalars(select(AuditLog).where(AuditLog.action == "proposal.expire",
                                                  AuditLog.entity_id == str(req.id))).one()
    assert a.user_id is None and a.reason


# ---------------------------------------------------------------- allowed_actions / scope


def test_allowed_actions_by_role_and_state(client, db_session, sc) -> None:  # type: ignore[no-untyped-def]
    pid = _find(db_session, sc, "X", "B", "A").id

    def acts(email):  # type: ignore[no-untyped-def]
        r = client.get(f"/api/v1/proposals/{pid}", headers=login(client, email))
        return r.json()["allowed_actions"] if r.status_code == 200 else r.status_code

    assert set(acts(ADMIN)) == {"approve", "reject", "edit"}
    assert set(acts(OFFICER)) == {"approve", "reject", "edit"}
    assert acts(AUDITOR) == [] and acts(PH_A) == [] and acts(PH_B) == []
    assert acts(PH_C) == 404  # not involved: not visible
    assert client.post(f"/api/v1/proposals/{pid}/approve", headers=login(client, OFFICER)).status_code == 200
    assert acts(PH_B) == ["dispatch"] and acts(PH_A) == [] and acts(OFFICER) == []
    assert acts(ADMIN) == ["dispatch"]
    assert client.post(f"/api/v1/transfers/{pid}/dispatch", headers=login(client, PH_B)).status_code == 200
    assert acts(PH_A) == ["receive"] and acts(PH_B) == [] and acts(ADMIN) == ["receive"]
    assert client.post(f"/api/v1/transfers/{pid}/receive", json={}, headers=login(client, PH_A)).status_code == 200
    assert acts(ADMIN) == [] and acts(PH_A) == []


def test_pharmacist_scope_on_transfers_and_procurement(client, db_session, sc) -> None:  # type: ignore[no-untyped-def]
    h_c = login(client, PH_C)
    c_id = sc.fac["C"].id
    rows = client.get("/api/v1/transfers?status=PROPOSED", headers=h_c).json()
    assert rows and all(c_id in (r["from_facility"]["id"], r["to_facility"]["id"]) for r in rows)
    rows = client.get(f"/api/v1/proposals?facility_id={sc.fac['A'].id}", headers=h_c).json()
    assert all(c_id in (r["from_facility"]["id"], r["to_facility"]["id"]) for r in rows)
    other = _find(db_session, sc, "X", "B", "A").id
    assert client.get(f"/api/v1/transfers/{other}/note.pdf", headers=h_c).status_code == 404
    assert client.get(f"/api/v1/proposals/{other}/check", headers=h_c).status_code == 404
    sug = client.get(f"/api/v1/procurement/suggestions?facility_id={sc.fac['A'].id}", headers=h_c).json()
    assert all(i["facility"]["id"] == c_id for i in sug["items"])
    assert client.post("/api/v1/procurement/po", json={"suggestion_ids": [1]}, headers=h_c).status_code == 403
    # a pharmacist may only see purchase orders that include their own facility
    h_off = login(client, OFFICER)
    all_items = client.get("/api/v1/procurement/suggestions", headers=h_off).json()["items"]
    a_id = sc.fac["A"].id
    not_a = [i["id"] for i in all_items if i["facility"]["id"] != a_id][:1]
    assert not_a
    po = client.post("/api/v1/procurement/po", json={"suggestion_ids": not_a}, headers=h_off)
    assert po.status_code == 200, po.text
    h_a = login(client, PH_A)
    assert client.get("/api/v1/procurement/pos", headers=h_a).json() == []
    assert client.get(po.json()["pdf_url"], headers=h_a).status_code == 404
    assert len(client.get("/api/v1/procurement/pos", headers=h_off).json()) == 1
    if all(i["facility"]["id"] == c_id for i in all_items if i["id"] in not_a):
        assert len(client.get("/api/v1/procurement/pos", headers=h_c).json()) == 1


# ---------------------------------------------------------------- PDFs and procurement contract


def test_pdfs_are_valid_documents(client, db_session, sc) -> None:  # type: ignore[no-untyped-def]
    h = login(client, OFFICER)
    p = _find(db_session, sc, "X", "B", "A")
    r = client.get(f"/api/v1/transfers/{p.id}/note.pdf", headers=h)
    reader = PdfReader(io.BytesIO(r.content))
    text = " ".join(pg.extract_text() or "" for pg in reader.pages)
    assert len(reader.pages) >= 1 and "SIMULATED DATA" in text and "LOT-XB" in text
    sug = client.get("/api/v1/procurement/suggestions", headers=h).json()
    po = client.post("/api/v1/procurement/po", json={"suggestion_ids": [sug["items"][0]["id"]]}, headers=h).json()
    assert po["po_number"].startswith("PO-20261209-")
    reader = PdfReader(io.BytesIO(client.get(po["pdf_url"], headers=h).content))
    text = " ".join(pg.extract_text() or "" for pg in reader.pages)
    assert po["po_number"] in text and "SIMULATED DATA" in text


def test_po_rules(client, db_session, sc) -> None:  # type: ignore[no-untyped-def]
    h = login(client, OFFICER)
    sug = client.get("/api/v1/procurement/suggestions", headers=h).json()
    ids = [i["id"] for i in sug["items"]]
    assert ids
    assert client.post("/api/v1/procurement/po", json={"suggestion_ids": []}, headers=h).status_code == 422
    assert client.post("/api/v1/procurement/po", json={"suggestion_ids": [999999]}, headers=h).status_code == 404
    assert client.post("/api/v1/procurement/po", json={"suggestion_ids": ids[:1], "budget_inr": 0},
                       headers=h).status_code == 409
    first = client.post("/api/v1/procurement/po", json={"suggestion_ids": ids[:1]}, headers=h)
    assert first.status_code == 200
    assert client.post("/api/v1/procurement/po", json={"suggestion_ids": ids[:1]}, headers=h).status_code == 409
    after = client.get("/api/v1/procurement/suggestions", headers=h).json()
    item = next(i for i in after["items"] if i["id"] == ids[0])
    assert item["status"] == "IN_PO" and item["budget_ok"] is True
    open_total = sum(i["value_inr"] for i in after["items"] if i["status"] == "SUGGESTED")
    assert after["total_required_inr"] == pytest.approx(open_total)
    assert after["funded_inr"] + after["unfunded_inr"] == pytest.approx(after["total_required_inr"])


def test_stuck_approved_transfer_can_be_cancelled_via_api(client, db_session, sc) -> None:  # type: ignore[no-untyped-def]
    pid = _find(db_session, sc, "X", "B", "A").id
    h_off, h_b = login(client, OFFICER), login(client, PH_B)
    assert client.post(f"/api/v1/proposals/{pid}/approve", headers=h_off).status_code == 200
    _set_sim_date(db_session, scenario.SIM + timedelta(days=4))
    db_session.commit()
    r = client.post(f"/api/v1/transfers/{pid}/dispatch", headers=h_b)
    assert r.status_code == 409 and "before expiry" in r.json()["detail"]
    assert client.post(f"/api/v1/transfers/{pid}/cancel", json={"reason": "x"},
                       headers=login(client, AUDITOR)).status_code == 403
    assert client.post(f"/api/v1/transfers/{pid}/cancel", json={"reason": ""}, headers=h_off).status_code == 422
    r = client.post(f"/api/v1/transfers/{pid}/cancel", json={"reason": "cannot be used in time any more"},
                    headers=h_off)
    assert r.status_code == 200 and r.json()["status"] == "CANCELLED" and r.json()["allowed_actions"] == []
    db_session.expire_all()
    ship = db_session.scalars(select(IncomingShipment).where(IncomingShipment.source == "TRANSFER",
                                                             IncomingShipment.ref_id == pid)).one()
    assert ship.status == "CANCELLED"
    assert client.post(f"/api/v1/transfers/{pid}/cancel", json={"reason": "again"}, headers=h_off).status_code == 409
    a = db_session.scalars(select(AuditLog).where(AuditLog.action == "proposal.cancel",
                                                  AuditLog.entity_id == str(pid))).one()
    assert a.reason == "cannot be used in time any more"


# ---------------------------------------------------------------- procurement policy properties


@settings(max_examples=200, deadline=None)
@given(mean=st.floats(0.01, 50), sd=st.floats(0, 20), lead=st.floats(0, 30), review=st.integers(0, 30),
       on_hand=st.integers(0, 2000), incoming=st.integers(0, 500), committed=st.integers(0, 300),
       t_in=st.integers(0, 500), extra=st.integers(1, 500), pack=st.sampled_from([1, 10, 30]))
def test_policy_properties(mean, sd, lead, review, on_hand, incoming, committed, t_in, extra, pack) -> None:  # type: ignore[no-untyped-def]
    kw = dict(mean_daily=mean, sd_daily=sd, lead_days=lead, review_days=review, z=1.65, on_hand=on_hand,
              incoming=incoming, committed_out=committed, pack_size=pack)
    base = proc.policy(transfer_in=t_in, **kw)
    more = proc.policy(transfer_in=t_in + extra, **kw)
    assert more.qty <= base.qty  # purchase quantity falls (or stays) when transfers cover more of the need
    assert base.qty % pack == 0 and base.qty >= 0
    if base.qty > 0:
        assert base.projected_position < base.reorder_point + 0.01
        assert base.projected_position + base.qty >= base.max_level - 0.01  # orders up to Max
        assert base.projected_position + base.qty - pack < base.max_level + 0.01  # and not a pack more
    assert base.reorder_point <= base.max_level + 1e-9


def test_second_transfer_of_same_lot_merges_into_receiver_batch(db_session, sc) -> None:  # type: ignore[no-untyped-def]
    admin = sc.users["ADMIN"]
    p = _find(db_session, sc, "X", "B", "A")
    for fn in (svc.approve, svc.dispatch, svc.receive):
        fn(db_session, p.id, admin)
    need = {c["key"]: c for c in svc.check(db_session, p)}["min_quantity"]["values"]["need"]
    req = svc.create_request(db_session, sc.users["PHARMACIST_A"], sc.med["X"].id, sc.fac["B"].id, sc.fac["A"].id,
                             max(1, int(need)))
    assert svc.all_passed(req.constraint_checks), [c for c in req.constraint_checks if not c["passed"]]
    for fn in (svc.approve, svc.dispatch, svc.receive):
        fn(db_session, req.id, admin)
    rows = list(db_session.scalars(select(Batch).where(Batch.facility_id == sc.fac["A"].id,
                                                       Batch.lot_no == "LOT-XB")))
    assert len(rows) == 1 and rows[0].qty_on_hand == p.qty + req.qty
    assert scenario.ledger_reconciles(db_session) == []
