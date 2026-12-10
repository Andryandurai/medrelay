"""Procurement planning: max-min maths, runs after transfers, budget priorities, PO creation."""

from __future__ import annotations

import math
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.db.models import AuditLog, IncomingShipment, PurchaseSuggestion
from app.engines import procurement as proc
from app.engines import redistribute as rd
from app.tests.redistribution_procurement import scenario


def _qty(session, sc, fac, med) -> int:  # type: ignore[no-untyped-def]
    s = session.scalars(select(PurchaseSuggestion).where(
        PurchaseSuggestion.run_id == scenario.RUN, PurchaseSuggestion.facility_id == sc.fac[fac].id,
        PurchaseSuggestion.medicine_id == sc.med[med].id)).first()
    return int(s.qty) if s is not None else 0


def test_policy_maths() -> None:
    pol = proc.policy(mean_daily=2.0, sd_daily=1.0, lead_days=7, review_days=7, z=1.65, on_hand=10, incoming=0,
                      committed_out=0, transfer_in=0, pack_size=10)
    ss = 1.65 * 1.0 * math.sqrt(7)
    assert pol.safety_stock == pytest.approx(ss, abs=0.01)
    assert pol.reorder_point == pytest.approx(14 + ss, abs=0.01)
    assert pol.max_level == pytest.approx(28 + ss, abs=0.01)
    assert pol.projected_position == pytest.approx(10 - 14)
    assert pol.qty % 10 == 0 and pol.qty >= 28 + ss + 4 and pol.packs == pol.qty // 10
    none = proc.policy(mean_daily=2.0, sd_daily=1.0, lead_days=7, review_days=7, z=1.65, on_hand=100, incoming=0,
                       committed_out=0, transfer_in=0, pack_size=10)
    assert none.qty == 0


def test_procurement_after_transfers(db_session) -> None:  # type: ignore[no-untyped-def]
    sc = scenario.build(db_session, with_users=False)
    ctx = sc.ctx(db_session)
    proc.run_step(ctx)
    before = {k: _qty(db_session, sc, *k) for k in (("A", "X"), ("B", "Y"), ("B", "Z"))}
    assert all(v > 0 for v in before.values()), before
    rd.run_step(ctx)
    summary = proc.run_step(ctx)  # runs after redistribution: only the remaining need is purchased
    after = {k: _qty(db_session, sc, *k) for k in before}
    for k in before:
        assert after[k] < before[k], (k, before, after)
    assert summary["transfer_covered_units"] > 0


def test_transfer_cover_recorded(db_session) -> None:  # type: ignore[no-untyped-def]
    sc = scenario.build(db_session, with_users=False)
    ctx = sc.ctx(db_session)
    ctx.params.facility_lead_time_days = 14.0  # longer lead time: a need remains after the transfers
    rd.run_step(ctx)
    proc.run_step(ctx)
    s = db_session.scalars(select(PurchaseSuggestion).where(PurchaseSuggestion.facility_id == sc.fac["A"].id,
                                                            PurchaseSuggestion.medicine_id == sc.med["X"].id)).one()
    assert s.transfer_covered_qty > 0
    assert s.qty % sc.med["X"].pack_size == 0


def test_budget_funds_v_before_e_before_d(db_session) -> None:  # type: ignore[no-untyped-def]
    sc = scenario.build(db_session, with_users=False)
    proc.run_step(sc.ctx(db_session))
    items = proc.latest_suggestions(db_session, scenario.RUN)
    ved = {m.id: m.ved_class for m in sc.med.values()}
    order = [ved[s.medicine_id] for s in items]
    assert order == sorted(order, key=lambda v: "VED".index(v))  # priority: V, then E, then D
    v_total = sum(s.value_inr for s in items if ved[s.medicine_id] == "V")
    res = proc.suggestions_with_budget(db_session, v_total, run_id=scenario.RUN)
    funded = {s.id: ok for s, ok in res["items"]}
    assert all(funded[s.id] == (ved[s.medicine_id] == "V") for s in items)
    assert res["funded_inr"] == pytest.approx(v_total)
    assert res["unfunded_inr"] == pytest.approx(res["total_required_inr"] - v_total)
    res2 = proc.suggestions_with_budget(db_session, res["total_required_inr"], run_id=scenario.RUN)
    assert all(ok for _, ok in res2["items"])


def test_create_po(db_session) -> None:  # type: ignore[no-untyped-def]
    sc = scenario.build(db_session)
    proc.run_step(sc.ctx(db_session))
    items = proc.latest_suggestions(db_session, scenario.RUN)
    officer = sc.users["OFFICER"]
    with pytest.raises(proc.ProcurementForbidden):
        proc.create_po(db_session, sc.users["AUDITOR"], [items[0].id])
    with pytest.raises(proc.ProcurementError):
        proc.create_po(db_session, officer, [s.id for s in items], budget_inr=1.0)
    po = proc.create_po(db_session, officer, [items[0].id, items[1].id], budget_inr=1_000_000)
    assert po.po_number == "PO-20261209-001" and po.status == "DRAFT"
    assert po.total_inr == pytest.approx(items[0].value_inr + items[1].value_inr)
    assert len(po.lines) == 2 and items[0].status == "IN_PO"
    ships = list(db_session.scalars(select(IncomingShipment).where(IncomingShipment.source == "PO",
                                                                   IncomingShipment.ref_id == po.id)))
    assert len(ships) == 2 and all(s.expected_date == scenario.SIM + timedelta(days=7) for s in ships)
    assert db_session.scalars(select(AuditLog).where(AuditLog.action == "po.create")).first() is not None
    with pytest.raises(proc.ProcurementError):
        proc.create_po(db_session, officer, [items[0].id])  # already ordered
    po2 = proc.create_po(db_session, officer, [items[2].id])
    assert po2.po_number == "PO-20261209-002"
