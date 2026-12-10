"""Seed builder, ledger invariant, Scenario 0 table, determinism, time machine and scenario lab."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import func, select

from app.core.config import get_settings
from app.db.models import (
    Batch,
    ConsumptionDaily,
    Facility,
    IncomingShipment,
    LeadTime,
    Medicine,
    OutbreakEvent,
    Route,
    SimState,
    StockLedger,
)
from app.services import transfers
from app.sim import catalogue, clock, scenarios


def _ledger_mismatches(s) -> list:
    led = dict(s.execute(select(StockLedger.batch_id, func.sum(StockLedger.qty)).group_by(StockLedger.batch_id)).all())
    bad = []
    for b in s.scalars(select(Batch)):
        if int(led.get(b.id, 0)) != b.qty_on_hand:
            bad.append((b.id, b.qty_on_hand, led.get(b.id)))
    return bad


@pytest.mark.slow
def test_full_seed_under_60s(seed_info) -> None:
    assert seed_info["elapsed_s"] < 60, seed_info["timings"]
    c = seed_info["counts"]
    assert c["facilities"] == 13 and c["medicines"] == 20 and c["routes"] == 13 * 12
    assert c["users"] == 6 and c["sim_state"] == 1 and c["engine_runs"] >= 1
    assert c["consumption_daily"] > 300 * 13


def test_network_shape(seeded_session) -> None:
    s = seeded_session
    facs = list(s.scalars(select(Facility)))
    types = sorted(f.type for f in facs)
    assert types.count("WAREHOUSE") == 1 and types.count("DISTRICT_HOSPITAL") == 1
    assert types.count("CHC") == 3 and types.count("PHC") == 8
    labels = {f.scenario_label: f for f in facs if f.scenario_label}
    assert set(labels) == {"A", "B", "C"}
    assert labels["A"].type == "DISTRICT_HOSPITAL" and labels["B"].type == "CHC" and labels["C"].type == "PHC"
    for f in facs:
        assert 10.9 <= f.lat <= 11.4 and 78.7 <= f.lon <= 79.3
    from app.sim.network import haversine_km

    for x in "ABC":
        for y in "ABC":
            assert haversine_km(labels[x].lat, labels[x].lon, labels[y].lat, labels[y].lon) <= 25
    assert sum(1 for f in facs if f.type == "PHC" and f.has_cold_chain) == 2
    r = s.scalars(select(Route)).first()
    assert r is not None and r.travel_minutes == r.base_travel_minutes


def test_ledger_reconciles_after_seed(seeded_session) -> None:
    assert _ledger_mismatches(seeded_session) == []


def test_consumption_identity(seeded_session) -> None:
    bad = seeded_session.scalar(
        select(func.count())
        .select_from(ConsumptionDaily)
        .where(ConsumptionDaily.qty_issued + ConsumptionDaily.unmet_qty != ConsumptionDaily.demand)
    )
    assert bad == 0
    days = seeded_session.scalar(select(func.count(func.distinct(ConsumptionDaily.date))))
    assert days == 365


def test_scenario0_stock_values(seeded_session) -> None:
    s = seeded_session
    today = s.get(SimState, 1).current_sim_date
    assert today == date.fromisoformat(get_settings().sim_start_date)
    assert s.get(SimState, 1).scenario0_loaded is True
    facs = {f.scenario_label: f for f in s.scalars(select(Facility).where(Facility.scenario_label.is_not(None)))}
    meds = {m.scenario_label: m for m in s.scalars(select(Medicine).where(Medicine.scenario_label.is_not(None)))}
    for ml, row in catalogue.S0_STOCK.items():
        for fl, qty in row.items():
            bs = list(
                s.scalars(
                    select(Batch).where(
                        Batch.facility_id == facs[fl].id, Batch.medicine_id == meds[ml].id, Batch.qty_on_hand > 0
                    )
                )
            )
            assert sum(b.qty_on_hand for b in bs) == qty, (ml, fl)
            days = sorted((b.expiry_date - today).days for b in bs)
            special = catalogue.S0_EXPIRY_DAYS.get((ml, fl))
            if special is not None:
                assert days == [special]
            else:
                assert min(days) > 300
            soon = s.scalar(
                select(func.count())
                .select_from(IncomingShipment)
                .where(
                    IncomingShipment.facility_id == facs[fl].id,
                    IncomingShipment.medicine_id == meds[ml].id,
                    IncomingShipment.status == "PENDING",
                    IncomingShipment.expected_date <= today + timedelta(days=14),
                )
            )
            assert soon == 0
    adj = s.scalar(select(func.count()).select_from(StockLedger).where(StockLedger.note == "Scenario 0 stock count"))
    assert adj and adj >= 9


def test_scenario0_history_rates(seeded_session) -> None:
    s = seeded_session
    facs = {f.scenario_label: f for f in s.scalars(select(Facility).where(Facility.scenario_label.is_not(None)))}
    meds = {m.scenario_label: m for m in s.scalars(select(Medicine).where(Medicine.scenario_label.is_not(None)))}
    for ml, row in catalogue.S0_RATES.items():
        for fl, rate in row.items():
            mean = s.scalar(
                select(func.avg(ConsumptionDaily.demand)).where(
                    ConsumptionDaily.facility_id == facs[fl].id, ConsumptionDaily.medicine_id == meds[ml].id
                )
            )
            assert abs(float(mean) - rate) < 0.15 * rate + 0.1, (ml, fl, mean)


def test_catalogue(seeded_session) -> None:
    meds = list(seeded_session.scalars(select(Medicine)))
    assert {m.scenario_label for m in meds if m.scenario_label} == {"X", "Y", "Z"}
    assert all(m.abc_class in ("A", "B", "C") for m in meds)
    assert all(m.ved_class in ("V", "E", "D") for m in meds)
    assert {m.code for m in meds if m.cold_chain} == {"INS40", "OXY5"}
    assert seeded_session.scalar(select(func.count()).select_from(OutbreakEvent)) >= 3
    for lt in seeded_session.scalars(select(LeadTime)):
        assert 10 <= lt.mean_lead_days <= 30 and 2 <= lt.sd_lead_days <= 6 and lt.delay_days == 0


def test_determinism(tmp_path) -> None:
    from sqlalchemy.orm import sessionmaker

    from app.db.seed_demo import build_seed
    from app.db.session import make_engine

    totals = []
    for i in range(2):
        out = tmp_path / f"s{i}.db"
        build_seed(out, run_engines=False, log=lambda *a: None)
        eng = make_engine("sqlite:///" + out.as_posix())
        with sessionmaker(bind=eng)() as s:
            totals.append(
                (
                    s.scalar(select(func.sum(ConsumptionDaily.demand))),
                    s.scalar(select(func.sum(ConsumptionDaily.qty_issued))),
                    s.scalar(select(func.sum(Batch.qty_on_hand))),
                    s.scalar(select(func.count()).select_from(StockLedger)),
                )
            )
        eng.dispose()
    assert totals[0] == totals[1]


def test_advance_3_days_keeps_ledger(seeded_session) -> None:
    s = seeded_session
    d0 = s.get(SimState, 1).current_sim_date
    res = clock.advance(s, 3)
    assert res["state"].current_sim_date == d0 + timedelta(days=3)
    assert res["run"].trigger == "advance"
    assert isinstance(res["events"], list)
    assert all({"date", "type", "message"} <= set(e) for e in res["events"])
    assert _ledger_mismatches(s) == []
    n = s.scalar(
        select(func.count()).select_from(ConsumptionDaily).where(ConsumptionDaily.date == d0 + timedelta(days=2))
    )
    assert n and n > 100
    assert all(f.last_data_update == d0 + timedelta(days=3) for f in s.scalars(select(Facility)))


def _snapshot(s) -> dict:
    return {
        "routes": sorted(
            (r.from_facility_id, r.to_facility_id, r.travel_minutes, r.available, r.cold_chain_ok)
            for r in s.scalars(select(Route))
        ),
        "facs": sorted(
            (f.id, f.has_cold_chain, f.fridge_online, f.last_data_update) for f in s.scalars(select(Facility))
        ),
        "lts": sorted((lt.id, lt.delay_days) for lt in s.scalars(select(LeadTime))),
        "obs": s.scalar(select(func.count()).select_from(OutbreakEvent)),
    }


def test_scenarios_toggle_restore(seeded_session) -> None:
    s = seeded_session
    before = _snapshot(s)
    for key in scenarios.SCENARIOS:
        scenarios.set_scenario(s, key, True, rerun=False)
    assert s.get(SimState, 1).active_scenarios == list(scenarios.SCENARIOS)
    mid = _snapshot(s)
    assert mid["routes"] != before["routes"] and mid["facs"] != before["facs"]
    assert mid["lts"] != before["lts"] and mid["obs"] == before["obs"] + 1
    closed = s.scalar(select(func.count()).select_from(Route).where(Route.available.is_(False)))
    assert closed == 4
    for key in scenarios.SCENARIOS:
        scenarios.set_scenario(s, key, False, rerun=False)
    assert s.get(SimState, 1).active_scenarios == []
    assert _snapshot(s) == before


def test_advance_receives_dispatched_transfer(seeded_session) -> None:
    from app.db.models import TransferProposal

    s = seeded_session
    facs = {f.scenario_label: f for f in s.scalars(select(Facility).where(Facility.scenario_label.is_not(None)))}
    x = s.scalars(select(Medicine).where(Medicine.scenario_label == "X")).one()
    p = s.scalars(
        select(TransferProposal).where(
            TransferProposal.status == "PROPOSED",
            TransferProposal.medicine_id == x.id,
            TransferProposal.from_facility_id == facs["B"].id,
            TransferProposal.to_facility_id == facs["A"].id,
        )
    ).first()
    assert p is not None, "Scenario 0 must propose X from B to A"
    transfers.approve(s, p.id, None)
    transfers.dispatch(s, p.id, None)
    s.commit()
    res = clock.advance(s, 3)
    s.refresh(p)
    assert p.status in ("RECEIVED", "CLOSED")
    assert any(e["type"] == "TRANSFER_RECEIVED" for e in res["events"])
    assert _ledger_mismatches(s) == []


def test_advance_writes_off_an_expired_batch(seeded_session) -> None:
    """A batch past its expiry date is written off on the next simulated day: its stock goes to 0 through an
    EXPIRY_WRITEOFF ledger row, the day reports the event, and the ledger still reconciles."""
    s = seeded_session
    b = s.scalars(select(Batch).where(Batch.qty_on_hand > 0).order_by(Batch.qty_on_hand.desc(), Batch.id)).first()
    assert b is not None
    b.expiry_date = s.get(SimState, 1).current_sim_date  # already expired on the first advanced day
    s.commit()
    res = clock.advance(s, 2)
    s.refresh(b)
    assert b.qty_on_hand == 0
    writeoffs = list(
        s.scalars(
            select(StockLedger.qty).where(StockLedger.batch_id == b.id, StockLedger.txn_type == "EXPIRY_WRITEOFF")
        )
    )
    assert writeoffs and all(q < 0 for q in writeoffs)  # the amount depends on any same-day issue before it
    assert any(e["type"] == "EXPIRY_WRITEOFF" for e in res["events"])
    assert _ledger_mismatches(s) == []


def _labels(s):
    facs = {f.scenario_label: f for f in s.scalars(select(Facility).where(Facility.scenario_label.is_not(None)))}
    meds = {m.scenario_label: m for m in s.scalars(select(Medicine).where(Medicine.scenario_label.is_not(None)))}
    return facs, meds


def test_seed_scenario0_expected_proposals(seeded_session) -> None:
    """Scenario 0 expected engine output on the seeded DB: B->A (X), A->B (Y), C->B (Z)."""
    from app.db.models import TransferProposal

    s = seeded_session
    facs, meds = _labels(s)
    run_id = s.get(SimState, 1).latest_run_id
    props = {
        (p.medicine_id, p.from_facility_id, p.to_facility_id)
        for p in s.scalars(
            select(TransferProposal).where(TransferProposal.run_id == run_id, TransferProposal.status == "PROPOSED")
        )
    }
    assert props, "redistribution produced no proposals"
    assert (meds["X"].id, facs["B"].id, facs["A"].id) in props
    assert (meds["Y"].id, facs["A"].id, facs["B"].id) in props
    assert (meds["Z"].id, facs["C"].id, facs["B"].id) in props


def test_no_stockout_at_a_for_x_7_days_after_approving(seeded_session) -> None:
    """+7 days after approving Scenario 0's transfers shows no stockout at A for X."""
    from app.db.models import TransferProposal

    s = seeded_session
    facs, meds = _labels(s)
    d0 = s.get(SimState, 1).current_sim_date
    props = list(
        s.scalars(
            select(TransferProposal).where(
                TransferProposal.status == "PROPOSED",
                TransferProposal.medicine_id == meds["X"].id,
                TransferProposal.to_facility_id == facs["A"].id,
            )
        )
    )
    assert props, "no proposals for Medicine X to Facility A"
    for p in props:
        transfers.approve(s, p.id, None)
        transfers.dispatch(s, p.id, None)
    s.commit()
    clock.advance(s, 7)
    flags = list(
        s.scalars(
            select(ConsumptionDaily.stockout_flag).where(
                ConsumptionDaily.facility_id == facs["A"].id,
                ConsumptionDaily.medicine_id == meds["X"].id,
                ConsumptionDaily.date >= d0,
            )
        )
    )
    assert len(flags) == 7 and not any(flags)
    assert _ledger_mismatches(s) == []


def test_fever_outbreak_scenario_raises_signal(seeded_session) -> None:
    from app.db.models import Signal

    s = seeded_session
    scenarios.set_scenario(s, "fever_outbreak", True, rerun=False)
    cluster = {f.id for f in scenarios.outbreak_cluster(s)}
    res = clock.advance(s, 4)
    sig = list(
        s.scalars(
            select(Signal).where(
                Signal.run_id == res["run"].id, Signal.kind == "OUTBREAK", Signal.therapeutic_group == "fever"
            )
        )
    )
    assert any(st["name"] == "spikes" and st["status"] == "ok" for st in res["run"].steps), res["run"].steps
    assert any(set((x.details or {}).get("facility_ids", [])) & cluster for x in sig)
