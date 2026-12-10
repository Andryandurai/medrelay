"""Small synthetic fixtures for the engines-I tests (fictional names, simulated numbers only).

Independent of the simulator: rows are inserted directly.
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
from sqlalchemy import insert
from sqlalchemy.orm import Session

from app.db.models import Batch, ConsumptionDaily, Facility, IncomingShipment, Medicine, SimState

SIM_DATE = date(2026, 12, 9)
GROUPS = ("fever", "diarrhoea", "chronic", "maternal")


def add_state(session: Session, sim_date: date = SIM_DATE) -> None:
    if session.get(SimState, 1) is None:
        session.add(SimState(id=1, current_sim_date=sim_date, seed=42, active_scenarios=[], scenario0_loaded=False))
        session.flush()


def add_facility(
    session: Session,
    code: str,
    ftype: str = "PHC",
    label: str | None = None,
    lat: float = 11.0,
    lon: float = 78.0,
    cold: bool = True,
    last: date | None = None,
) -> Facility:
    f = Facility(
        code=code,
        name=f"Sim {code}",
        type=ftype,
        scenario_label=label,
        block="Sim block",
        lat=lat,
        lon=lon,
        has_cold_chain=cold,
        last_data_update=last or (SIM_DATE - timedelta(days=1)),
    )
    session.add(f)
    session.flush()
    return f


def add_medicine(
    session: Session,
    code: str,
    ved: str = "V",
    cost: float = 2.0,
    group: str = "fever",
    label: str | None = None,
    cold: bool = False,
    min_shelf: int = 15,
) -> Medicine:
    m = Medicine(
        code=code,
        generic_name=f"Simulin {code}",
        strength="500 mg",
        dosage_form="tablet",
        unit="tablet",
        nlem_section="Simulated",
        level="P",
        ved_class=ved,
        abc_class="B",
        cold_chain=cold,
        unit_cost_inr=cost,
        pack_size=10,
        min_remaining_shelf_days=min_shelf,
        therapeutic_group=group,
        scenario_label=label,
    )
    session.add(m)
    session.flush()
    return m


def add_history(
    session: Session,
    fid: int,
    mid: int,
    demand: np.ndarray,
    end: date = SIM_DATE - timedelta(days=1),
    issued: np.ndarray | None = None,
) -> None:
    """Daily rows ending at `end` (default: the day before the sim date)."""
    n = len(demand)
    iss = demand if issued is None else issued
    rows = [
        {
            "facility_id": fid,
            "medicine_id": mid,
            "date": end - timedelta(days=n - 1 - i),
            "qty_issued": int(iss[i]),
            "demand": int(demand[i]),
            "stockout_flag": bool(iss[i] < demand[i]),
            "unmet_qty": int(demand[i] - iss[i]),
        }
        for i in range(n)
    ]
    session.execute(insert(ConsumptionDaily), rows)


def add_batch(
    session: Session,
    fid: int,
    mid: int,
    qty: int,
    days_to_expiry: int,
    lot: str | None = None,
    sim_date: date = SIM_DATE,
) -> Batch:
    b = Batch(
        facility_id=fid,
        medicine_id=mid,
        lot_no=lot or f"L{fid}-{mid}-{days_to_expiry}",
        expiry_date=sim_date + timedelta(days=days_to_expiry),
        qty_on_hand=qty,
        received_on=sim_date - timedelta(days=30),
    )
    session.add(b)
    session.flush()
    return b


def add_incoming(session: Session, fid: int, mid: int, qty: int, in_days: int, source: str = "REPLENISHMENT") -> None:
    session.add(
        IncomingShipment(
            facility_id=fid,
            medicine_id=mid,
            qty=qty,
            expected_date=SIM_DATE + timedelta(days=in_days),
            source=source,
            status="PENDING",
        )
    )
    session.flush()


def series(kind: str, rate: float, days: int, rng: np.random.Generator) -> np.ndarray:
    t = np.arange(days)
    if kind == "smooth":
        week = 1.0 + 0.15 * np.sin(2 * np.pi * t / 7)
        return rng.poisson(rate * week)
    if kind == "intermittent":
        return (rng.random(days) < 0.2) * 3
    if kind == "lumpy":
        return (rng.random(days) < 0.15) * rng.geometric(0.15, days)
    return rng.poisson(rate, days)


def build_network(
    session: Session, n_facilities: int = 13, n_medicines: int = 20, days: int = 365, seed: int = 7
) -> tuple[list[Facility], list[Medicine]]:
    """Warehouse + (n_facilities - 1) facilities x n_medicines with mixed demand patterns, batches, shipments."""
    rng = np.random.default_rng(seed)
    add_state(session)
    facs = [add_facility(session, "WH", "WAREHOUSE", lat=11.0, lon=78.0)]
    types = ["DISTRICT_HOSPITAL", "CHC", "PHC"]
    for i in range(1, n_facilities):
        facs.append(
            add_facility(
                session,
                f"F{i:02d}",
                types[min(i - 1, 2)] if i <= 3 else types[1 + i % 2],
                label=("A", "B", "C")[i - 1] if i <= 3 else None,
                lat=11.0 + 0.04 * (i % 6),
                lon=78.0 + 0.05 * (i // 6),
                cold=i % 3 != 0,
            )
        )
    meds = [
        add_medicine(
            session,
            f"M{j:02d}",
            ved="VED"[j % 3],
            cost=1.0 + j,
            group=GROUPS[j % 4],
            label=("X", "Y", "Z")[j] if j < 3 else None,
        )
        for j in range(n_medicines)
    ]
    kinds = ["smooth", "intermittent", "lumpy", "poisson"]
    for f in facs[1:]:
        size = 3.0 if f.type == "DISTRICT_HOSPITAL" else (1.5 if f.type == "CHC" else 1.0)
        for j, m in enumerate(meds):
            rate = size * (2.0 + 2.0 * (j % 5))
            d = series(kinds[j % 4], rate, days, rng)
            add_history(session, f.id, m.id, d)
            mean = max(float(d[-60:].mean()), 0.2)
            add_batch(session, f.id, m.id, int(mean * rng.uniform(5, 40)) + 1, int(rng.integers(5, 300)))
            if j % 3 == 0:
                add_batch(session, f.id, m.id, int(mean * rng.uniform(10, 50)) + 1, int(rng.integers(100, 500)))
            if j % 4 == 0:
                add_incoming(session, f.id, m.id, int(mean * 14) + 1, int(rng.integers(-2, 20)))
    for m in meds:
        add_batch(session, facs[0].id, m.id, int(rng.integers(500, 3000)), int(rng.integers(60, 700)))
    session.commit()
    return facs, meds
