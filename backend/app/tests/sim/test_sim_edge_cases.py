"""Simulator edge cases: adversarial checks on the time machine, scenarios and contract."""

from __future__ import annotations

import sys
from collections import defaultdict
from datetime import timedelta

import numpy as np
import pytest
from sqlalchemy import func, select

from app.db.models import (
    Batch,
    ConsumptionDaily,
    Facility,
    IncomingShipment,
    LeadTime,
    Medicine,
    Route,
    SimState,
    StockLedger,
)
from app.sim import clock, network, scenarios
from app.sim.views import facility_summaries
from app.tests.conftest import login

API = "/api/v1"


def _ledger_mismatches(s) -> list:
    led = dict(s.execute(select(StockLedger.batch_id, func.sum(StockLedger.qty)).group_by(StockLedger.batch_id)).all())
    return [
        (b.id, b.qty_on_hand, led.get(b.id)) for b in s.scalars(select(Batch)) if int(led.get(b.id, 0)) != b.qty_on_hand
    ]


def _state_snapshot(s) -> tuple:
    return (
        sorted(
            (r.from_facility_id, r.to_facility_id, r.travel_minutes, r.available, r.cold_chain_ok)
            for r in s.scalars(select(Route))
        ),
        sorted((f.id, f.has_cold_chain, f.fridge_online) for f in s.scalars(select(Facility))),
        sorted((lt.id, lt.delay_days) for lt in s.scalars(select(LeadTime))),
    )


def _codes(s) -> dict[str, Facility]:
    return {f.code: f for f in s.scalars(select(Facility))}


def test_ledger_reconciles_without_transfers_service(seeded_session, monkeypatch) -> None:
    """Time machine works (and the ledger reconciles) when the transfers service is absent."""
    monkeypatch.setitem(sys.modules, "app.services.transfers", None)  # import -> ImportError
    s = seeded_session
    d0 = s.get(SimState, 1).current_sim_date
    res = clock.advance(s, 6)
    assert res["state"].current_sim_date == d0 + timedelta(days=6)
    assert _ledger_mismatches(s) == []
    assert not any(e["type"] == "TRANSFER_ERROR" for e in res["events"])
    assert s.scalar(select(func.count()).select_from(Batch).where(Batch.qty_on_hand < 0)) == 0


def test_advance_with_all_scenarios_then_revert(seeded_session) -> None:
    """Several days with every scenario active keep the invariants; toggling off restores routes,
    lead times and fridge state even after time has passed; freshness follows the data gap."""
    s = seeded_session
    base = _state_snapshot(s)
    for key in scenarios.SCENARIOS:
        scenarios.set_scenario(s, key, True, rerun=False)
    res = clock.advance(s, 8)
    today = res["state"].current_sim_date
    assert _ledger_mismatches(s) == []
    assert (
        s.scalar(
            select(func.count())
            .select_from(ConsumptionDaily)
            .where(ConsumptionDaily.qty_issued + ConsumptionDaily.unmet_qty != ConsumptionDaily.demand)
        )
        == 0
    )
    assert (
        s.scalar(select(func.count()).select_from(Batch).where(Batch.qty_on_hand > 0, Batch.expiry_date <= today)) == 0
    )
    fs = {x["code"]: x for x in facility_summaries(s)}
    assert fs[scenarios.DATA_GAP_FACILITY]["freshness"] == "STALE"
    assert fs[scenarios.DATA_GAP_FACILITY]["freshness_days"] == scenarios.DATA_GAP_DAYS + 8
    assert all(x["freshness"] == "OK" for c, x in fs.items() if c != scenarios.DATA_GAP_FACILITY)
    for key in scenarios.SCENARIOS:
        scenarios.set_scenario(s, key, False, rerun=False)
    assert _state_snapshot(s) == base
    assert all(x["freshness"] == "OK" and x["freshness_days"] == 0 for x in facility_summaries(s))
    # the scenario outbreak ended yesterday (it does not keep raising demand)
    from app.db.models import OutbreakEvent

    ob = s.scalars(select(OutbreakEvent).where(OutbreakEvent.source == "SCENARIO")).one()
    assert ob.end_date == today - timedelta(days=1)


