"""Shared helpers for engines, services and routers. Keep small and stable."""

from __future__ import annotations

import hashlib
from datetime import date

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.models import Batch, Facility, LeadTime, Medicine, SimState
from app.engines.params import EngineParams


def get_sim_state(session: Session) -> SimState:
    """The single sim_state row (id 1); created from the settings' start date and seed on first use."""
    st = session.get(SimState, 1)
    if st is None:
        s = get_settings()
        st = SimState(
            id=1,
            current_sim_date=date.fromisoformat(s.sim_start_date),
            seed=s.sim_seed,
            active_scenarios=[],
            scenario0_loaded=False,
        )
        session.add(st)
        session.flush()
    return st


def get_sim_date(session: Session) -> date:
    """The current simulated date."""
    return get_sim_state(session).current_sim_date


def rng_for(*keys: object) -> np.random.Generator:
    """Deterministic RNG from the sim seed + any keys (dates, ids). Idempotent per sim date."""
    seed = get_settings().sim_seed
    h = hashlib.sha256(("|".join(str(k) for k in (seed, *keys))).encode()).digest()
    return np.random.default_rng(int.from_bytes(h[:8], "little"))


def on_hand(session: Session, facility_id: int, medicine_id: int, as_of: date | None = None) -> int:
    """Usable on-hand stock (excludes expired batches when as_of is given)."""
    q = select(func.coalesce(func.sum(Batch.qty_on_hand), 0)).where(
        Batch.facility_id == facility_id, Batch.medicine_id == medicine_id, Batch.qty_on_hand > 0
    )
    if as_of is not None:
        q = q.where(Batch.expiry_date > as_of)
    return int(session.scalar(q) or 0)


def supplier_delay_days(session: Session, medicine_id: int) -> float:
    """Extra days the medicine's supplier(s) are late (largest lead_times.delay_days; 0 when on time)."""
    v = session.scalar(select(func.max(LeadTime.delay_days)).where(LeadTime.medicine_id == medicine_id))
    return max(0.0, float(v or 0.0))


def lead_time_days(session: Session, facility: Facility, medicine_id: int, params: EngineParams) -> tuple[float, float]:
    """(mean, sd) replenishment lead time in days for a facility x medicine.

    Facilities are replenished by the district warehouse (params.facility_lead_time_days); when the
    medicine's supplier is late (supplier-delay scenario, lead_times.delay_days) the warehouse cannot
    refill them on time either, so that delay is added (largest delay over the medicine's suppliers;
    sd unchanged). The warehouse is replenished by suppliers (lead_times table, incl. delay_days).
    """
    if facility.type != "WAREHOUSE":
        return (
            float(params.facility_lead_time_days) + supplier_delay_days(session, medicine_id),
            params.facility_lead_time_sd_days,
        )
    lt = session.scalars(select(LeadTime).where(LeadTime.medicine_id == medicine_id)).first()
    if lt is None:
        return 21.0, 5.0
    return float(lt.mean_lead_days + (lt.delay_days or 0.0)), float(lt.sd_lead_days)


def medicine_label(m: Medicine) -> str:
    """Display name of a medicine (generic name and strength), prefixed by its Scenario 0 label if any."""
    base = f"{m.generic_name} {m.strength}"
    return f"Medicine {m.scenario_label} · {base}" if m.scenario_label else base


def facility_label(f: Facility) -> str:
    """Display name of a facility, followed by its Scenario 0 label if any."""
    return f"{f.name} (Facility {f.scenario_label})" if f.scenario_label else f.name
