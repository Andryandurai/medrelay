"""Scenario-0-like fixture built by inserting engine-output rows directly.

Facilities A (district hospital), B (CHC), C (PHC) + the warehouse; medicines X, Y, Z.
             A          B           C
    X    5 @1.25/d   100 @2/d     20 @1/d     B's batch expires in 30 days (about 40 units at risk)
    Y   80 @2/d       10 @2.5/d   15 @1/d     A has surplus
    Z   20 @1/d       15 @1.5/d  120 @1/d     C's batch expires in 45 days (about 75 units at risk)
All names are fictional; all data simulated.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.demo_accounts import seed_demo_users
from app.db.models import (
    Batch,
    EngineRun,
    ExpiryRisk,
    Facility,
    Forecast,
    ForecastMetric,
    Medicine,
    Route,
    SimState,
    StockLedger,
    StockoutRisk,
    Surplus,
    User,
)
from app.engines.params import load_params
from app.engines.pipeline import PipelineContext

SIM = date(2026, 12, 9)
RUN = "R20261209-test01"

RATES = {  # (facility label, medicine label) -> (on_hand, daily rate, days to expiry)
    ("A", "X"): (5, 1.25, 200),
    ("B", "X"): (100, 2.0, 30),
    ("C", "X"): (20, 1.0, 200),
    ("A", "Y"): (80, 2.0, 300),
    ("B", "Y"): (10, 2.5, 200),
    ("C", "Y"): (15, 1.0, 200),
    ("A", "Z"): (20, 1.0, 200),
    ("B", "Z"): (15, 1.5, 200),
    ("C", "Z"): (120, 1.0, 45),
}
LEVELS = {("A", "X"): "CRITICAL", ("B", "Y"): "CRITICAL", ("B", "Z"): "MEDIUM"}
VED = {"X": "V", "Y": "E", "Z": "D"}


@dataclass
class Scenario:
    fac: dict[str, Facility] = field(default_factory=dict)
    med: dict[str, Medicine] = field(default_factory=dict)
    batch: dict[tuple[str, str], Batch] = field(default_factory=dict)
    users: dict[str, User] = field(default_factory=dict)

    def ctx(self, session: Session, run_id: str = RUN) -> PipelineContext:
        return PipelineContext(
            session=session, run_id=run_id, sim_date=SIM, params=load_params(session), trigger="test"
        )


def build(session: Session, *, with_users: bool = True) -> Scenario:
    sc = Scenario()
    session.add(
        SimState(id=1, current_sim_date=SIM, seed=42, active_scenarios=[], scenario0_loaded=True, latest_run_id=RUN)
    )
    session.add(EngineRun(id=RUN, sim_date=SIM, trigger="test", status="OK", engine_version="test", steps=[]))
    specs = [
        ("W", "WH01", "Fictional District Warehouse", "WAREHOUSE", None, 11.00, 78.00),
        ("A", "DH01", "Fictional District HQ Hospital", "DISTRICT_HOSPITAL", "A", 11.10, 78.10),
        ("B", "CHC01", "Fictional Community Health Centre", "CHC", "B", 11.25, 78.15),
        ("C", "PHC01", "Fictional Primary Health Centre", "PHC", "C", 11.05, 78.30),
    ]
    for key, code, name, typ, label, lat, lon in specs:
        f = Facility(
            code=code,
            name=name,
            type=typ,
            scenario_label=label,
            block="Fictional Block",
            lat=lat,
            lon=lon,
            has_cold_chain=True,
            fridge_online=True,
            last_data_update=SIM,
        )
        session.add(f)
        sc.fac[key] = f
    for key, gen, cost in (("X", "Amoxicillin", 5.0), ("Y", "Metformin", 8.0), ("Z", "Paracetamol", 12.0)):
        m = Medicine(
            code=f"MED-{key}",
            generic_name=gen,
            strength="500 mg",
            dosage_form="tablet",
            unit="tablet",
            nlem_section="test",
            level="P",
            ved_class=VED[key],
            abc_class="A",
            cold_chain=False,
            unit_cost_inr=cost,
            pack_size=10,
            min_remaining_shelf_days=15,
            therapeutic_group="general",
            scenario_label=key,
        )
        session.add(m)
        sc.med[key] = m
    session.flush()
    legs = {
        ("A", "B"): (25.0, 60.0),
        ("A", "C"): (35.0, 80.0),
        ("B", "C"): (20.0, 45.0),
        ("W", "A"): (15.0, 30.0),
        ("W", "B"): (30.0, 60.0),
        ("W", "C"): (30.0, 60.0),
    }
    for (a, b), (km, mins) in legs.items():
        for x, y in ((a, b), (b, a)):
            session.add(
                Route(
                    from_facility_id=sc.fac[x].id,
                    to_facility_id=sc.fac[y].id,
                    distance_km=km,
                    base_travel_minutes=mins,
                    travel_minutes=mins,
                    cold_chain_ok=True,
                    cost_per_trip_inr=150.0,
                    available=True,
                )
            )
    for (fl, ml), (qty, rate, dte) in RATES.items():
        f, m = sc.fac[fl], sc.med[ml]
        b = Batch(
            medicine_id=m.id,
            facility_id=f.id,
            lot_no=f"LOT-{ml}{fl}",
            expiry_date=SIM + timedelta(days=dte),
            qty_on_hand=qty,
            received_on=SIM - timedelta(days=60),
        )
        session.add(b)
        session.flush()
        sc.batch[(fl, ml)] = b
        session.add(
            StockLedger(
                sim_date=SIM - timedelta(days=60),
                facility_id=f.id,
                medicine_id=m.id,
                batch_id=b.id,
                txn_type="RECEIPT",
                qty=qty,
                ref_type="SIM",
            )
        )
        sd = 0.8 * math.sqrt(rate)
        for d in range(60):
            session.add(
                Forecast(
                    run_id=RUN,
                    facility_id=f.id,
                    medicine_id=m.id,
                    date=SIM + timedelta(days=d),
                    p10=0.5 * rate,
                    p50=rate,
                    p90=1.5 * rate,
                    model="TEST",
                )
            )
        session.add(
            ForecastMetric(
                run_id=RUN,
                facility_id=f.id,
                medicine_id=m.id,
                demand_class="SMOOTH",
                adi=1.0,
                cv2=0.1,
                model="TEST",
                mean_daily=rate,
                sd_daily=sd,
            )
        )
        session.add(
            StockoutRisk(
                run_id=RUN,
                facility_id=f.id,
                medicine_id=m.id,
                on_hand=qty,
                incoming_qty=0,
                daily_p50=rate,
                days_of_cover=qty / rate,
                lead_time_days=7.0,
                p_stockout_7d=0.0,
                p_stockout_14d=0.0,
                p_stockout_30d=0.0,
                level=LEVELS.get((fl, ml), "LOW"),
                sort_score=0.0,
            )
        )
        consumed = min(qty, rate * dte)
        at_risk = max(0, round(qty - consumed))
        session.add(
            ExpiryRisk(
                run_id=RUN,
                batch_id=b.id,
                facility_id=f.id,
                medicine_id=m.id,
                expiry_date=b.expiry_date,
                days_to_expiry=dte,
                qty_on_hand=qty,
                expected_consumed_before_expiry=consumed,
                units_at_risk=at_risk,
                value_at_risk_inr=at_risk * m.unit_cost_inr,
                action="TRANSFER" if at_risk else "NONE",
            )
        )
    surplus = [
        ("B", "X", 40, "NEAR_EXPIRY"),
        ("B", "X", 13, "EXCESS"),
        ("A", "Y", 34, "EXCESS"),
        ("C", "Z", 75, "NEAR_EXPIRY"),
    ]
    for fl, ml, units, reason in surplus:
        session.add(
            Surplus(
                run_id=RUN,
                facility_id=sc.fac[fl].id,
                medicine_id=sc.med[ml].id,
                batch_id=sc.batch[(fl, ml)].id,
                shareable_units=units,
                reason=reason,
            )
        )
    session.flush()
    if with_users:
        for u in seed_demo_users(session):
            sc.users[u.role if u.role != "PHARMACIST" else f"PHARMACIST_{_label(session, u.facility_id)}"] = u
    session.commit()
    return sc


def _label(session: Session, fid: int | None) -> str:
    f = session.get(Facility, fid) if fid else None
    return (f.scenario_label or "?") if f else "?"


def ledger_reconciles(session: Session) -> list[tuple[int, int, int]]:
    """Batches whose ledger sum differs from qty_on_hand: [(batch_id, ledger_sum, qty_on_hand)]."""
    sums = dict(
        session.execute(
            select(StockLedger.batch_id, func.sum(StockLedger.qty))
            .where(StockLedger.batch_id.is_not(None))
            .group_by(StockLedger.batch_id)
        ).all()
    )
    bad = []
    for b in session.scalars(select(Batch)):
        s = int(sums.get(b.id, 0) or 0)
        if s != int(b.qty_on_hand):
            bad.append((b.id, s, int(b.qty_on_hand)))
    return bad