def test_cold_chain_failure_allows_evacuation(seeded_session) -> None:
    """Cold-chain failure: when a fridge fails its cold-chain stock must move -> routes OUT of the facility stay
    cold-chain capable (receiver checks), routes INTO it do not."""
    s = seeded_session
    by = _codes(s)
    failed, dh = by[scenarios.COLD_CHAIN_FACILITY], by["DH-01"]

    def route(a: Facility, b: Facility) -> Route:
        return s.scalars(select(Route).where(Route.from_facility_id == a.id, Route.to_facility_id == b.id)).one()

    assert route(failed, dh).cold_chain_ok and route(dh, failed).cold_chain_ok
    scenarios.set_scenario(s, "cold_chain_failure", True, rerun=False)
    assert not failed.fridge_online
    assert route(failed, dh).cold_chain_ok is True  # evacuation possible
    assert route(dh, failed).cold_chain_ok is False  # nothing cold-chain may be sent there
    scenarios.set_scenario(s, "cold_chain_failure", False, rerun=False)
    assert failed.fridge_online and failed.has_cold_chain == network.SPEC_BY_CODE[failed.code].cold_chain
    assert route(dh, failed).cold_chain_ok is True


def test_advance_is_deterministic(seeded_factory, seed_info, tmp_path) -> None:
    import shutil

    from sqlalchemy.orm import sessionmaker

    from app.db.session import make_engine

    totals = []
    for i in range(2):
        dst = tmp_path / f"det{i}.db"
        shutil.copyfile(seed_info["path"], dst)
        eng = make_engine("sqlite:///" + dst.as_posix())
        with sessionmaker(bind=eng, expire_on_commit=False)() as s:
            scenarios.set_scenario(s, "fever_outbreak", True, rerun=False)
            from app.sim.clock import simulate_day

            d = s.get(SimState, 1).current_sim_date
            for k in range(4):
                simulate_day(s, d + timedelta(days=k))
            s.flush()
            totals.append(
                (
                    s.scalar(select(func.sum(ConsumptionDaily.demand))),
                    s.scalar(select(func.sum(Batch.qty_on_hand))),
                    s.scalar(select(func.count()).select_from(StockLedger)),
                    s.scalar(select(func.count()).select_from(IncomingShipment)),
                )
            )
            s.rollback()
        eng.dispose()
    assert totals[0] == totals[1]


def test_history_realism(seeded_session) -> None:
    s = seeded_session
    assert s.scalar(select(func.count()).select_from(Batch).where(Batch.qty_on_hand < 0)) == 0
    facs = {f.id: f for f in s.scalars(select(Facility))}
    meds = {m.id: m for m in s.scalars(select(Medicine))}
    series: dict[tuple[int, int], list[int]] = defaultdict(list)
    month_sum: dict[tuple[str, int], float] = defaultdict(float)
    month_n: dict[tuple[str, int], int] = defaultdict(int)
    for f, m, d, q in s.execute(
        select(
            ConsumptionDaily.facility_id, ConsumptionDaily.medicine_id, ConsumptionDaily.date, ConsumptionDaily.demand
        )
    ):
        series[(f, m)].append(int(q))
        if not meds[m].scenario_label:
            month_sum[(meds[m].therapeutic_group, d.month)] += q
            month_n[(meds[m].therapeutic_group, d.month)] += 1
    phc = [np.array(v) for (f, _m), v in series.items() if facs[f].type == "PHC"]
    intermittent = [v for v in phc if len(v) / max(1, int((v > 0).sum())) > 1.32]
    assert phc and 0 < len(intermittent) < len(phc)  # intermittent PHC series exist, but not all

    def mean(group: str, month: int) -> float:
        return month_sum[(group, month)] / month_n[(group, month)]

    assert mean("fever", 11) > 1.25 * mean("fever", 5)  # NE-monsoon fever rise
    assert mean("diarrhoea", 5) > 1.25 * mean("diarrhoea", 9)  # summer diarrhoea rise
    assert 0.8 < mean("chronic", 11) / mean("chronic", 5) < 1.2  # chronic baseline: no seasonal swing


