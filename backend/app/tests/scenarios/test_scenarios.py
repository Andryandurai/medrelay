"""Scenario lab effects on the seeded Scenario-0 network: supplier delay and cold-chain failure.

All data simulated. Each test toggles a scenario on (pipeline rerun) and off again and checks that the
engines react and then return to the Scenario-0 outcome.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import (
    Batch,
    Facility,
    LeadTime,
    Medicine,
    PurchaseSuggestion,
    StockoutRisk,
    Supplier,
    Surplus,
    TransferProposal,
)
from app.engines.common import get_sim_state, lead_time_days, supplier_delay_days
from app.engines.params import load_params
from app.engines.redistribute import all_passed
from app.engines.risk import LEVEL_RANK
from app.sim import scenarios


def _risks(s: Session, run_id: str) -> dict[tuple[int, int], tuple[str, float]]:
    return {
        (r.facility_id, r.medicine_id): (r.level, r.lead_time_days)
        for r in s.scalars(select(StockoutRisk).where(StockoutRisk.run_id == run_id))
    }


def _suggestions(s: Session, run_id: str) -> dict[tuple[int, int], tuple[int, float]]:
    return {
        (p.facility_id, p.medicine_id): (p.qty, p.lead_time_days)
        for p in s.scalars(select(PurchaseSuggestion).where(PurchaseSuggestion.run_id == run_id))
    }


def _proposals(s: Session, run_id: str) -> list[tuple[int, int, int, int, int | None]]:
    return sorted(
        (p.medicine_id, p.from_facility_id, p.to_facility_id, p.qty, p.batch_id)
        for p in s.scalars(select(TransferProposal).where(TransferProposal.run_id == run_id))
    )


def _delayed_medicines(s: Session) -> set[int]:
    sup = s.scalars(select(Supplier).where(Supplier.name == scenarios.DELAY_SUPPLIER)).one()
    return {lt.medicine_id for lt in s.scalars(select(LeadTime).where(LeadTime.supplier_id == sup.id))}


# ---------------------------------------------------------------- supplier delay


def test_facility_lead_time_includes_the_largest_supplier_delay(seeded: Session) -> None:
    s = seeded
    params = load_params(s)
    fac = s.scalars(select(Facility).where(Facility.type != "WAREHOUSE").order_by(Facility.id)).first()
    lt = s.scalars(select(LeadTime).order_by(LeadTime.medicine_id)).first()
    assert fac is not None and lt is not None
    mid = lt.medicine_id
    assert supplier_delay_days(s, mid) == 0.0
    assert lead_time_days(s, fac, mid, params) == (params.facility_lead_time_days, params.facility_lead_time_sd_days)
    lt.delay_days = 5.0
    other = s.scalars(select(Supplier).where(Supplier.id != lt.supplier_id)).first()
    assert other is not None
    s.add(LeadTime(supplier_id=other.id, medicine_id=mid, mean_lead_days=10.0, sd_lead_days=2.0, delay_days=9.0))
    s.flush()
    assert supplier_delay_days(s, mid) == 9.0  # the largest delay over the medicine's suppliers
    mean, sd = lead_time_days(s, fac, mid, params)
    assert mean == params.facility_lead_time_days + 9.0 and sd == params.facility_lead_time_sd_days


def test_supplier_delay_raises_lead_time_and_risk_and_changes_procurement(seeded: Session) -> None:
    s = seeded
    run0 = get_sim_state(s).latest_run_id
    assert run0
    risk0, sug0, props0 = _risks(s, run0), _suggestions(s, run0), _proposals(s, run0)
    delayed = _delayed_medicines(s)
    assert delayed
    facs = {f.id: f for f in s.scalars(select(Facility))}

    run1 = scenarios.set_scenario(s, "supplier_delay", True)
    assert run1 is not None and run1.status == "OK", run1 and run1.steps
    risk1, sug1 = _risks(s, run1.id), _suggestions(s, run1.id)
    affected = [k for k in risk0 if k[1] in delayed and k in risk1]
    assert affected
    for k in affected:
        extra = risk1[k][1] - risk0[k][1]
        assert abs(extra - scenarios.DELAY_DAYS) < 0.01, (k, risk0[k], risk1[k])  # facilities AND the warehouse
        assert LEVEL_RANK[risk1[k][0]] >= LEVEL_RANK[risk0[k][0]], (k, risk0[k], risk1[k])
    assert any(LEVEL_RANK[risk1[k][0]] > LEVEL_RANK[risk0[k][0]] for k in affected if facs[k[0]].type != "WAREHOUSE"), (
        "a delay should raise some facility risk"
    )
    for k in risk0:
        if k[1] not in delayed and k in risk1:
            assert risk1[k][1] == risk0[k][1]  # other medicines keep their lead time
    assert sug1 != sug0
    assert any(k[1] in delayed and v[1] > sug0.get(k, (0, 0.0))[1] for k, v in sug1.items())

    run2 = scenarios.set_scenario(s, "supplier_delay", False)
    assert run2 is not None
    assert _risks(s, run2.id) == risk0
    assert _suggestions(s, run2.id) == sug0
    assert _proposals(s, run2.id) == props0


# ---------------------------------------------------------------- cold-chain failure


def test_cold_chain_failure_evacuates_cold_chain_stock(seeded: Session) -> None:
    s = seeded
    run0 = get_sim_state(s).latest_run_id
    assert run0
    props0 = _proposals(s, run0)
    params = load_params(s)
    failed = s.scalars(select(Facility).where(Facility.code == scenarios.COLD_CHAIN_FACILITY)).one()
    cold = {m.id: m for m in s.scalars(select(Medicine).where(Medicine.cold_chain.is_(True)))}
    assert {m.code for m in cold.values()} >= {"INS40", "OXY5"}
    sim_date = get_sim_state(s).current_sim_date
    held = {
        mid: sum(
            b.qty_on_hand
            for b in s.scalars(
                select(Batch).where(
                    Batch.facility_id == failed.id,
                    Batch.medicine_id == mid,
                    Batch.qty_on_hand > 0,
                    Batch.expiry_date > sim_date,
                )
            )
        )
        for mid in cold
    }
    assert sum(held.values()) > 0, "the seed should hold cold-chain stock at the failing facility"
    assert not s.scalars(select(Surplus).where(Surplus.run_id == run0, Surplus.reason == "COLD_CHAIN")).first()

    run = scenarios.set_scenario(s, "cold_chain_failure", True)
    assert run is not None and run.status == "OK", run and run.steps
    assert not failed.fridge_online

    # surplus: all of that stock (enough shelf life, nothing committed in the seed) is shareable, reason COLD_CHAIN
    rows = list(
        s.scalars(
            select(Surplus).where(
                Surplus.run_id == run.id, Surplus.facility_id == failed.id, Surplus.medicine_id.in_(list(cold))
            )
        )
    )
    assert rows and all(r.reason == "COLD_CHAIN" and r.batch_id is not None for r in rows)
    for mid, units in held.items():
        assert sum(r.shareable_units for r in rows if r.medicine_id == mid) == units
    assert not s.scalars(
        select(Surplus).where(
            Surplus.run_id == run.id, Surplus.reason == "COLD_CHAIN", Surplus.facility_id != failed.id
        )
    ).first()

    # proposals: cold-chain stock leaves the failing facility, only to working cold-chain facilities
    props = list(s.scalars(select(TransferProposal).where(TransferProposal.run_id == run.id)))
    out = [p for p in props if p.medicine_id in cold and p.from_facility_id == failed.id]
    assert out, "expected at least one insulin / oxytocin evacuation proposal"
    assert {cold[p.medicine_id].code for p in out} & {"INS40", "OXY5"}
    for p in out:
        dst = s.get(Facility, p.to_facility_id)
        assert dst is not None and dst.has_cold_chain and dst.fridge_online and dst.type != "WAREHOUSE"
        assert all_passed(p.constraint_checks), p.constraint_checks
        cc = next(c for c in p.constraint_checks if c["key"] == "cold_chain")
        assert cc["values"]["route_cold_chain_ok"] and cc["values"]["travel_hours"] <= params.max_cold_chain_hours
        assert p.distance_km <= params.max_transfer_km
        assert p.score > 0
    # never into the failing facility for cold-chain items
    assert not [p for p in props if p.medicine_id in cold and p.to_facility_id == failed.id]
    # top priority: evacuations outrank every other proposal for the same medicine
    for mid in {p.medicine_id for p in out}:
        others = [p.score for p in props if p.medicine_id == mid and p.from_facility_id != failed.id]
        assert all(max(p.score for p in out if p.medicine_id == mid) >= sc for sc in others)
    opt = next(st for st in run.steps if st["name"] == "optimise")
    assert opt["summary"]["cold_chain_evacuation_units"] == sum(p.qty for p in out)

    run2 = scenarios.set_scenario(s, "cold_chain_failure", False)
    assert run2 is not None
    assert failed.fridge_online
    assert _proposals(s, run2.id) == props0
    assert not s.scalars(select(Surplus).where(Surplus.run_id == run2.id, Surplus.reason == "COLD_CHAIN")).first()