def test_no_real_or_unlabelled_names(seeded_session) -> None:
    names = [f.name for f in seeded_session.scalars(select(Facility))]
    assert sorted(names) == sorted(spec.name for spec in network.FACILITY_SPECS)
    from app.db.models import Supplier

    assert all("(simulated)" in sp.name for sp in seeded_session.scalars(select(Supplier)))


def test_contract_shapes(seeded_client) -> None:
    h = login(seeded_client, "admin@medrelay.demo")
    st = seeded_client.get(f"{API}/sim/state", headers=h).json()
    assert set(st) >= {
        "current_sim_date",
        "seed",
        "scenario0_loaded",
        "active_scenarios",
        "latest_run_id",
        "demo_mode",
        "llm_enabled",
        "scenarios",
    }
    assert all(set(x) >= {"key", "name", "description", "active"} for x in st["scenarios"])
    r = seeded_client.post(f"{API}/sim/scenarios/flood?active=true", headers=h)
    assert r.status_code == 200 and set(r.json()) == {"state", "run"}
    assert r.json()["state"]["active_scenarios"] == ["flood"] and r.json()["run"]["trigger"] == "scenario"
    meds = seeded_client.get(f"{API}/medicines", headers=h).json()
    x = next(m for m in meds if m["label"] == "X")
    rows = seeded_client.get(f"{API}/availability?medicine_id={x['id']}", headers=h).json()
    assert rows and all(set(row["facility"]) == {"id", "code", "name", "label"} for row in rows)
    closed = [row for row in rows if row["route_available"] is False]
    assert [row["facility"]["code"] for row in closed] == ["PHC-08"]  # flood closes DH-01 <-> PHC-08
    assert rows[-1]["route_available"] is False  # closed roads sort last
    assert seeded_client.get(f"{API}/availability?medicine_id=999", headers=h).status_code == 404
    assert seeded_client.get(f"{API}/facilities/999", headers=h).status_code == 404
    assert seeded_client.patch(f"{API}/medicines/999", json={"ved_class": "V"}, headers=h).status_code == 404
    assert seeded_client.post(f"{API}/sim/advance?days=0", headers=h).status_code == 422
    r = seeded_client.post(f"{API}/sim/advance?days=2", headers=h)
    body = r.json()
    assert r.status_code == 200 and set(body) == {"state", "run", "events"}
    assert all(set(e) == {"date", "type", "message"} for e in body["events"])
    inv = seeded_client.get(f"{API}/inventory?facility_id={rows[0]['facility']['id']}", headers=h).json()
    for row in inv:
        assert row["on_hand"] == sum(b["qty_on_hand"] for b in row["batches"])
        assert all(b["days_to_expiry"] > 0 for b in row["batches"])


def test_availability_cold_chain_direction(seeded_client) -> None:
    """With CHC-02's fridge down, insulin held there can still go to the hospital (cold-chain ok),
    but nothing cold-chain can be sent to CHC-02."""
    h = login(seeded_client, "admin@medrelay.demo")
    assert seeded_client.post(f"{API}/sim/scenarios/cold_chain_failure?active=true", headers=h).status_code == 200
    meds = seeded_client.get(f"{API}/medicines", headers=h).json()
    ins = next(m for m in meds if m["code"] == "INS40")
    facs = {f["code"]: f for f in seeded_client.get(f"{API}/facilities", headers=h).json()}
    rows = seeded_client.get(
        f"{API}/availability?medicine_id={ins['id']}&near_facility_id={facs['DH-01']['id']}", headers=h
    ).json()
    by = {r["facility"]["code"]: r for r in rows}
    assert by[scenarios.COLD_CHAIN_FACILITY]["cold_chain_ok"] is True
    rows = seeded_client.get(
        f"{API}/availability?medicine_id={ins['id']}&near_facility_id={facs[scenarios.COLD_CHAIN_FACILITY]['id']}",
        headers=h,
    ).json()
    assert rows and not any(r["cold_chain_ok"] for r in rows)


def test_rbac_matrix_and_audit(seeded_client, seeded_factory) -> None:
    from app.db.models import AuditLog

    for path, method in (
        ("/facilities", "get"),
        ("/facilities/1", "get"),
        ("/medicines", "get"),
        ("/inventory", "get"),
        ("/availability?medicine_id=1", "get"),
        ("/sim/state", "get"),
        ("/sim/advance", "post"),
        ("/sim/scenarios/flood", "post"),
        ("/sim/reset", "post"),
    ):
        assert getattr(seeded_client, method)(f"{API}{path}").status_code == 401, path
    for email in (
        "officer@medrelay.demo",
        "warehouse@medrelay.demo",
        "pharmacist.a@medrelay.demo",
        "auditor@medrelay.demo",
    ):
        h = login(seeded_client, email)
        assert seeded_client.post(f"{API}/sim/advance?days=1", headers=h).status_code == 403, email
        assert seeded_client.post(f"{API}/sim/scenarios/flood?active=true", headers=h).status_code == 403, email
        assert seeded_client.post(f"{API}/sim/reset", headers=h).status_code == 403, email
        assert seeded_client.patch(f"{API}/medicines/1", json={"ved_class": "D"}, headers=h).status_code == 403
        assert seeded_client.get(f"{API}/availability?medicine_id=1", headers=h).status_code == 200
    h = login(seeded_client, "admin@medrelay.demo")
    assert seeded_client.post(f"{API}/sim/scenarios/supplier_delay?active=true", headers=h).status_code == 200
    assert seeded_client.patch(f"{API}/medicines/2", json={"ved_class": "D"}, headers=h).status_code == 200
    with seeded_factory() as s:
        actions = {a.action for a in s.scalars(select(AuditLog))}
    assert {"SCENARIO_ON", "MEDICINE_EDIT"} <= actions


def test_supplier_delay_slips_pending_deliveries_and_reverts(seeded_session) -> None:
    from app.db.models import Supplier

    s = seeded_session
    sup = s.scalars(select(Supplier).where(Supplier.name == scenarios.DELAY_SUPPLIER)).one()

    def pending() -> dict[int, object]:
        return {
            sh.id: sh.expected_date
            for sh in s.scalars(
                select(IncomingShipment).where(
                    IncomingShipment.status == "PENDING",
                    IncomingShipment.source == "PO",
                    IncomingShipment.supplier_id == sup.id,
                )
            )
        }

    before = pending()
    assert before, "seed should have deliveries on order from the delayed supplier"
    scenarios.set_scenario(s, "supplier_delay", True, rerun=False)
    during = pending()
    assert all(during[k] == v + timedelta(days=int(scenarios.DELAY_DAYS)) for k, v in before.items())
    assert all(
        lt.delay_days == scenarios.DELAY_DAYS
        for lt in s.scalars(select(LeadTime).where(LeadTime.supplier_id == sup.id))
    )
    scenarios.set_scenario(s, "supplier_delay", False, rerun=False)
    assert pending() == before


def test_dispatch_refuses_when_the_donor_no_longer_holds_the_quantity(seeded_session) -> None:
    """An approved transfer whose donor stock fell below the approved quantity is not dispatched: the service
    raises ConstraintFailed, the proposal stays APPROVED and no stock leaves the donor."""
    from app.db.models import TransferProposal
    from app.services import transfers

    s = seeded_session
    p = s.scalars(
        select(TransferProposal).where(TransferProposal.status == "PROPOSED").order_by(TransferProposal.id)
    ).first()
    assert p is not None, "the seed must hold a proposed transfer"
    transfers.approve(s, p.id, None)
    s.commit()
    donor = list(
        s.scalars(
            select(Batch).where(
                Batch.facility_id == p.from_facility_id, Batch.medicine_id == p.medicine_id, Batch.qty_on_hand > 0
            )
        )
    )
    for i, b in enumerate(donor):  # the donor now holds one unit less than the approved quantity
        b.qty_on_hand = p.qty - 1 if i == 0 else 0
    s.commit()
    ledger_rows = s.scalar(select(func.count()).select_from(StockLedger))
    with pytest.raises(transfers.ConstraintFailed, match="Cannot dispatch now: Donor keeps its safety stock"):
        transfers.dispatch(s, p.id, None)
    s.rollback()
    s.refresh(p)
    assert p.status == "APPROVED"
    assert s.scalar(select(func.count()).select_from(StockLedger)) == ledger_rows


def test_dispatch_never_takes_more_than_the_usable_donor_stock(seeded_session) -> None:
    """The last guard before stock moves: when none of the donor's batches is still usable on the dispatch date,
    dispatch raises 'Donor has only 0 usable units' and writes nothing."""
    from app.db.models import TransferProposal
    from app.services import transfers

    s = seeded_session
    p = s.scalars(
        select(TransferProposal).where(TransferProposal.status == "PROPOSED").order_by(TransferProposal.id)
    ).first()
    assert p is not None, "the seed must hold a proposed transfer"
    transfers.approve(s, p.id, None)
    s.commit()
    last_expiry = s.scalar(
        select(func.max(Batch.expiry_date)).where(
            Batch.facility_id == p.from_facility_id, Batch.medicine_id == p.medicine_id
        )
    )
    ledger_rows = s.scalar(select(func.count()).select_from(StockLedger))
    with pytest.raises(transfers.ConstraintFailed, match="Donor has only 0 usable units"):
        transfers.dispatch(s, p.id, None, sim_date=last_expiry)  # every donor batch has expired by then
    s.rollback()
    s.refresh(p)
    assert p.status == "APPROVED"
    assert s.scalar(select(func.count()).select_from(StockLedger)) == ledger_rows


def test_a_failing_transfer_step_is_reported_and_the_day_still_advances(seeded_session, monkeypatch) -> None:
    """The time machine isolates a crash in the transfers auto-progress: the day advances and reports
    TRANSFER_ERROR instead of failing."""
    from app.services import transfers

    def boom(session: object, sim_date: object) -> list[dict[str, str]]:
        raise RuntimeError("auto-progress exploded")

    monkeypatch.setattr(transfers, "auto_progress", boom)
    s = seeded_session
    d0 = s.get(SimState, 1).current_sim_date
    res = clock.advance(s, 1)
    assert res["state"].current_sim_date == d0 + timedelta(days=1)
    assert any(e["type"] == "TRANSFER_ERROR" and "auto-progress exploded" in e["message"] for e in res["events"])
    assert _ledger_mismatches(s) == []


def test_replenishment_without_usable_warehouse_stock_is_cancelled(seeded_session) -> None:
    """A due warehouse replenishment that finds no usable warehouse stock is CANCELLED with a RECEIPT_SHORT
    event, instead of delivering stock that does not exist."""
    s = seeded_session
    wh = s.scalars(select(Facility).where(Facility.type == "WAREHOUSE")).one()
    clinic = s.scalars(select(Facility).where(Facility.type != "WAREHOUSE").order_by(Facility.id)).first()
    restocked = set(
        s.scalars(
            select(IncomingShipment.medicine_id).where(
                IncomingShipment.facility_id == wh.id, IncomingShipment.status == "PENDING"
            )
        )
    )
    med = s.scalars(select(Medicine).where(Medicine.id.not_in(restocked)).order_by(Medicine.id)).first()
    assert clinic is not None and med is not None, "need a medicine with no delivery due at the warehouse"
    for b in s.scalars(select(Batch).where(Batch.facility_id == wh.id, Batch.medicine_id == med.id)):
        b.qty_on_hand = 0  # the warehouse has run out of this medicine
    d0 = s.get(SimState, 1).current_sim_date
    sh = IncomingShipment(
        facility_id=clinic.id, medicine_id=med.id, qty=10, source="REPLENISHMENT", expected_date=d0, status="PENDING"
    )  # due on the next simulated day
    s.add(sh)
    s.commit()
    res = clock.advance(s, 1)
    s.refresh(sh)
    assert sh.status == "CANCELLED"
    assert any(e["type"] == "RECEIPT_SHORT" and clinic.name in e["message"] for e in res["events"])
